"""FastAPI endpoints for Movies and TV Shows live discovery, search, and detail views."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse

from app.core.db import get_db_session
from app.core.errors import ValidationError
from app.screen.client import TmdbApiError, TmdbNotFoundError
from app.screen.recommendations import get_screen_recommendations
from app.screen.schemas import (
    ImdbPostersResponse,
    ImdbSectionLiteral,
    MovieDetailResponse,
    PersonDetailResponse,
    ScreenPageResponse,
    ScreenRecommendationsResponse,
    SeasonDetailResponse,
    ShowDetailResponse,
    WatchProvidersResponse,
)
from app.screen.service import (
    assemble_live_page,
    get_anibridge_anilist_id_for_tmdb,
    get_movie_detail,
    get_overrides_map,
    get_person_detail,
    get_season_detail,
    get_show_detail,
    resolve_imdb_posters,
)
from app.screen.watch_providers import get_watch_providers
from app.users.dependencies import get_current_user
from app.users.models import User
from app.users.schemas import UserPreferences

router = APIRouter(tags=["screen"])


@router.get("/movies", response_model=ScreenPageResponse)
async def list_movies(
    q: str | None = Query(default=None, description="Search query"),
    mode: Literal["discover", "trending", "search"] = Query(default="discover"),
    genre: list[str] | None = Query(default=None, description="TMDB genre name(s) or ID(s)"),
    excluded_genre: list[str] | None = Query(
        default=None, description="TMDB genre name(s) or ID(s) to exclude"
    ),
    language: list[str] | None = Query(
        default=None, description="Original language ISO 639-1 code(s)"
    ),
    excluded_language: list[str] | None = Query(
        default=None, description="Original language ISO 639-1 code(s) to exclude"
    ),
    year_from: int | None = Query(default=None, ge=1888, le=2100),
    year_to: int | None = Query(default=None, ge=1888, le=2100),
    min_rating: float | None = Query(default=None, ge=0.0, le=10.0),
    min_votes: int | None = Query(default=None, ge=0),
    min_imdb_rating: float | None = Query(
        default=None, ge=0.0, le=10.0, description="Min IMDb rating"
    ),
    min_imdb_votes: int | None = Query(default=None, ge=0, description="Min IMDb vote count"),
    title_type: str | None = Query(default=None, description="IMDb title type filter"),
    hide_unreleased: bool = Query(default=False, description="Hide unreleased titles"),
    runtime_min: int | None = Query(default=None, ge=0),
    runtime_max: int | None = Query(default=None, ge=0),
    exclude_status: list[str] | None = Query(default=None),
    sort_by: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ScreenPageResponse:
    """Return a server-assembled page of up to 20 non-anime Movies with IMDb ratings."""
    show_adult = bool(current_user.settings and current_user.settings.show_adult)
    try:
        page = await assemble_live_page(
            session,
            "movie",
            query=q,
            mode=mode,
            cursor=cursor,
            genre=genre,
            excluded_genre=excluded_genre,
            language=language,
            excluded_language=excluded_language,
            year_from=year_from,
            year_to=year_to,
            min_rating=min_rating,
            min_votes=min_votes,
            min_imdb_rating=min_imdb_rating,
            min_imdb_votes=min_imdb_votes,
            title_type=title_type,
            show_adult=show_adult,
            hide_unreleased=hide_unreleased,
            runtime_min=runtime_min,
            runtime_max=runtime_max,
            sort_by=sort_by,
            exclude_statuses=exclude_status,
            user_id=current_user.id,
        )
        await session.commit()
        return page
    except ValidationError:
        raise
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


def _preferences(user: User) -> UserPreferences:
    prefs = user.settings.preferences if user.settings and user.settings.preferences else {}
    return UserPreferences.model_validate(prefs)


def _wants_mdblist_ratings(user: User) -> bool:
    return _preferences(user).show_mdblist_ratings


@router.get("/watch-providers/{kind}/{tmdb_id}", response_model=WatchProvidersResponse)
async def get_watch_provider_offers(
    kind: Literal["movie", "tv"],
    tmdb_id: int,
    current_user: User = Depends(get_current_user),
) -> WatchProvidersResponse:
    """Return where to watch a title in the user's country (T-17)."""
    try:
        return await get_watch_providers(kind, tmdb_id, _preferences(current_user).watch_region)
    except TmdbApiError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Streaming services could not be loaded from TMDB.",
        ) from exc


@router.get("/movies/for-you", response_model=ScreenRecommendationsResponse)
async def get_movies_for_you(
    limit: int = Query(default=20, ge=1, le=40),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ScreenRecommendationsResponse:
    """Return personalized hybrid movie recommendations for the current user (D-11)."""
    res = await get_screen_recommendations(
        session,
        "movie",
        user_id=current_user.id,
        limit=limit,
    )
    await session.commit()
    return res


@router.get("/movies/{tmdb_id}", response_model=MovieDetailResponse)
async def get_movie_entry(
    tmdb_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MovieDetailResponse:
    """Return full Movie details with TMDB and IMDb ratings and attributions."""
    try:
        movie = await get_movie_detail(
            session,
            tmdb_id,
            user_id=current_user.id,
            include_mdblist=_wants_mdblist_ratings(current_user),
        )
    except TmdbNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Movie not found.",
        ) from exc

    if movie is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Movie not found or excluded by anime segregation policy.",
        )
    await session.commit()
    return movie


