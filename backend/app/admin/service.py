"""Administrative domain service for jobs, cache metrics, backups, and overrides."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.schemas import (
    BackupHistoryResponse,
    BackupRunItem,
    BackupSummary,
    EnqueueJobRequest,
    EnqueueJobResponse,
    IngestionRunItem,
    IngestionRunsResponse,
)
from app.core.backup.models import BackupRun
from app.core.cache import get_cache_stats
from app.core.jobs import enqueue_job, get_lane_status
from app.ingestion.runs import list_ingestion_runs
from app.screen.models import TmdbOverride
from app.screen.schemas import (
    TmdbOverrideCreate,
    TmdbOverrideItem,
    TmdbOverridesResponse,
)

logger = logging.getLogger(__name__)


async def trigger_admin_job(
    session: AsyncSession,
    body: EnqueueJobRequest,
    *,
    admin_user_id: uuid.UUID,
) -> EnqueueJobResponse:
    """Enqueue a background job triggered by an administrator."""
    job = await enqueue_job(
        session,
        job_type=body.type,
        payload=body.payload,
        created_by=admin_user_id,
    )
    return EnqueueJobResponse(
        id=job.id,
        type=job.type,
        status=job.status,
        lane=job.lane,
        attempts=job.attempts or 0,
        created_at=job.created_at,
    )


async def get_admin_lanes_status(session: AsyncSession) -> dict[str, Any]:
    """Return active execution lane concurrency and queue depths."""
    return await get_lane_status(session)


def get_admin_cache_metrics() -> dict[str, Any]:
    """Return in-memory bounded cache metrics and hit/miss rates."""
    return {name: metrics.model_dump() for name, metrics in get_cache_stats().items()}


async def get_admin_backup_history(
    session: AsyncSession,
    *,
    limit: int = 50,
) -> BackupHistoryResponse:
    """Compute backup execution history, global summary metrics, and warnings."""
    now = datetime.now(UTC)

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

    total_runs_res = await session.execute(select(func.count(BackupRun.id)))
    try:
        total_runs_raw: Any = total_runs_res.scalar_one()
    except Exception:
        total_runs_raw = total_runs_res.scalar_one_or_none()
    try:
        total_runs = int(total_runs_raw or 0)
    except Exception:
        total_runs = len(runs)

    last_success_res = await session.execute(
        select(func.max(BackupRun.finished_at)).where(BackupRun.status == "done")
    )
    last_success_raw = last_success_res.scalar_one_or_none()
    last_success_at: datetime | None = (
        last_success_raw if isinstance(last_success_raw, datetime) else None
    )

    last_failure_res = await session.execute(
        select(func.max(BackupRun.started_at)).where(BackupRun.status == "failed")
    )
    last_failure_raw = last_failure_res.scalar_one_or_none()
    last_failure_at: datetime | None = (
        last_failure_raw if isinstance(last_failure_raw, datetime) else None
    )

    status_summary_res = await session.execute(
        select(BackupRun.status, func.count()).group_by(BackupRun.status)
    )
    status_summary: dict[str, int] = {
        str(row[0]): int(row[1])
        for row in status_summary_res.all()
        if row is not None and len(row) >= 2 and row[0] is not None
    }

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

    return BackupHistoryResponse(items=items, summary=summary, warnings=warnings)


async def get_admin_ingestion_runs(
    session: AsyncSession,
    *,
    limit: int = 50,
) -> IngestionRunsResponse:
    """Return recent catalog ingestion runs."""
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


async def list_admin_tmdb_overrides(session: AsyncSession) -> TmdbOverridesResponse:
    """List all configured TMDB anime segregation overrides (AN-SEG-3)."""
    stmt = select(TmdbOverride).order_by(TmdbOverride.updated_at.desc())
    res = await session.execute(stmt)
    rows = list(res.scalars().all())
    return TmdbOverridesResponse(
        items=[TmdbOverrideItem.model_validate(r) for r in rows]
    )


async def upsert_admin_tmdb_override(
    session: AsyncSession,
    body: TmdbOverrideCreate,
) -> TmdbOverrideItem:
    """Create or update a TMDB anime override (force_show or force_hide)."""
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

    await session.flush()
    return TmdbOverrideItem.model_validate(obj)


async def delete_admin_tmdb_override(
    session: AsyncSession,
    *,
    kind: Literal["movie", "tv"],
    tmdb_id: int,
) -> None:
    """Delete a TMDB anime override."""
    await session.execute(
        delete(TmdbOverride).where(
            TmdbOverride.kind == kind,
            TmdbOverride.tmdb_id == tmdb_id,
        )
    )
    await session.flush()
