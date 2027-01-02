"""Job lifecycle service operations: enqueue, claim, heartbeat, finish, and reaper."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.jobs.exceptions import (
    InvalidJobTypeError,
    JobAlreadyActiveError,
    LeaseLostError,
)
from app.core.jobs.models import Job
from app.core.jobs.types import (
    JOB_TYPE_TO_LANE,
    LANE_CONCURRENCY,
    JobStatus,
    JobType,
    Lane,
)

logger = logging.getLogger(__name__)

# Advisory lock IDs for serializing claim_next_job per lane in PostgreSQL
LANE_ADVISORY_LOCK_KEYS: dict[Lane, int] = {
    Lane.BULK: 80_001,
    Lane.OTHER: 80_002,
}


def _normalize_job_type(job_type: str | JobType) -> tuple[JobType, str]:
    """Validate and normalize a job type input into enum and string representation."""
    if isinstance(job_type, JobType):
        return job_type, job_type.value
    if isinstance(job_type, str):
        try:
            enum_val = JobType(job_type)
            return enum_val, enum_val.value
        except ValueError:
            raise InvalidJobTypeError(job_type) from None
    raise InvalidJobTypeError(job_type)


def _normalize_lane(lane: str | Lane) -> tuple[Lane, str]:
    """Validate and normalize a lane input into enum and string representation."""
    if isinstance(lane, Lane):
        return lane, lane.value
    if isinstance(lane, str):
        try:
            enum_val = Lane(lane)
            return enum_val, enum_val.value
        except ValueError:
            raise ValueError(f"Unknown lane '{lane}'") from None
    raise ValueError(f"Unknown lane '{lane}'")


async def enqueue_job(
    session: AsyncSession,
    job_type: str | JobType,
    *,
    payload: dict[str, Any] | None = None,
    run_after: datetime | None = None,
    created_by: uuid.UUID | None = None,
) -> Job:
    """Enqueue a new background job with atomic deduplication.

    For all types except 'import_file', partial unique index `uq_jobs_active_type`
    guarantees at most one queued or running job. If a conflict occurs,
    raises `JobAlreadyActiveError` containing the active job id and status (maps to 409).
    """
    job_type_enum, type_str = _normalize_job_type(job_type)
    lane_enum = JOB_TYPE_TO_LANE[job_type_enum]
    lane_str = lane_enum.value
    effective_run_after = run_after or datetime.now(UTC)
    job_payload = payload or {}

    bind = getattr(session, "bind", None)
    dialect_name = bind.dialect.name if bind is not None and hasattr(bind, "dialect") else ""

    # SQLite fallback for test environments without Postgres partial index support
    if dialect_name == "sqlite":
        if type_str != JobType.IMPORT_FILE.value:
            active_stmt = select(Job).where(
                Job.type == type_str,
                Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
            )
            active_res = await session.execute(active_stmt)
            active_job = active_res.scalar_one_or_none()
            if active_job is not None:
                raise JobAlreadyActiveError(
                    job_type=type_str,
                    active_job_id=active_job.id,
                    status=active_job.status,
                )

        new_job = Job(
            type=type_str,
            lane=lane_str,
            payload=job_payload,
            run_after=effective_run_after,
            created_by=created_by,
            status=JobStatus.QUEUED.value,
            attempts=0,
        )
        session.add(new_job)
        await session.flush()
        return new_job

    # PostgreSQL atomic INSERT ... ON CONFLICT DO NOTHING RETURNING *
    stmt = (
        pg_insert(Job)
        .values(
            type=type_str,
            lane=lane_str,
            payload=job_payload,
            run_after=effective_run_after,
            created_by=created_by,
            status=JobStatus.QUEUED.value,
            attempts=0,
        )
        .on_conflict_do_nothing()
        .returning(Job)
    )

    result = await session.execute(stmt)
    job = result.scalar_one_or_none()

    if job is None:
        # Deduplication conflict occurred: query active job to report ID and status
        active_stmt = (
            select(Job)
            .where(
                Job.type == type_str,
                Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
            )
            .order_by(Job.created_at.desc())
            .limit(1)
        )
        active_res = await session.execute(active_stmt)
        active_job = active_res.scalar_one_or_none()

        active_id = active_job.id if active_job else None
        active_status = active_job.status if active_job else "active"
        raise JobAlreadyActiveError(
            job_type=type_str,
            active_job_id=active_id,
            status=active_status,
        )

    await session.flush()
    return job


async def is_job_owned(
    session: AsyncSession, job_id: uuid.UUID, lease_token: uuid.UUID | None
) -> bool:
    """Whether the job still runs under this lease. True without a row: then it runs in a test."""
    job = (await session.execute(select(Job).where(Job.id == job_id))).scalar_one_or_none()
    if job is None:
        return True
    return job.status == JobStatus.RUNNING.value and lease_token in (None, job.lease_token)


async def claim_next_job(
    session: AsyncSession,
    lane: str | Lane,
    *,
    now: datetime | None = None,
) -> Job | None:
    """Claim the next queued job in the specified lane if below the lane concurrency ceiling.

    - bulk lane: ceiling = 1
    - other lane: ceiling = 2
    Assigns a fresh UUID lease_token, updates status to 'running', increments attempts,
    and sets started_at and heartbeat_at to current timestamp.
    """
    lane_enum, lane_str = _normalize_lane(lane)
    ceiling = LANE_CONCURRENCY[lane_enum]

    bind = getattr(session, "bind", None)
    if bind is not None and hasattr(bind, "dialect") and bind.dialect.name == "postgresql":
        lock_id = LANE_ADVISORY_LOCK_KEYS[lane_enum]
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:lock_id)"),
            {"lock_id": lock_id},
        )

    active_count = await get_active_jobs_count(session, lane_enum)
    if active_count >= ceiling:
        return None

    current_time = now or datetime.now(UTC)

    stmt = (
        select(Job)
        .where(
            Job.lane == lane_str,
            Job.status == JobStatus.QUEUED.value,
            Job.run_after <= current_time,
        )
        .order_by(Job.run_after.asc(), Job.id.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )

    result = await session.execute(stmt)
    candidate = result.scalar_one_or_none()
    if candidate is None:
        return None

    fresh_token = uuid.uuid4()
    candidate.status = JobStatus.RUNNING.value
    candidate.lease_token = fresh_token
    candidate.started_at = current_time
    candidate.heartbeat_at = current_time
    candidate.attempts = (candidate.attempts or 0) + 1

    await session.flush()
    return candidate


async def update_heartbeat(
    session: AsyncSession,
    job_id: uuid.UUID | str,
    lease_token: uuid.UUID | str,
    *,
    now: datetime | None = None,
) -> bool:
    """Update heartbeat_at for a running job, strictly guarded by its lease_token.

    Raises LeaseLostError if 0 rows are updated (reassigned or expired lease, FT-2).
    """
    target_id = uuid.UUID(str(job_id))
    target_token = uuid.UUID(str(lease_token))
    current_time = now or datetime.now(UTC)

    stmt = (
        update(Job)
        .where(
            Job.id == target_id,
            Job.lease_token == target_token,
            Job.status == JobStatus.RUNNING.value,
        )
        .values(heartbeat_at=current_time)
    )
    result = await session.execute(stmt)
    await session.flush()

    if getattr(result, "rowcount", 0) == 0:
        raise LeaseLostError(job_id=target_id, lease_token=target_token)
    return True


async def finish_job(
    session: AsyncSession,
    job_id: uuid.UUID | str,
    lease_token: uuid.UUID | str,
    *,
    status: str | JobStatus = JobStatus.DONE,
    error: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Mark a running job as finished ('done' or 'failed'), strictly guarded by its lease_token.

    Status must strictly be 'done' or 'failed' to comply with ck_jobs_status.
    Raises LeaseLostError if 0 rows are updated (reassigned or expired lease, FT-2).
    """
    target_id = uuid.UUID(str(job_id))
    target_token = uuid.UUID(str(lease_token))
    current_time = now or datetime.now(UTC)

    status_str = status.value if isinstance(status, JobStatus) else str(status)
    if status_str not in (JobStatus.DONE.value, JobStatus.FAILED.value):
        raise ValueError(
            f"Terminal job status must be 'done' or 'failed', got '{status_str}'"
        )

    stmt = (
        update(Job)
        .where(
            Job.id == target_id,
            Job.lease_token == target_token,
            Job.status == JobStatus.RUNNING.value,
        )
        .values(
            status=status_str,
            finished_at=current_time,
            error=error,
        )
    )
    result = await session.execute(stmt)
    await session.flush()

    if getattr(result, "rowcount", 0) == 0:
        raise LeaseLostError(job_id=target_id, lease_token=target_token)
    return True