@router.get("/tv", response_model=ScreenPageResponse)
async def list_tv_shows(
    q: str | None = Query(default=None, description="Search query"),
    mode: Literal["discover", "trending", "search"] = Query(default="discover"),
    genre: list[str] | None = Query(default=None, description="TMDB genre name(s) or ID(s)"),
    excluded_genre: list[str] | None = Query(
        default=None, description="TMDB genre name(s) or ID(s) to exclude"
    ),
    language: list[str] | None = Query(
        default=None, description="Original language ISO 639-1 code(s)"
    ),
    excluded_language: list[str] | None = Query(
        default=None, description="Original language ISO 639-1 code(s) to exclude"
    ),
    year_from: int | None = Query(default=None, ge=1888, le=2100),
    year_to: int | None = Query(default=None, ge=1888, le=2100),
    min_rating: float | None = Query(default=None, ge=0.0, le=10.0),
    min_votes: int | None = Query(default=None, ge=0),
    min_imdb_rating: float | None = Query(
        default=None, ge=0.0, le=10.0, description="Min IMDb rating"
    ),
    min_imdb_votes: int | None = Query(default=None, ge=0, description="Min IMDb vote count"),
    title_type: str | None = Query(default=None, description="IMDb title type filter"),
    hide_unreleased: bool = Query(default=False, description="Hide unreleased titles"),
    runtime_min: int | None = Query(default=None, ge=0),
    runtime_max: int | None = Query(default=None, ge=0),
    exclude_status: list[str] | None = Query(default=None),
    sort_by: str | None = Query(default=None),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ScreenPageResponse:
    """Return a server-assembled page of up to 20 non-anime TV Shows with IMDb ratings."""
    show_adult = bool(current_user.settings and current_user.settings.show_adult)
    try:
        page = await assemble_live_page(
            session,
            "tv",
            query=q,
            mode=mode,
            cursor=cursor,
            genre=genre,
            excluded_genre=excluded_genre,
            language=language,
            excluded_language=excluded_language,
            year_from=year_from,
            year_to=year_to,
            min_rating=min_rating,
            min_votes=min_votes,
            min_imdb_rating=min_imdb_rating,
            min_imdb_votes=min_imdb_votes,
            title_type=title_type,
            show_adult=show_adult,
            hide_unreleased=hide_unreleased,
            runtime_min=runtime_min,
            runtime_max=runtime_max,
            sort_by=sort_by,
            exclude_statuses=exclude_status,
            user_id=current_user.id,
        )
        await session.commit()
        return page
    except ValidationError:
        raise
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get("/tv/for-you", response_model=ScreenRecommendationsResponse)
async def get_tv_for_you(
    limit: int = Query(default=20, ge=1, le=40),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ScreenRecommendationsResponse:
    """Return personalized hybrid TV show recommendations for the current user (D-11)."""
    res = await get_screen_recommendations(
        session,
        "tv",
        user_id=current_user.id,
        limit=limit,
    )
    await session.commit()
    return res


@router.get("/tv/{tmdb_id}", response_model=ShowDetailResponse)
async def get_tv_show_entry(
    tmdb_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    """Return full TV Show details with seasons and TMDB + IMDb ratings."""
    overrides = await get_overrides_map(session, "tv")
    ov_action = overrides.get(tmdb_id)
    if ov_action != "force_show":
        mapped_anilist_id = await get_anibridge_anilist_id_for_tmdb(session, tmdb_id)
        if mapped_anilist_id:
            return RedirectResponse(
                url=f"/api/v1/anime/{mapped_anilist_id}",
                status_code=status.HTTP_307_TEMPORARY_REDIRECT,
                headers={"X-Anilist-Id": str(mapped_anilist_id)},
            )

    try:
        show = await get_show_detail(
            session,
            tmdb_id,
            user_id=current_user.id,
            include_mdblist=_wants_mdblist_ratings(current_user),
        )
    except TmdbNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="TV show not found.",
        ) from exc

    if show is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="TV show not found or excluded by anime segregation policy.",
        )
    await session.commit()
    return show


@router.get("/actors/{person_id}", response_model=PersonDetailResponse)
async def get_actor_entry(
    person_id: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PersonDetailResponse:
    """Return actor/person biography, metadata, and starred movie/TV credits."""
    try:
        person = await get_person_detail(session, person_id, user_id=current_user.id)
    except TmdbNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Actor not found.",
        ) from exc

    if person is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Actor not found.",
        )
    return person


@router.get("/tv/{tmdb_id}/season/{season_number}", response_model=SeasonDetailResponse)
async def get_tv_season_entry(
    tmdb_id: int,
    season_number: int,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    """Return TV Season details with episode-level TMDB and IMDb ratings & votes."""
    overrides = await get_overrides_map(session, "tv")
    ov_action = overrides.get(tmdb_id)
    if ov_action != "force_show":
        mapped_anilist_id = await get_anibridge_anilist_id_for_tmdb(session, tmdb_id)
        if mapped_anilist_id:
            return RedirectResponse(
                url=f"/api/v1/anime/{mapped_anilist_id}",
                status_code=status.HTTP_307_TEMPORARY_REDIRECT,
                headers={"X-Anilist-Id": str(mapped_anilist_id)},
            )

    try:
        season = await get_season_detail(session, tmdb_id, season_number)
    except TmdbNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="TV season not found.",
        ) from exc

    if season is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="TV season not found or show excluded by anime segregation policy.",
        )
    await session.commit()
    return season


@router.get("/imdb/posters", response_model=ImdbPostersResponse)
async def get_imdb_posters_batch(
    tconst: list[str] = Query(..., max_length=50),
    section: ImdbSectionLiteral | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ImdbPostersResponse:
    """Resolve TMDB posters for up to 50 visible IMDb tconsts (D-10)."""
    posters = await resolve_imdb_posters(session, tconst, section=section)
    return ImdbPostersResponse(posters=posters)
