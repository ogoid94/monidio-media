"""Books: search, detail page and storage of tracked books (PRD S-7)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.books.client import (
    BASE_URL,
    BookData,
    OpenLibraryClient,
    close_openlibrary_client,
    cover_url,
    get_openlibrary_client,
)
from app.books.models import Book
from app.books.schemas import BookDetailResponse
from app.catalog.schemas import TitleCardItem, TitlePageResponse
from app.catalog.service import Media, get_or_create_title, parse_external_id
from app.core.db import async_session_maker
from app.core.pagination import decode_position, encode_cursor
from app.tracking.queries import fetch_statuses_by_external_id

logger = logging.getLogger(__name__)

__all__ = [
    "close_openlibrary_client",
    "ensure_stored",
    "get_book_detail",
    "get_summaries_by_media_ids",
    "run_book_refresh",
    "search_books",
]

REFRESH_AFTER = timedelta(days=30)
REFRESH_BATCH_SIZE = 50


async def search_books(
    session: AsyncSession,
    user_id: uuid.UUID,
    query: str,
    cursor: str | None = None,
    *,
    client: OpenLibraryClient | None = None,
) -> TitlePageResponse:
    """Search Open Library by title or author."""
    page = max(1, decode_position(cursor, "page", default=1))
    books, has_more = await (client or get_openlibrary_client()).search(query, page)
    statuses = await fetch_statuses_by_external_id(
        session, user_id, "book", [b.openlibrary_id for b in books]
    )
    return TitlePageResponse(
        items=[
            TitleCardItem(
                kind="book",
                external_id=b.openlibrary_id,
                title=b.title,
                subtitle=", ".join(b.authors[:2]) or None,
                release_year=b.first_publish_year,
                poster_path=cover_url(b.cover_id),
                library_status=statuses.get(b.openlibrary_id),
            )
            for b in books
        ],
        next_cursor=encode_cursor({"page": page + 1}) if has_more else None,
    )


def _values(data: BookData) -> dict[str, Any]:
    return {
        "title": data.title,
        "authors": list(data.authors),
        "first_publish_year": data.first_publish_year,
        "pages": data.pages,
        "cover_id": data.cover_id,
        "description": data.description,
        "fetched_at": datetime.now(UTC),
    }


async def ensure_stored(
    session: AsyncSession, media: Media, *, client: OpenLibraryClient | None = None
) -> None:
    """Store the details of a book that enters a library, list, rating or history."""
    if await session.get(Book, media.id) is not None or media.openlibrary_id is None:
        return
    data = await (client or get_openlibrary_client()).fetch_book(media.openlibrary_id)
    await session.execute(
        pg_insert(Book)
        .values(media_id=media.id, openlibrary_id=media.openlibrary_id, **_values(data))
        .on_conflict_do_nothing()  # added by another request at the same moment
    )
    media.title = data.title
    media.release_year = data.first_publish_year
    await session.flush()


async def get_book_detail(
    session: AsyncSession, external_id: str, *, client: OpenLibraryClient | None = None
) -> BookDetailResponse:
    """Return a stored book from the database, any other one from Open Library."""
    parse_external_id("book", external_id)
    book = (
        await session.execute(select(Book).where(Book.openlibrary_id == external_id))
    ).scalar_one_or_none()
    if book is None:
        data = await (client or get_openlibrary_client()).fetch_book(external_id)
        media = await get_or_create_title(
            session,
            "book",
            data.openlibrary_id,
            title=data.title,
            release_year=data.first_publish_year,
        )
        book = await session.get(Book, media.id)
        if book is None:
            # Only for this response: a book is stored when someone tracks it
            book = Book(media_id=media.id, openlibrary_id=data.openlibrary_id, **_values(data))
    return BookDetailResponse(
        media_id=book.media_id,
        external_id=book.openlibrary_id,
        title=book.title,
        authors=book.authors,
        release_year=book.first_publish_year,
        pages=book.pages,
        description=book.description,
        poster_path=cover_url(book.cover_id),
        source_url=f"{BASE_URL}/works/{book.openlibrary_id}",
    )


async def get_summaries_by_media_ids(
    session: AsyncSession, media_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
    """Return title, year and cover of stored books."""
    if not media_ids:
        return {}
    rows = (await session.execute(select(Book).where(Book.media_id.in_(media_ids)))).scalars()
    return {
        b.media_id: {
            "title": b.title,
            "release_year": b.first_publish_year,
            "poster_path": cover_url(b.cover_id),
        }
        for b in rows
    }


async def run_book_refresh(
    job_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    client: OpenLibraryClient | None = None,
) -> dict[str, int]:
    """Refresh authors, year, pages and cover of stored books older than 30 days."""
    maker = session_factory or async_session_maker
    api = client or get_openlibrary_client()
    async with maker() as session:
        stale = list(
            await session.scalars(
                select(Book.openlibrary_id)
                .where(Book.fetched_at < datetime.now(UTC) - REFRESH_AFTER)
                .order_by(Book.fetched_at)
            )
        )

    refreshed = failed = 0
    for start in range(0, len(stale), REFRESH_BATCH_SIZE):
        batch = stale[start : start + REFRESH_BATCH_SIZE]
        try:
            found = await api.fetch_batch(batch)
        except Exception as exc:
            logger.warning("Book refresh batch failed: %s", exc)
            failed += len(batch)
            continue
        async with maker() as session:
            for book in await session.scalars(select(Book).where(Book.openlibrary_id.in_(batch))):
                data = found.get(book.openlibrary_id)
                if data is None:  # merged into another work: keep what is stored
                    book.fetched_at = datetime.now(UTC)
                    continue
                for column, value in _values(data).items():
                    if value:  # never replace a known value with an empty one
                        setattr(book, column, value)
                await session.execute(
                    update(Media)
                    .where(Media.id == book.media_id)
                    .values(title=book.title, release_year=book.first_publish_year)
                )
                refreshed += 1
            await session.commit()
    return {"refreshed": refreshed, "failed": failed}