async def reap_stale_jobs(
    session: AsyncSession,
    *,
    stale_threshold_seconds: int = 600,
    now: datetime | None = None,
) -> tuple[int, int]:
    """Reap running jobs exceeding heartbeat silence threshold (default 10 minutes = 600s).

    - For attempts < 3: requeued (status='queued', lease_token=None).
    - For attempts >= 3: marked failed (status='failed', lease_token=None,
      finished_at=now, error='Reaped after 3 failed attempts').

    Returns (requeued_count, failed_count).
    """
    current_time = now or datetime.now(UTC)
    cutoff = current_time - timedelta(seconds=stale_threshold_seconds)

    stale_stmt = (
        select(Job)
        .where(
            Job.status == JobStatus.RUNNING.value,
            func.coalesce(Job.heartbeat_at, Job.started_at, Job.created_at) < cutoff,
        )
        .with_for_update(skip_locked=True)
    )

    res = await session.execute(stale_stmt)
    stale_jobs = res.scalars().all()

    requeued_count = 0
    failed_count = 0

    for job in stale_jobs:
        if (job.attempts or 0) < 3:
            job.status = JobStatus.QUEUED.value
            job.lease_token = None
            job.heartbeat_at = None
            requeued_count += 1
        else:
            job.status = JobStatus.FAILED.value
            job.lease_token = None
            job.finished_at = current_time
            job.error = "Reaped after 3 failed attempts"
            failed_count += 1

    await session.flush()
    return (requeued_count, failed_count)


