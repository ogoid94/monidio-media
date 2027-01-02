"""Administrative domain service for jobs, cache metrics, backups, and overrides."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.schemas import (
    AdminSettings,
    AdminUserItem,
    AdminUsersResponse,
    ApiKeyItem,
    ApiKeysResponse,
    BackupHistoryResponse,
    BackupRunItem,
    BackupSummary,
    EnqueueJobRequest,
    EnqueueJobResponse,
    FailedJobItem,
    FinishedJobItem,
    IngestionRunItem,
    IngestionRunsResponse,
    JobFailuresResponse,
    LatestRunsResponse,
)
from app.core.app_settings import get_weekly_refresh
from app.core.backup.models import BackupRun
from app.core.cache import get_cache_stats
from app.core.config import Settings, get_settings
from app.core.datetime_utils import resolve_user_tz
from app.core.jobs import (
    InvalidJobPayloadError,
    InvalidJobTypeError,
    Job,
    JobStatus,
    JobType,
    enqueue_job,
    get_lane_status,
)
from app.core.upstream import KeyStatus
from app.games.service import check_igdb_keys
from app.ingestion.models import IngestionRun
from app.ingestion.runs import latest_ingestion_runs, list_ingestion_runs
from app.screen.models import TmdbOverride
from app.screen.schemas import (
    TmdbOverrideCreate,
    TmdbOverrideItem,
    TmdbOverridesResponse,
)
from app.screen.service import get_mdblist_client, get_tmdb_client
from app.users.models import User, UserSettings

logger = logging.getLogger(__name__)

#: What a request may set. Handlers also read file paths from the payload, which never come from
#: a request: they would let an admin read and delete files of the worker.
JOB_OPTIONS: dict[str, set[str]] = {
    JobType.MAL_SYNC: {"seasons", "full_history"},
    JobType.IMDB_REFRESH: {"min_votes", "wr_m"},
}


async def check_admin_api_keys(settings: Settings) -> ApiKeysResponse:
    """Test every API key that is set. Which variables are empty is reported, never a value."""

    async def check(
        api: Literal["tmdb", "mdblist", "igdb"],
        values: dict[str, str],
        ask: Callable[[], Awaitable[KeyStatus]],
    ) -> ApiKeyItem:
        missing = [name for name, value in values.items() if not value.strip()]
        return ApiKeyItem(api=api, status="missing" if missing else await ask(), missing=missing)

    return ApiKeysResponse(
        items=await asyncio.gather(
            check(
                "tmdb", {"TMDB_API_KEY": settings.tmdb_api_key}, get_tmdb_client().check_key
            ),
            check(
                "mdblist",
                {"MDBLIST_API_KEY": settings.mdblist_api_key},
                get_mdblist_client().check_key,
            ),
            check(
                "igdb",
                {
                    "IGDB_CLIENT_ID": settings.igdb_client_id,
                    "IGDB_CLIENT_SECRET": settings.igdb_client_secret,
                },
                check_igdb_keys,
            ),
        )
    )


async def get_admin_app_settings(
    session: AsyncSession, *, admin_user_id: uuid.UUID
) -> AdminSettings:
    """Return the settings of the whole installation."""
    enabled, timezone = await get_weekly_refresh(session)
    if not enabled:  # it would follow the admin who switches it on
        timezone = await session.scalar(
            select(UserSettings.timezone).where(UserSettings.user_id == admin_user_id)
        )
    return AdminSettings(
        weekly_refresh=enabled, weekly_refresh_timezone=resolve_user_tz(timezone)[1]
    )


async def trigger_admin_job(
    session: AsyncSession,
    body: EnqueueJobRequest,
    *,
    admin_user_id: uuid.UUID,
) -> EnqueueJobResponse:
    """Enqueue a background job triggered by an administrator."""
    if body.type in (JobType.BOARDGAME_IMPORT, JobType.IMPORT_FILE):
        raise InvalidJobTypeError(body.type)  # needs an uploaded file
    unknown = set(body.payload or {}) - JOB_OPTIONS.get(body.type, set())
    if unknown:
        raise InvalidJobPayloadError(f"Unknown job options: {', '.join(sorted(unknown))}")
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


def _to_run_item(run: IngestionRun) -> IngestionRunItem:
    return IngestionRunItem(
        id=run.id,
        source=run.source,
        started_at=run.started_at,
        finished_at=run.finished_at,
        status=run.status,
        counts=run.counts or {},
        log_tail=run.log_tail,
        started_by=run.started_by,
    )


async def get_admin_ingestion_runs(
    session: AsyncSession,
    *,
    limit: int = 50,
) -> IngestionRunsResponse:
    """Return recent catalog ingestion runs."""
    runs = await list_ingestion_runs(session, limit=limit)
    return IngestionRunsResponse(
        items=[_to_run_item(r) for r in runs]
    )


async def get_admin_latest_runs(session: AsyncSession) -> LatestRunsResponse:
    """Return how the last job of every type ended, and the last run of every source."""
    jobs = await session.execute(
        select(Job.type, Job.status, Job.finished_at, Job.error)
        .ext(distinct_on(Job.type))
        .where(Job.status.in_((JobStatus.DONE.value, JobStatus.FAILED.value)))
        .order_by(Job.type, func.coalesce(Job.finished_at, Job.created_at).desc())
    )
    return LatestRunsResponse(
        jobs=[
            FinishedJobItem(
                type=row.type, status=row.status, finished_at=row.finished_at, error=row.error
            )
            for row in jobs
        ],
        runs=[_to_run_item(r) for r in await latest_ingestion_runs(session)],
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
    changes = {"action": body.action, "note": body.note, "updated_at": datetime.now(UTC)}
    result = await session.execute(
        pg_insert(TmdbOverride)
        .values(kind=body.kind, tmdb_id=body.tmdb_id, **changes)
        .on_conflict_do_update(
            index_elements=[TmdbOverride.kind, TmdbOverride.tmdb_id], set_=changes
        )
        .returning(TmdbOverride)
        .execution_options(populate_existing=True)
    )
    return TmdbOverrideItem.model_validate(result.scalar_one())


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


def _to_admin_user_item(user: User, *, is_admin: bool) -> AdminUserItem:
    return AdminUserItem(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        is_disabled=bool(user.is_disabled),
        is_admin=is_admin,
        created_at=user.created_at,
        last_seen_at=user.last_seen_at,
    )


async def list_admin_users(
    session: AsyncSession,
    *,
    settings: Settings | None = None,
) -> AdminUsersResponse:
    """List all user accounts ordered by newest first (U-5)."""
    resolved_settings = settings or get_settings()
    stmt = select(User).order_by(User.created_at.desc())
    res = await session.execute(stmt)
    users = list(res.scalars().all())
    return AdminUsersResponse(
        items=[
            _to_admin_user_item(u, is_admin=resolved_settings.is_admin(u.email))
            for u in users
        ]
    )


async def set_admin_user_disabled(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    is_disabled: bool,
    acting_admin_id: uuid.UUID,
    settings: Settings | None = None,
) -> AdminUserItem:
    """Enable or disable a user account, preventing self-disable."""
    if user_id == acting_admin_id and is_disabled:
        raise ValueError("Cannot disable your own admin account.")

    res = await session.execute(select(User).where(User.id == user_id))
    user = res.scalar_one_or_none()
    if user is None:
        raise LookupError(f"User {user_id} not found")

    user.is_disabled = is_disabled
    await session.flush()
    resolved_settings = settings or get_settings()
    return _to_admin_user_item(user, is_admin=resolved_settings.is_admin(user.email))


async def delete_admin_user(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    acting_admin_id: uuid.UUID,
) -> None:
    """Permanently delete a user and all cascading user data (U-5)."""
    if user_id == acting_admin_id:
        raise ValueError("Cannot delete your own admin account.")

    res = await session.execute(select(User).where(User.id == user_id))
    user = res.scalar_one_or_none()
    if user is None:
        raise LookupError(f"User {user_id} not found")

    await session.execute(delete(User).where(User.id == user_id))
    await session.flush()


async def get_admin_job_failures(
    session: AsyncSession,
    *,
    limit: int = 20,
) -> JobFailuresResponse:
    """Return recent failed jobs, total failure count, and lost-lease count."""
    failed_stmt = (
        select(Job)
        .where(Job.status == JobStatus.FAILED.value)
        .order_by(Job.finished_at.desc().nullslast(), Job.created_at.desc())
        .limit(limit)
    )
    failed_res = await session.execute(failed_stmt)
    failed_jobs = list(failed_res.scalars().all())

    failed_count_res = await session.execute(
        select(func.count(Job.id)).where(Job.status == JobStatus.FAILED.value)
    )
    failed_count = int(failed_count_res.scalar_one() or 0)

    lost_leases_res = await session.execute(
        select(func.count(Job.id)).where(
            or_(
                Job.attempts > 1,
                and_(Job.status == JobStatus.QUEUED.value, Job.attempts >= 1),
                and_(
                    Job.status == JobStatus.FAILED.value,
                    Job.error.ilike("%reaped%"),
                ),
            )
        )
    )
    lost_leases_count = int(lost_leases_res.scalar_one() or 0)

    return JobFailuresResponse(
        lost_leases_count=lost_leases_count,
        failed_count=failed_count,
        items=[
            FailedJobItem(
                id=j.id,
                type=j.type,
                lane=j.lane,
                attempts=j.attempts or 0,
                error=j.error,
                started_at=j.started_at,
                finished_at=j.finished_at,
                created_at=j.created_at,
            )
            for j in failed_jobs
        ],
    )
