"""FastAPI router for books (PRD S-7)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.books.schemas import BookDetailResponse
from app.books.service import get_book_detail, search_books
from app.catalog.schemas import TitlePageResponse
from app.core.db import get_db_session
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(prefix="/books", tags=["books"])


@router.get("", response_model=TitlePageResponse)
async def get_books(
    q: str = Query(min_length=1, max_length=200),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> TitlePageResponse:
    """Search books by title or author."""
    return await search_books(session, current_user.id, q, cursor)


@router.get("/{external_id}", response_model=BookDetailResponse)
async def get_book(
    external_id: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> BookDetailResponse:
    """Return one book by its Open Library work ID."""
    detail = await get_book_detail(session, external_id)
    await session.commit()
    return detail