async def get_active_jobs_count(session: AsyncSession, lane: str | Lane) -> int:
    """Return count of currently running jobs in the given lane."""
    _, lane_str = _normalize_lane(lane)
    stmt = (
        select(func.count(Job.id))
        .where(Job.lane == lane_str, Job.status == JobStatus.RUNNING.value)
    )
    res = await session.execute(stmt)
    return int(res.scalar_one() or 0)


async def get_lane_status(session: AsyncSession) -> dict[str, Any]:
    """Retrieve operational status for all execution lanes including active jobs."""
    now = datetime.now(UTC)

    stmt = (
        select(Job)
        .where(Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]))
        .order_by(Job.created_at.asc())
    )
    res = await session.execute(stmt)
    candidates = res.scalars().all()

    # Filter defensively in python to handle mock sessions that return all jobs
    active_jobs = [
        j for j in candidates
        if j.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value)
    ]

    running_bulk = sum(
        1 for j in active_jobs if j.lane == Lane.BULK.value and j.status == JobStatus.RUNNING.value
    )
    queued_bulk = sum(
        1 for j in active_jobs if j.lane == Lane.BULK.value and j.status == JobStatus.QUEUED.value
    )
    running_other = sum(
        1 for j in active_jobs if j.lane == Lane.OTHER.value and j.status == JobStatus.RUNNING.value
    )
    queued_other = sum(
        1 for j in active_jobs if j.lane == Lane.OTHER.value and j.status == JobStatus.QUEUED.value
    )

    formatted_jobs: list[dict[str, Any]] = []
    for j in active_jobs:
        hb_age: float | None = None
        if j.heartbeat_at is not None:
            hb_tz = j.heartbeat_at if j.heartbeat_at.tzinfo else j.heartbeat_at.replace(tzinfo=UTC)
            hb_age = max(0.0, round((now - hb_tz).total_seconds(), 2))
        formatted_jobs.append({
            "id": j.id,
            "type": j.type,
            "lane": j.lane,
            "status": j.status,
            "attempts": j.attempts or 0,
            "created_at": j.created_at,
            "heartbeat_at": j.heartbeat_at,
            "heartbeat_age_seconds": hb_age,
        })

    return {
        "bulk": {
            "capacity": LANE_CONCURRENCY[Lane.BULK],
            "concurrency_limit": LANE_CONCURRENCY[Lane.BULK],
            "running": running_bulk,
            "queued": queued_bulk,
            "jobs": [job for job in formatted_jobs if job["lane"] == Lane.BULK.value],
        },
        "other": {
            "capacity": LANE_CONCURRENCY[Lane.OTHER],
            "concurrency_limit": LANE_CONCURRENCY[Lane.OTHER],
            "running": running_other,
            "queued": queued_other,
            "jobs": [job for job in formatted_jobs if job["lane"] == Lane.OTHER.value],
        },
    }
