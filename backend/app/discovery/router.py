"""FastAPI router for IMDb Discover, poster resolution, and adding IMDb titles to library."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.discovery.schemas import (
    ImdbAddToLibraryRequest,
    ImdbDiscoverPageResponse,
    ImdbPostersResponse,
    ImdbSectionLiteral,
    ImdbSortField,
    SortDirection,
)
from app.discovery.service import (
    ImdbMappingError,
    ImdbUpstreamUnavailableError,
    add_imdb_title_to_library,
    discover_imdb_titles,
    resolve_imdb_posters,
)
from app.tracking.schemas import LibraryEntryResponse
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(prefix="/imdb", tags=["imdb", "discovery"])


@router.get("/{section}/discover", response_model=ImdbDiscoverPageResponse)
async def get_imdb_discover(
    section: ImdbSectionLiteral,
    q: str | None = Query(default=None, max_length=200),
    year_from: int | None = Query(default=None, ge=1888, le=2100),
    year_to: int | None = Query(default=None, ge=1888, le=2100),
    genre: list[str] | None = Query(default=None, description="IMDb genre filter(s)"),
    min_rating: float | None = Query(default=None, ge=0.0, le=10.0),
    min_votes: int | None = Query(default=None, ge=0),
    title_type: str | None = Query(default=None),
    runtime_min: int | None = Query(default=None, ge=0),
    runtime_max: int | None = Query(default=None, ge=0),
    hide_tracked: bool = Query(default=False),
    exclude_status: list[str] | None = Query(default=None),
    sort: ImdbSortField = Query(default="wr"),
    sort_dir: SortDirection = Query(default="desc"),
    limit: int = Query(default=24, ge=1, le=100),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ImdbDiscoverPageResponse:
    """Browse and filter local IMDb catalog (`imdb_titles`) with keyset pagination (D-8)."""
    show_adult = bool(current_user.settings and current_user.settings.show_adult)
    try:
        return await discover_imdb_titles(
            session,
            section=section,
            user_id=current_user.id,
            show_adult=show_adult,
            q=q,
            year_from=year_from,
            year_to=year_to,
            genres=genre,
            min_rating=min_rating,
            min_votes=min_votes,
            title_type=title_type,
            runtime_min=runtime_min,
            runtime_max=runtime_max,
            hide_tracked=hide_tracked,
            exclude_status=exclude_status,
            sort=sort,
            sort_dir=sort_dir,
            limit=limit,
            cursor=cursor,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get("/posters", response_model=ImdbPostersResponse)
async def get_imdb_posters(
    tconst: list[str] = Query(default_factory=list),
    section: ImdbSectionLiteral | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ImdbPostersResponse:
    """Resolve posters for up to 50 visible IMDb tconsts via `imdb_tmdb_map` and TMDB `/find`."""
    if len(tconst) > 50:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Maximum 50 tconst IDs allowed per request.",
        )
    posters = await resolve_imdb_posters(session, tconst, section=section)
    return ImdbPostersResponse(posters=posters)


@router.post(
    "/{tconst}/library",
    response_model=LibraryEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_imdb_to_library(
    tconst: str,
    payload: ImdbAddToLibraryRequest,
    section: ImdbSectionLiteral | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> LibraryEntryResponse:
    """Resolve an IMDb title to TMDB of the matching kind and add it to the user's library."""
    effective_section = section or payload.section
    try:
        return await add_imdb_title_to_library(
            session,
            user_id=current_user.id,
            tconst=tconst,
            status=payload.status,
            section=effective_section,
        )
    except ImdbMappingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except ImdbUpstreamUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
