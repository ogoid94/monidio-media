"""FastAPI router for IMDb Discover, For You recommendations, and dismissals (M5, M6)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.discovery.schemas import (
    DismissalCreateRequest,
    DismissalItemResponse,
    DismissalsListResponse,
    ForYouResponse,
    ImdbAddToLibraryRequest,
    ImdbDiscoverPageResponse,
    ImdbPostersResponse,
    ImdbSectionLiteral,
    ImdbSortField,
    RecSectionLiteral,
    SortDirection,
)
from app.discovery.service import (
    ImdbMappingError,
    ImdbUpstreamUnavailableError,
    add_imdb_title_to_library,
    discover_imdb_titles,
    dismiss_media,
    get_for_you_recommendations,
    list_dismissals,
    resolve_imdb_posters,
    undismiss_media,
)
from app.tracking.schemas import LibraryEntryResponse
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(tags=["discovery"])


@router.get("/imdb/{section}/discover", response_model=ImdbDiscoverPageResponse)
async def get_imdb_discover(
    section: ImdbSectionLiteral,
    q: str | None = Query(default=None),
    title_type: str | None = Query(default=None),
    year_from: int | None = Query(default=None, ge=1888, le=2100),
    year_to: int | None = Query(default=None, ge=1888, le=2100),
    genre: list[str] | None = Query(default=None),
    min_rating: float | None = Query(default=None, ge=0.0, le=10.0),
    min_votes: int | None = Query(default=None, ge=0),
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
    """Query local IMDb catalog with weighted rating and keyset pagination (D-8, D-9)."""
    show_adult = bool(current_user.settings.show_adult) if current_user.settings else False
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


@router.post(
    "/imdb/{tconst}/library",
    response_model=LibraryEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_imdb_to_library(
    tconst: str,
    payload: ImdbAddToLibraryRequest | None = None,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> LibraryEntryResponse:
    """Resolve an IMDb title via TMDB /find and add it to the user's library (D-10)."""
    body = payload or ImdbAddToLibraryRequest()
    try:
        return await add_imdb_title_to_library(
            session,
            user_id=current_user.id,
            tconst=tconst,
            status=body.status,
            section=body.section,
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


@router.get("/{section}/for-you", response_model=ForYouResponse)
async def get_section_for_you(
    section: RecSectionLiteral,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ForYouResponse:
    """Compute or return cached For You recommendations for the section (ARCHITECTURE §8)."""
    return await get_for_you_recommendations(
        session,
        user=current_user,
        section=section,
    )


@router.get("/dismissals", response_model=DismissalsListResponse)
async def get_my_dismissals(
    limit: int = Query(default=100, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> DismissalsListResponse:
    """List titles dismissed ('Not interested') by the current user (D-7)."""
    items = await list_dismissals(session, current_user.id, limit=limit)
    return DismissalsListResponse(items=items)


@router.post(
    "/dismissals",
    response_model=DismissalItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def post_dismissal(
    payload: DismissalCreateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> DismissalItemResponse:
    """Mark a title as 'Not interested' and bump users.data_version (D-7, R3)."""
    try:
        item = await dismiss_media(session, current_user.id, payload)
        await session.commit()
        return item
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.delete("/dismissals/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_dismissal(
    media_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """Undo a 'Not interested' dismissal and bump users.data_version (D-7)."""
    try:
        await undismiss_media(session, current_user.id, media_id)
        await session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
