"""Admin API endpoints for background jobs, system observability, and backups."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.schemas import (
    AdminSettings,
    AdminSettingsUpdate,
    AdminUserItem,
    AdminUsersResponse,
    AdminUserUpdate,
    ApiKeysResponse,
    BackupHistoryResponse,
    EnqueueJobRequest,
    EnqueueJobResponse,
    IngestionRunsResponse,
    JobFailuresResponse,
    LanesStatusResponse,
    LatestRunsResponse,
)
from app.admin.service import (
    check_admin_api_keys,
    delete_admin_tmdb_override,
    delete_admin_user,
    get_admin_app_settings,
    get_admin_backup_history,
    get_admin_cache_metrics,
    get_admin_ingestion_runs,
    get_admin_job_failures,
    get_admin_lanes_status,
    get_admin_latest_runs,
    list_admin_tmdb_overrides,
    list_admin_users,
    set_admin_user_disabled,
    trigger_admin_job,
    upsert_admin_tmdb_override,
)
from app.core.app_settings import set_weekly_refresh
from app.core.cache import CacheMetrics
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.core.jobs import (
    InvalidJobPayloadError,
    InvalidJobTypeError,
    JobAlreadyActiveError,
    JobType,
)
from app.core.upload_jobs import UploadJobResponse, store_and_enqueue
from app.screen.schemas import (
    TmdbOverrideCreate,
    TmdbOverrideItem,
    TmdbOverridesResponse,
)
from app.users.dependencies import get_current_admin
from app.users.models import User

logger = logging.getLogger(__name__)

require_admin = get_current_admin

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/settings", response_model=AdminSettings)
async def get_settings_of_app(
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AdminSettings:
    """Return the settings of the whole installation."""
    return await get_admin_app_settings(session, admin_user_id=current_admin.id)


@router.patch("/settings", response_model=AdminSettings)
async def update_settings_of_app(
    body: AdminSettingsUpdate,
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> AdminSettings:
    """Change the settings of the whole installation."""
    await set_weekly_refresh(session, body.weekly_refresh, admin_id=current_admin.id)
    await session.commit()
    return await get_admin_app_settings(session, admin_user_id=current_admin.id)


@router.post("/jobs", status_code=status.HTTP_201_CREATED, response_model=EnqueueJobResponse)
async def trigger_job(
    body: EnqueueJobRequest,
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> EnqueueJobResponse:
    """Enqueue a background job from administrative trigger."""
    try:
        res = await trigger_admin_job(session, body, admin_user_id=current_admin.id)
        await session.commit()
        return res
    except JobAlreadyActiveError as exc:
        logger.info(
            "Admin job trigger rejected for %s: already active (job_id=%s)",
            exc.job_type,
            exc.active_job_id,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "already_running",
                "message": str(exc),
                "job_id": str(exc.active_job_id) if exc.active_job_id else None,
                "status": exc.status,
            },
        ) from exc
    except (InvalidJobTypeError, InvalidJobPayloadError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post(
    "/anime/upload", status_code=status.HTTP_201_CREATED, response_model=UploadJobResponse
)
async def upload_anime(
    file: UploadFile = File(...),
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> UploadJobResponse:
    """Load the anime catalogue from a file instead of downloading it from Kaggle."""
    return await store_and_enqueue(
        session,
        file,
        source="anilist",
        job_type=JobType.ANILIST_INGEST,
        admin_id=current_admin.id,
        busy_message="The anime catalogue is being updated right now. Try again when it is done.",
    )


@router.post("/mal/upload", status_code=status.HTTP_201_CREATED, response_model=UploadJobResponse)
async def upload_mal_stats(
    file: UploadFile = File(...),
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> UploadJobResponse:
    """Load MyAnimeList scores and member counts from a file."""
    return await store_and_enqueue(
        session,
        file,
        source="mal_stats",
        job_type=JobType.MAL_SYNC,
        admin_id=current_admin.id,
        busy_message="MAL data is being updated right now. Try again when it is done.",
    )


@router.get("/jobs/lanes", response_model=LanesStatusResponse)
async def get_job_lanes_status(
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> Any:
    """Inspect active execution lane concurrency and queue depths."""
    return await get_admin_lanes_status(session)


@router.get("/cache", response_model=dict[str, CacheMetrics])
async def get_cache_metrics(
    current_admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Inspect in-memory bounded cache metrics and hit/miss rates."""
    return get_admin_cache_metrics()


