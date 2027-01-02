"""HTTP endpoints for the Anime catalog, seasonal trending, and detail views."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.comparison import build_anime_tmdb_comparison
from app.anime.recommendations import get_anime_recommendations
from app.anime.schemas import (
    AnimeCatalogResponse,
    AnimeDetailResponse,
    AnimeRecommendationsResponse,
    AnimeScoreSource,
    AnimeSortField,
    AnimeTmdbComparisonResponse,
    SortDirection,
)
from app.anime.service import (
    get_anime_detail,
    is_anime_visible,
    list_anime,
    list_trending_anime,
)
from app.core.db import get_db_session
from app.screen.service import get_mdblist_client
from app.users.dependencies import get_current_user
from app.users.models import User
from app.users.schemas import UserPreferences

router = APIRouter(prefix="/anime", tags=["anime"])


@router.get("/trending", response_model=AnimeCatalogResponse)
async def get_anime_trending(
    season: str | None = Query(default=None),
    season_year: int | None = Query(default=None, ge=1900, le=2100),
    exclude_status: list[str] | None = Query(default=None),
    limit: int = Query(default=24, ge=1, le=100),
    cursor: str | None = Query(default=None),
    hide_unmapped: bool | None = Query(default=None),
    hide_unreleased: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnimeCatalogResponse:
    """Return current season anime ranked by MAL members (fallback AniList popularity) (D-5)."""
    show_adult = bool(current_user.settings and current_user.settings.show_adult)
    user_prefs = (current_user.settings.preferences or {}) if current_user.settings else None
    try:
        return await list_trending_anime(
            session,
            show_adult=show_adult,
            season=season,
            season_year=season_year,
            exclude_status=exclude_status,
            limit=limit,
            cursor=cursor,
            user_id=current_user.id,
            hide_unmapped=hide_unmapped,
            hide_unreleased=hide_unreleased,
            user_preferences=user_prefs,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get("", response_model=AnimeCatalogResponse)
async def get_anime_catalog(
    q: str | None = Query(default=None, max_length=200),
    season: str | None = Query(default=None),
    season_year: int | None = Query(default=None, ge=1900, le=2100),
    year_from: int | None = Query(default=None, ge=1900, le=2100),
    year_to: int | None = Query(default=None, ge=1900, le=2100),
    format: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    genre: list[str] | None = Query(default=None),
    excluded_genre: list[str] | None = Query(default=None),
    studio: str | None = Query(default=None),
    min_score: float | None = Query(default=None, ge=0.0, le=10.0),
    score_source: AnimeScoreSource = Query(default="anilist"),
    runtime_min: int | None = Query(default=None, ge=0),
    runtime_max: int | None = Query(default=None, ge=0),
    exclude_status: list[str] | None = Query(default=None),
    sort: AnimeSortField = Query(default="popularity"),
    sort_dir: SortDirection = Query(default="desc"),
    limit: int = Query(default=24, ge=1, le=100),
    cursor: str | None = Query(default=None),
    hide_unmapped: bool | None = Query(default=None),
    hide_unreleased: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnimeCatalogResponse:
    """Browse and search the local AniList + MAL anime catalog."""
    show_adult = bool(current_user.settings and current_user.settings.show_adult)
    user_prefs = (current_user.settings.preferences or {}) if current_user.settings else None
    try:
        return await list_anime(
            session,
            show_adult=show_adult,
            q=q,
            season=season,
            season_year=season_year,
            year_from=year_from,
            year_to=year_to,
            format_filter=format,
            status_filter=status_filter,
            genre=genre,
            excluded_genre=excluded_genre,
            studio=studio,
            min_score=min_score,
            score_source=score_source,
            runtime_min=runtime_min,
            runtime_max=runtime_max,
            exclude_status=exclude_status,
            sort=sort,
            sort_dir=sort_dir,
            limit=limit,
            cursor=cursor,
            user_id=current_user.id,
            hide_unmapped=hide_unmapped,
            hide_unreleased=hide_unreleased,
            user_preferences=user_prefs,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get("/for-you", response_model=AnimeRecommendationsResponse)
async def get_anime_for_you(
    limit: int = Query(default=24, ge=1, le=50),
    hide_unmapped: bool | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnimeRecommendationsResponse:
    """Return personalized hybrid anime recommendations for the current user (D-11)."""
    show_adult = bool(current_user.settings and current_user.settings.show_adult)
    user_prefs = (current_user.settings.preferences or {}) if current_user.settings else None
    return await get_anime_recommendations(
        session,
        user_id=current_user.id,
        show_adult=show_adult,
        hide_unmapped=hide_unmapped,
        user_preferences=user_prefs,
        limit=limit,
    )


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


@router.get(
    "/{anilist_id}/tmdb-comparison",
    response_model=AnimeTmdbComparisonResponse,
)
async def get_anime_tmdb_comparison_endpoint(
    anilist_id: int,
    tmdb_id: int | None = Query(default=None, gt=0),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnimeTmdbComparisonResponse:
    """Return normalized AniList <-> TMDB season and episode-range comparison data."""
    if anilist_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="anilist_id must be a positive integer.",
        )
    show_adult = bool(current_user.settings and current_user.settings.show_adult)
    if not show_adult and not await is_anime_visible(session, anilist_id, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Anime entry {anilist_id} not found.",
        )
    user_prefs = (current_user.settings.preferences or {}) if current_user.settings else None
    comparison = await build_anime_tmdb_comparison(
        session,
        focal_anilist_id=anilist_id,
        preferred_tmdb_id=tmdb_id,
        user_id=current_user.id,
        user_preferences=user_prefs,
    )
    show = comparison.show_metadata
    if show and UserPreferences.model_validate(user_prefs or {}).show_mdblist_ratings:
        show.external_ratings = await get_mdblist_client().fetch_ratings("tv", show.tmdb_id)
    return comparison
