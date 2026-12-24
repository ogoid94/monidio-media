"""FastAPI router for video games (PRD S-11 to S-13)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.schemas import TitlePageResponse
from app.core.db import get_db_session
from app.games.schemas import (
    GameDetailResponse,
    GameFiltersResponse,
    GameSort,
    GameTimeToBeatResponse,
)
from app.games.service import get_game_detail, get_game_filters, get_time_to_beat, list_games
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(prefix="/games", tags=["games"])


@router.get("", response_model=TitlePageResponse)
async def get_games(
    mode: Literal["discover", "trending", "search"] = Query(default="discover"),
    q: str | None = Query(default=None, max_length=200),
    genre: list[int] = Query(default=[], max_length=50),
    platform: list[int] = Query(default=[], max_length=50),
    year_from: int | None = Query(default=None, ge=1950, le=2100),
    year_to: int | None = Query(default=None, ge=1950, le=2100),
    min_rating: float | None = Query(default=None, ge=0, le=10),
    hide_unreleased: bool = Query(default=False),
    exclude_status: list[str] = Query(default=[], max_length=10),
    sort_by: GameSort = Query(default="popularity"),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> TitlePageResponse:
    """Return a page of Discover, Trending or search results."""
    return await list_games(
        session,
        current_user.id,
        mode=mode,
        q=q,
        show_adult=bool(current_user.settings and current_user.settings.show_adult),
        genres=genre,
        platforms=platform,
        year_from=year_from,
        year_to=year_to,
        min_rating=min_rating,
        hide_unreleased=hide_unreleased,
        exclude_statuses=exclude_status,
        sort_by=sort_by,
        cursor=cursor,
    )


@router.get("/filters", response_model=GameFiltersResponse)
async def get_filters(current_user: User = Depends(get_current_user)) -> GameFiltersResponse:
    """Return the genres and platforms offered in Discover."""
    return await get_game_filters()


@router.get("/{external_id}", response_model=GameDetailResponse)
async def get_game(
    external_id: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> GameDetailResponse:
    """Return one video game by its IGDB ID."""
    detail = await get_game_detail(session, external_id)
    await session.commit()
    return detail


@router.get("/{external_id}/time-to-beat", response_model=GameTimeToBeatResponse)
async def get_game_time_to_beat(
    external_id: str, current_user: User = Depends(get_current_user)
) -> GameTimeToBeatResponse:
    """Return the average completion times. Separate, so it never delays the detail page."""
    return await get_time_to_beat(external_id)
