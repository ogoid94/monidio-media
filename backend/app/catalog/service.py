"""Media catalog identity resolution and bulk upsert service."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import and_, case, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.exceptions import (
    CatalogError,
    DuplicateMediaError,
    InvalidMediaKindError,
    MediaConstraintViolationError,
    MediaNotFoundError,
)
from app.catalog.models import Media
from app.catalog.schemas import (
    AnimeUpsertItem,
    MediaCreate,
    MediaKind,
    MediaLookupQuery,
    MediaResponse,
    MediaUpdate,
)

logger = logging.getLogger(__name__)

DEFAULT_CHUNK_SIZE = 1000
VALID_KINDS = {"movie", "tv", "anime"}

__all__ = [
    "AnimeUpsertItem",
    "CatalogError",
    "DuplicateMediaError",
    "InvalidMediaKindError",
    "Media",
    "MediaConstraintViolationError",
    "MediaCreate",
    "MediaKind",
    "MediaLookupQuery",
    "MediaNotFoundError",
    "MediaResponse",
    "MediaUpdate",
    "bulk_upsert_anime",
    "delete_media",
    "get_media_by_external_id",
    "get_media_by_id",
    "get_media_by_ids",
    "get_or_create",
    "update_media",
]


def _is_postgresql(session: AsyncSession) -> bool:
    """Check if the session bind dialect is PostgreSQL."""
    try:
        bind = session.get_bind()
        return getattr(bind.dialect, "name", "") == "postgresql"
    except Exception:
        return False


async def get_or_create(
    session: AsyncSession,
    *,
    kind: str,
    title: str | None = None,
    release_year: int | None = None,
    tmdb_id: int | None = None,
    imdb_id: str | None = None,
    anilist_id: int | None = None,
    mal_id: int | None = None,
) -> Media:
    """Resolve an existing Media identity or provision a new canonical row.

    - Validates kind in ('movie', 'tv', 'anime').
    - Enforces provider ID exclusivity (anime requires anilist_id, forbids tmdb_id;
      movie/tv requires tmdb_id, forbids anilist_id).
    - Resolves by primary natural key first, then secondary indexed external ID.
    - Non-destructively enriches missing attributes on existing records and increments data_version.
    - Atomically inserts missing media using session.begin_nested() savepoint.
    - Recovers from concurrent insertion races by re-querying the winning row.
    - Flushes to populate UUID without committing outer caller transactions.
    """
    normalized_kind = kind.strip().lower()
    if normalized_kind not in VALID_KINDS:
        raise InvalidMediaKindError(
            f"Invalid media kind: {kind!r}. Must be 'movie', 'tv', or 'anime'."
        )

    # Provider constraints verification
    if normalized_kind == "anime":
        if tmdb_id is not None:
            raise MediaConstraintViolationError(
                "Anime media cannot have tmdb_id (violates ck_media_anime_anilist)."
            )
        if anilist_id is None and mal_id is None:
            raise MediaConstraintViolationError(
                "Anime lookup requires at least anilist_id or mal_id."
            )
    else:
        if anilist_id is not None:
            raise MediaConstraintViolationError(
                f"{normalized_kind} media cannot have anilist_id (violates ck_media_screen_tmdb)."
            )
        if tmdb_id is None and imdb_id is None:
            raise MediaConstraintViolationError(
                f"{normalized_kind} lookup requires at least tmdb_id or imdb_id."
            )

    media: Media | None = None

    # Step 1: Query by primary unique key first, fallback to secondary key
    if normalized_kind == "anime":
        if anilist_id is not None:
            stmt = select(Media).where(Media.kind == "anime", Media.anilist_id == anilist_id)
            media = (await session.execute(stmt)).scalar_one_or_none()
        if media is None and mal_id is not None:
            stmt = select(Media).where(Media.kind == "anime", Media.mal_id == mal_id)
            rows = list((await session.execute(stmt)).scalars().all())
            if len(rows) > 1:
                raise MediaConstraintViolationError(
                    f"Ambiguous anime match: multiple media rows found for mal_id={mal_id}."
                )
            if rows:
                media = rows[0]
    else:
        if tmdb_id is not None:
            stmt = select(Media).where(Media.kind == normalized_kind, Media.tmdb_id == tmdb_id)
            media = (await session.execute(stmt)).scalar_one_or_none()
        if media is None and imdb_id is not None:
            stmt = select(Media).where(Media.kind == normalized_kind, Media.imdb_id == imdb_id)
            rows = list((await session.execute(stmt)).scalars().all())
            if rows:
                media = rows[0]

    # Step 2: Handle match & non-destructive in-place enrichment
    if media is not None:
        modified = False
        if title is not None and media.title is None:
            media.title = title
            modified = True
        if release_year is not None and media.release_year is None:
            media.release_year = release_year
            modified = True
        if imdb_id is not None and media.imdb_id is None:
            media.imdb_id = imdb_id
            modified = True
        if mal_id is not None and media.mal_id is None:
            media.mal_id = mal_id
            modified = True
        if normalized_kind == "anime" and anilist_id is not None and media.anilist_id is None:
            media.anilist_id = anilist_id
            modified = True
        if normalized_kind != "anime" and tmdb_id is not None and media.tmdb_id is None:
            media.tmdb_id = tmdb_id
            modified = True

        if modified:
            media.data_version += 1
            await session.flush()
        return media

    # Step 3: Creation validation
    if normalized_kind == "anime" and anilist_id is None:
        raise MediaConstraintViolationError(
            "Cannot create new anime media without anilist_id (violates ck_media_anime_anilist)."
        )
    if normalized_kind != "anime" and tmdb_id is None:
        raise MediaConstraintViolationError(
            f"Cannot create new {normalized_kind} media without tmdb_id "
            "(violates ck_media_screen_tmdb)."
        )

    # Step 4: Atomic insertion with savepoint race recovery
    new_media = Media(
        kind=normalized_kind,
        title=title,
        release_year=release_year,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        anilist_id=anilist_id,
        mal_id=mal_id,
        data_version=1,
    )

    try:
        if hasattr(session, "begin_nested"):
            async with session.begin_nested():
                session.add(new_media)
                await session.flush()
        else:
            session.add(new_media)
            await session.flush()
        return new_media
    except IntegrityError:
        # Race condition recovery: concurrent insertion won the race
        if normalized_kind == "anime":
            stmt = select(Media).where(Media.kind == "anime", Media.anilist_id == anilist_id)
        else:
            stmt = select(Media).where(Media.kind == normalized_kind, Media.tmdb_id == tmdb_id)
        result = await session.execute(stmt)
        winner = result.scalar_one_or_none()
        if winner is not None:
            return winner
        raise


async def bulk_upsert_anime(
    session: AsyncSession,
    items: Sequence[int | AnimeUpsertItem | dict[str, Any]],
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> dict[int, uuid.UUID]:
    """Bulk upsert anime identity rows and return mapping of {anilist_id: media_id}.

    - Accepts integers, dicts, or AnimeUpsertItem instances.
    - Deduplicates items in memory to prevent PostgreSQL 21000 errors.
    - Chunks inserts into batches of `chunk_size` (default 1,000).
    - Preserves/increments media.data_version conditionally only when attributes change.
    - Uses native PostgreSQL ON CONFLICT DO UPDATE when available, with portable ORM fallback.
    - Flushes changes without committing calling transaction.
    """
    if not items:
        return {}

    # 1. Normalize and deduplicate by anilist_id
    deduped: dict[int, AnimeUpsertItem] = {}
    for raw in items:
        if isinstance(raw, int):
            item = AnimeUpsertItem(anilist_id=raw)
        elif isinstance(raw, dict):
            item = AnimeUpsertItem(**raw)
        elif isinstance(raw, AnimeUpsertItem):
            item = raw
        else:
            raise TypeError(f"Unsupported item type in bulk_upsert_anime: {type(raw)}")

        if item.anilist_id in deduped:
            prev = deduped[item.anilist_id]
            deduped[item.anilist_id] = AnimeUpsertItem(
                anilist_id=item.anilist_id,
                title=item.title if item.title is not None else prev.title,
                release_year=(
                    item.release_year if item.release_year is not None else prev.release_year
                ),
                mal_id=item.mal_id if item.mal_id is not None else prev.mal_id,
            )
        else:
            deduped[item.anilist_id] = item

    all_items = list(deduped.values())
    result_mapping: dict[int, uuid.UUID] = {}

    # 2. Process in chunks
    for i in range(0, len(all_items), chunk_size):
        chunk = all_items[i : i + chunk_size]

        if _is_postgresql(session):
            try:
                chunk_mapping = await _bulk_upsert_postgres(session, chunk)
            except Exception:
                chunk_mapping = await _bulk_upsert_portable(session, chunk)
        else:
            chunk_mapping = await _bulk_upsert_portable(session, chunk)

        result_mapping.update(chunk_mapping)

    return result_mapping


async def _bulk_upsert_postgres(
    session: AsyncSession,
    items: list[AnimeUpsertItem],
) -> dict[int, uuid.UUID]:
    """Execute native PostgreSQL ON CONFLICT DO UPDATE RETURNING."""
    values = [
        {
            "kind": "anime",
            "anilist_id": item.anilist_id,
            "title": item.title,
            "release_year": item.release_year,
            "mal_id": item.mal_id,
            "data_version": 1,
        }
        for item in items
    ]

    insert_stmt = pg_insert(Media).values(values)

    has_changed = or_(
        and_(
            insert_stmt.excluded.title.is_not(None),
            insert_stmt.excluded.title != Media.title,
        ),
        and_(
            insert_stmt.excluded.release_year.is_not(None),
            insert_stmt.excluded.release_year != Media.release_year,
        ),
        and_(
            insert_stmt.excluded.mal_id.is_not(None),
            insert_stmt.excluded.mal_id != Media.mal_id,
        ),
    )

    upsert_stmt = insert_stmt.on_conflict_do_update(
        index_elements=[Media.anilist_id],
        set_={
            "title": case(
                (insert_stmt.excluded.title.is_not(None), insert_stmt.excluded.title),
                else_=Media.title,
            ),
            "release_year": case(
                (
                    insert_stmt.excluded.release_year.is_not(None),
                    insert_stmt.excluded.release_year,
                ),
                else_=Media.release_year,
            ),
            "mal_id": case(
                (insert_stmt.excluded.mal_id.is_not(None), insert_stmt.excluded.mal_id),
                else_=Media.mal_id,
            ),
            "data_version": case(
                (has_changed, Media.data_version + 1),
                else_=Media.data_version,
            ),
        },
    ).returning(Media.anilist_id, Media.id)

    res = await session.execute(upsert_stmt)
    return {row[0]: row[1] for row in res.fetchall() if row[0] is not None}


async def _bulk_upsert_portable(
    session: AsyncSession,
    items: list[AnimeUpsertItem],
) -> dict[int, uuid.UUID]:
    """Execute portable query + insert for test doubles and SQLite."""
    chunk_ids = [item.anilist_id for item in items]
    existing_stmt = select(Media).where(
        Media.kind == "anime",
        Media.anilist_id.in_(chunk_ids),
    )
    existing_res = await session.execute(existing_stmt)
    existing_media = {m.anilist_id: m for m in existing_res.scalars().all()}

    mapping: dict[int, uuid.UUID] = {}

    for item in items:
        if item.anilist_id in existing_media:
            m = existing_media[item.anilist_id]
            modified = False
            if item.title is not None and m.title != item.title:
                m.title = item.title
                modified = True
            if item.release_year is not None and m.release_year != item.release_year:
                m.release_year = item.release_year
                modified = True
            if item.mal_id is not None and m.mal_id != item.mal_id:
                m.mal_id = item.mal_id
                modified = True
            if modified:
                m.data_version += 1
            mapping[item.anilist_id] = m.id
        else:
            new_id = uuid.uuid4()
            new_m = Media(
                id=new_id,
                kind="anime",
                anilist_id=item.anilist_id,
                title=item.title,
                release_year=item.release_year,
                mal_id=item.mal_id,
                data_version=1,
            )
            session.add(new_m)
            existing_media[item.anilist_id] = new_m
            mapping[item.anilist_id] = new_id

    await session.flush()
    for item in items:
        m = existing_media[item.anilist_id]
        mapping[item.anilist_id] = m.id

    return mapping


async def get_media_by_id(
    session: AsyncSession,
    media_id: uuid.UUID,
) -> Media | None:
    """Retrieve canonical Media entity by internal UUID primary key."""
    stmt = select(Media).where(Media.id == media_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_media_by_ids(
    session: AsyncSession,
    media_ids: Sequence[uuid.UUID],
) -> list[Media]:
    """Retrieve multiple canonical Media entities by internal UUID primary keys."""
    if not media_ids:
        return []
    stmt = select(Media).where(Media.id.in_(media_ids))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_media_by_external_id(
    session: AsyncSession,
    *,
    kind: str,
    tmdb_id: int | None = None,
    anilist_id: int | None = None,
    imdb_id: str | None = None,
    mal_id: int | None = None,
) -> Media | None:
    """Retrieve Media entity by external provider identifier."""
    normalized_kind = kind.strip().lower()
    if normalized_kind == "anime":
        if anilist_id is not None:
            stmt = select(Media).where(Media.kind == "anime", Media.anilist_id == anilist_id)
            return (await session.execute(stmt)).scalar_one_or_none()
        if mal_id is not None:
            stmt = select(Media).where(Media.kind == "anime", Media.mal_id == mal_id)
            rows = list((await session.execute(stmt)).scalars().all())
            return rows[0] if rows else None
    else:
        if tmdb_id is not None:
            stmt = select(Media).where(Media.kind == normalized_kind, Media.tmdb_id == tmdb_id)
            return (await session.execute(stmt)).scalar_one_or_none()
        if imdb_id is not None:
            stmt = select(Media).where(Media.kind == normalized_kind, Media.imdb_id == imdb_id)
            rows = list((await session.execute(stmt)).scalars().all())
            return rows[0] if rows else None
    return None


async def update_media(
    session: AsyncSession,
    media_id: uuid.UUID,
    updates: MediaUpdate | dict[str, Any],
) -> Media:
    """Enrich or update metadata on an existing Media record."""
    media = await get_media_by_id(session, media_id)
    if media is None:
        raise MediaNotFoundError(f"Media with id '{media_id}' not found.")

    if isinstance(updates, MediaUpdate):
        update_dict = updates.model_dump(exclude_unset=True)
    else:
        update_dict = updates

    modified = False
    for field in ("title", "release_year", "imdb_id", "mal_id"):
        if (
            field in update_dict
            and update_dict[field] is not None
            and getattr(media, field) != update_dict[field]
        ):
            setattr(media, field, update_dict[field])
            modified = True

    if modified:
        media.data_version += 1
        await session.flush()

    return media


async def delete_media(
    session: AsyncSession,
    media_id: uuid.UUID,
) -> bool:
    """Delete a Media record by UUID. Returns True if deleted, False if not found."""
    media = await get_media_by_id(session, media_id)
    if media is None:
        return False
    await session.delete(media)
    await session.flush()
    return True
