"""HTTP endpoints for the Anime catalog and detail views."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.schemas import AnimeCatalogResponse, AnimeDetailResponse, AnimeSortField
from app.anime.service import get_anime_detail, list_anime
from app.core.db import get_db_session
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(prefix="/anime", tags=["anime"])


@router.get("", response_model=AnimeCatalogResponse)
async def get_anime_catalog(
    q: str | None = Query(default=None, max_length=200),
    season: str | None = Query(default=None),
    season_year: int | None = Query(default=None, ge=1900, le=2100),
    format: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    genre: str | None = Query(default=None),
    studio: str | None = Query(default=None),
    sort: AnimeSortField = Query(default="popularity"),
    limit: int = Query(default=24, ge=1, le=100),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnimeCatalogResponse:
    """Browse and search the local AniList + MAL anime catalog."""
    show_adult = bool(current_user.settings and current_user.settings.show_adult)
    try:
        return await list_anime(
            session,
            show_adult=show_adult,
            q=q,
            season=season,
            season_year=season_year,
            format_filter=format,
            status_filter=status_filter,
            genre=genre,
            studio=studio,
            sort=sort,
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get("/{anilist_id}", response_model=AnimeDetailResponse)
async def get_anime_entry(
    anilist_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnimeDetailResponse:
    """Return full standalone anime entry details, scores, tags, and related anime links."""
    show_adult = bool(current_user.settings and current_user.settings.show_adult)
    detail = await get_anime_detail(
        session,
        anilist_id,
        show_adult=show_adult,
        user_id=current_user.id,
    )
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anime entry {anilist_id} not found.",
        )
    return detail