@router.get("/api-keys", response_model=ApiKeysResponse)
async def get_api_key_status(
    current_admin: User = Depends(require_admin),
    settings: Settings = Depends(get_settings),
) -> ApiKeysResponse:
    """Test the external API keys with one small request each, without exposing them."""
    return await check_admin_api_keys(settings)


@router.get("/backups", response_model=BackupHistoryResponse)
async def get_backup_history(
    limit: int = Query(50, ge=1, le=500),
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> BackupHistoryResponse:
    """Inspect backup execution history, summary statistics, and operational warnings."""
    return await get_admin_backup_history(session, limit=limit)


@router.get("/ingestion-runs", response_model=IngestionRunsResponse)
async def get_ingestion_runs(
    limit: int = Query(50, ge=1, le=200),
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> IngestionRunsResponse:
    """Return recent catalog ingestion runs."""
    return await get_admin_ingestion_runs(session, limit=limit)


@router.get("/latest-runs", response_model=LatestRunsResponse)
async def get_latest_runs(
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> LatestRunsResponse:
    """Return how the last job of every type and the last run of every source ended."""
    return await get_admin_latest_runs(session)


@router.get("/overrides", response_model=TmdbOverridesResponse)
async def list_tmdb_overrides(
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> TmdbOverridesResponse:
    """List all configured TMDB anime segregation overrides (AN-SEG-3)."""
    return await list_admin_tmdb_overrides(session)


@router.post(
    "/overrides",
    status_code=status.HTTP_201_CREATED,
    response_model=TmdbOverrideItem,
)
async def upsert_tmdb_override(
    body: TmdbOverrideCreate,
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> TmdbOverrideItem:
    """Create or update a TMDB anime override (force_show or force_hide)."""
    item = await upsert_admin_tmdb_override(session, body)
    await session.commit()
    return item


@router.delete(
    "/overrides/{kind}/{tmdb_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_tmdb_override(
    kind: Literal["movie", "tv"],
    tmdb_id: int,
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Delete a TMDB anime override."""
    await delete_admin_tmdb_override(session, kind=kind, tmdb_id=tmdb_id)
    await session.commit()


@router.get("/jobs/failures", response_model=JobFailuresResponse)
async def get_job_failures(
    limit: int = Query(20, ge=1, le=100),
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> JobFailuresResponse:
    """Inspect recent failed jobs and lost-lease counts."""
    return await get_admin_job_failures(session, limit=limit)


@router.get("/users", response_model=AdminUsersResponse)
async def get_users(
    current_admin: User = Depends(require_admin),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> AdminUsersResponse:
    """List all registered user accounts (U-5)."""
    return await list_admin_users(session, settings=settings)


@router.patch("/users/{user_id}", response_model=AdminUserItem)
async def update_user_status(
    user_id: uuid.UUID,
    body: AdminUserUpdate,
    current_admin: User = Depends(require_admin),
    settings: Settings = Depends(get_settings),
    session: AsyncSession = Depends(get_db_session),
) -> AdminUserItem:
    """Enable or disable a user account (U-5)."""
    try:
        item = await set_admin_user_disabled(
            session,
            user_id=user_id,
            is_disabled=body.is_disabled,
            acting_admin_id=current_admin.id,
            settings=settings,
        )
        await session.commit()
        return item
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: uuid.UUID,
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Permanently delete a user account and all cascading data (U-5)."""
    try:
        await delete_admin_user(
            session,
            user_id=user_id,
            acting_admin_id=current_admin.id,
        )
        await session.commit()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
