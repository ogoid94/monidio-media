"""FastAPI router for board games (PRD S-8 to S-10)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.boardgames.schemas import (
    BoardGameCreate,
    BoardGameCreateResponse,
    BoardGameDetailResponse,
    BoardGameSort,
)
from app.boardgames.service import add_board_game, browse_board_games, get_board_game_detail
from app.boardgames.subdomains import Subdomain
from app.catalog.schemas import TitlePageResponse
from app.core.db import get_db_session
from app.core.jobs import JobType
from app.core.upload_jobs import UploadJobResponse, store_and_enqueue
from app.users.dependencies import get_current_admin, get_current_user
from app.users.models import User

router = APIRouter(tags=["boardgames"])


@router.get("/boardgames", response_model=TitlePageResponse)
async def get_board_games(
    q: str | None = Query(default=None, max_length=200),
    year_from: int | None = Query(default=None, ge=-5000, le=2100),
    year_to: int | None = Query(default=None, ge=-5000, le=2100),
    players: int | None = Query(default=None, ge=1, le=999),
    max_playtime: int | None = Query(default=None, ge=1, le=100_000),
    min_weight: float | None = Query(default=None, ge=1, le=5),
    below_weight: float | None = Query(default=None, ge=1, le=5),
    subdomain: Subdomain | None = Query(default=None),
    sort_by: BoardGameSort = Query(default="geek_rating"),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> TitlePageResponse:
    """Browse and search the uploaded catalogue."""
    return await browse_board_games(
        session,
        current_user.id,
        q=q,
        year_from=year_from,
        year_to=year_to,
        players=players,
        max_playtime=max_playtime,
        min_weight=min_weight,
        below_weight=below_weight,
        subdomain=subdomain,
        sort_by=sort_by,
        cursor=cursor,
    )


@router.post(
    "/boardgames", response_model=BoardGameCreateResponse, status_code=status.HTTP_201_CREATED
)
async def post_board_game(
    payload: BoardGameCreate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> BoardGameCreateResponse:
    """Add a game that isn't in the catalogue."""
    result = await add_board_game(session, payload)
    await session.commit()
    return result


@router.get("/boardgames/{external_id}", response_model=BoardGameDetailResponse)
async def get_board_game(
    external_id: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> BoardGameDetailResponse:
    """Return one board game by its BGG ID."""
    return await get_board_game_detail(session, external_id)


@router.post(
    "/admin/boardgames/upload",
    response_model=UploadJobResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["admin"],
)
async def upload_board_games(
    file: UploadFile = File(...),
    current_admin: User = Depends(get_current_admin),
    session: AsyncSession = Depends(get_db_session),
) -> UploadJobResponse:
    """Store an uploaded CSV and enqueue the import job."""
    return await store_and_enqueue(
        session,
        file,
        source="boardgames",
        job_type=JobType.BOARDGAME_IMPORT,
        admin_id=current_admin.id,
        busy_message="Another board game file is still being loaded.",
    )
