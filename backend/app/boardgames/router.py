"""FastAPI router for board games (PRD S-8 to S-10)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.boardgames.job import DEFAULT_PER_YEAR
from app.boardgames.schemas import (
    BoardGameCreate,
    BoardGameCreateResponse,
    BoardGameDetailResponse,
    BoardGameSort,
    BoardGameUploadResponse,
)
from app.boardgames.service import add_board_game, browse_board_games, get_board_game_detail
from app.catalog.schemas import TitlePageResponse
from app.core.db import get_db_session
from app.core.jobs import JobAlreadyActiveError, JobType, enqueue_job
from app.core.uploads import (
    InvalidUploadArchiveError,
    UploadTooLargeError,
    delete_upload_file,
    save_streamed_upload,
)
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
    response_model=BoardGameUploadResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["admin"],
)
async def upload_board_games(
    file: UploadFile = File(...),
    per_year: int = Form(default=DEFAULT_PER_YEAR, ge=1, le=500),
    current_admin: User = Depends(get_current_admin),
    session: AsyncSession = Depends(get_db_session),
) -> BoardGameUploadResponse:
    """Store an uploaded CSV and enqueue the import job."""
    admin_id = current_admin.id
    try:
        path, file_name = await save_streamed_upload(file, user_id=admin_id, source="boardgames")
    except UploadTooLargeError as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)) from exc
    except InvalidUploadArchiveError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        job = await enqueue_job(
            session,
            JobType.BOARDGAME_IMPORT,
            payload={"stored_path": str(path), "file_name": file_name, "per_year": per_year},
            created_by=admin_id,
        )
        await session.commit()
    except JobAlreadyActiveError as exc:
        delete_upload_file(path)
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Another board game file is still being loaded."
        ) from exc
    except Exception:
        delete_upload_file(path)
        raise
    return BoardGameUploadResponse(job_id=job.id, file_name=file_name)
