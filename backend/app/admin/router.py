"""Admin API endpoints for background jobs, system observability, and backups."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.schemas import (
    BackupHistoryResponse,
    BackupRunItem,
    BackupSummary,
    EnqueueJobRequest,
    EnqueueJobResponse,
    IngestionRunItem,
    IngestionRunsResponse,
    LanesStatusResponse,
)
from app.core.backup.models import BackupRun
from app.core.cache import CacheMetrics, get_cache_stats
from app.core.db import get_db_session
from app.core.jobs import (
    InvalidJobTypeError,
    JobAlreadyActiveError,
    enqueue_job,
    get_lane_status,
)
from app.screen.schemas import (
    TmdbOverrideCreate,
    TmdbOverrideItem,
    TmdbOverridesResponse,
)
from app.users.dependencies import get_current_admin
from app.users.models import User

logger = logging.getLogger(__name__)

# Alias for admin authorization dependency
require_admin = get_current_admin

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/jobs", status_code=status.HTTP_201_CREATED, response_model=EnqueueJobResponse)
async def trigger_job(
    body: EnqueueJobRequest,
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> EnqueueJobResponse:
    """Enqueue a background job from administrative trigger.

    Returns 201 Created if enqueued.
    Returns 409 Conflict if an active job of this type is already queued or running (AC-11).
    """
    try:
        job = await enqueue_job(
            session,
            job_type=body.type,
            payload=body.payload,
            created_by=current_admin.id,
        )
        await session.commit()
        return EnqueueJobResponse(
            id=job.id,
            type=job.type,
            status=job.status,
            lane=job.lane,
            attempts=job.attempts or 0,
            created_at=job.created_at,
        )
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
    return await get_lane_status(session)


@router.get("/cache", response_model=dict[str, CacheMetrics])
async def get_cache_metrics(
    current_admin: User = Depends(require_admin),
) -> dict[str, Any]:
    """Inspect in-memory bounded cache metrics and hit/miss rates."""
    return {name: metrics.model_dump() for name, metrics in get_cache_stats().items()}


@router.get("/backups", response_model=BackupHistoryResponse)
async def get_backup_history(
    limit: int = Query(50, ge=1, le=500),
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> BackupHistoryResponse:
    """Inspect backup execution history, summary statistics, and operational warnings."""
    now = datetime.now(UTC)

    # 1. Fetch paginated recent backup runs for display
    stmt = (
        select(BackupRun)
        .order_by(BackupRun.created_at.desc(), BackupRun.started_at.desc())
        .limit(limit)
    )
    res = await session.execute(stmt)
    runs = list(res.scalars().all())

    items = [
        BackupRunItem(
            id=r.id,
            started_at=r.started_at,
            finished_at=r.finished_at,
            status=r.status,
            file_name=r.file_name,
            size_bytes=r.size_bytes,
            duration_ms=r.duration_ms,
            error_message=r.error_message,
            created_at=r.created_at,
        )
        for r in runs
    ]

    # 2. Compute aggregate summary metrics across the entire backup_runs table via SQL aggregates
    total_runs_stmt = select(func.count(BackupRun.id))
    total_runs_res = await session.execute(total_runs_stmt)
    total_runs_raw: Any
    try:
        total_runs_raw = total_runs_res.scalar_one()
    except Exception:
        total_runs_raw = total_runs_res.scalar_one_or_none()
    try:
        total_runs = int(total_runs_raw or 0)
    except Exception:
        total_runs = len(runs)

    last_success_stmt = (
        select(func.max(BackupRun.finished_at))
        .where(BackupRun.status == "done")
    )
    last_success_res = await session.execute(last_success_stmt)
    last_success_raw = last_success_res.scalar_one_or_none()
    last_success_at: datetime | None = (
        last_success_raw if isinstance(last_success_raw, datetime) else None
    )

    last_failure_stmt = (
        select(func.max(BackupRun.started_at))
        .where(BackupRun.status == "failed")
    )
    last_failure_res = await session.execute(last_failure_stmt)
    last_failure_raw = last_failure_res.scalar_one_or_none()
    last_failure_at: datetime | None = (
        last_failure_raw if isinstance(last_failure_raw, datetime) else None
    )

    status_summary_stmt = (
        select(BackupRun.status, func.count())
        .group_by(BackupRun.status)
    )
    status_summary_res = await session.execute(status_summary_stmt)
    status_summary: dict[str, int] = {
        str(row[0]): int(row[1])
        for row in status_summary_res.all()
        if row is not None and len(row) >= 2 and row[0] is not None
    }



    # 3. Evaluate operational warnings using global aggregates and latest run
    warnings: list[str] = []
    if total_runs == 0:
        warnings.append("No backups recorded.")
    else:
        success_ts = (
            last_success_at
            if (last_success_at is None or last_success_at.tzinfo)
            else last_success_at.replace(tzinfo=UTC)
        )
        if success_ts is None or (now - success_ts) > timedelta(hours=36):
            warnings.append("Backup overdue: No successful backup in the last 36 hours.")

    if items and items[0].status == "failed":
        warnings.append("Recent backup failure: Latest backup attempt failed.")

    for item in items:
        started_ts = (
            item.started_at
            if item.started_at.tzinfo
            else item.started_at.replace(tzinfo=UTC)
        )
        if item.status == "running" and (now - started_ts) > timedelta(hours=2):
            warnings.append(
                "Stalled backup: A backup run has been in 'running' status for over 2 hours."
            )
            break

    summary = BackupSummary(
        total_runs=total_runs,
        last_success_at=last_success_at,
        last_failure_at=last_failure_at,
        status_summary=status_summary,
    )

    return BackupHistoryResponse(
        items=items,
        summary=summary,
        warnings=warnings,
    )


@router.get("/ingestion-runs", response_model=IngestionRunsResponse)
async def get_ingestion_runs(
    limit: int = Query(50, ge=1, le=200),
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> IngestionRunsResponse:
    """Return recent catalog ingestion runs (AniList, MAL, IMDb, AniList Airing)."""
    from app.ingestion.runs import list_ingestion_runs

    runs = await list_ingestion_runs(session, limit=limit)
    return IngestionRunsResponse(
        items=[
            IngestionRunItem(
                id=r.id,
                source=r.source,
                started_at=r.started_at,
                finished_at=r.finished_at,
                status=r.status,
                counts=r.counts or {},
                log_tail=r.log_tail,
                started_by=r.started_by,
            )
            for r in runs
        ]
    )


@router.get("/overrides", response_model=TmdbOverridesResponse)
async def list_tmdb_overrides(
    current_admin: User = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> TmdbOverridesResponse:
    """List all configured TMDB anime segregation overrides (AN-SEG-3)."""
    from app.screen.models import TmdbOverride
    from app.screen.schemas import TmdbOverrideItem, TmdbOverridesResponse

    stmt = select(TmdbOverride).order_by(TmdbOverride.updated_at.desc())
    res = await session.execute(stmt)
    rows = list(res.scalars().all())
    return TmdbOverridesResponse(
        items=[TmdbOverrideItem.model_validate(r) for r in rows]
    )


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
    from app.screen.models import TmdbOverride
    from app.screen.schemas import TmdbOverrideItem

    now = datetime.now(UTC)
    stmt = select(TmdbOverride).where(
        TmdbOverride.kind == body.kind,
        TmdbOverride.tmdb_id == body.tmdb_id,
    )
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing is not None:
        existing.action = body.action
        existing.note = body.note
        existing.updated_at = now
        obj = existing
    else:
        obj = TmdbOverride(
            kind=body.kind,
            tmdb_id=body.tmdb_id,
            action=body.action,
            note=body.note,
            updated_at=now,
        )
        session.add(obj)

    await session.commit()
    return TmdbOverrideItem.model_validate(obj)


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
    from sqlalchemy import delete

    from app.screen.models import TmdbOverride

    await session.execute(
        delete(TmdbOverride).where(
            TmdbOverride.kind == kind,
            TmdbOverride.tmdb_id == tmdb_id,
        )
    )
    await session.commit()



