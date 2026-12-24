"""Admin API endpoints for background jobs, system observability, and backups."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.schemas import (
    AdminUserItem,
    AdminUsersResponse,
    AdminUserUpdate,
    ApiKeyStatus,
    BackupHistoryResponse,
    EnqueueJobRequest,
    EnqueueJobResponse,
    IngestionRunsResponse,
    JobFailuresResponse,
    LanesStatusResponse,
)
from app.admin.service import (
    delete_admin_tmdb_override,
    delete_admin_user,
    get_admin_backup_history,
    get_admin_cache_metrics,
    get_admin_ingestion_runs,
    get_admin_job_failures,
    get_admin_lanes_status,
    list_admin_tmdb_overrides,
    list_admin_users,
    set_admin_user_disabled,
    trigger_admin_job,
    upsert_admin_tmdb_override,
)
from app.core.cache import CacheMetrics
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.core.jobs import InvalidJobTypeError, JobAlreadyActiveError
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
    except InvalidJobTypeError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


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


@router.get("/api-keys", response_model=ApiKeyStatus)
async def get_api_key_status(
    current_admin: User = Depends(require_admin),
    settings: Settings = Depends(get_settings),
) -> ApiKeyStatus:
    """Report which external API keys are configured, without exposing them."""
    return ApiKeyStatus(
        tmdb=bool(settings.tmdb_api_key.strip()),
        mdblist=bool(settings.mdblist_api_key.strip()),
        igdb=bool(settings.igdb_client_id.strip() and settings.igdb_client_secret.strip()),
    )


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
