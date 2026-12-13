"""Comprehensive unit and failure test suite for Background Job System & Worker (M0.4).

Covers all 18 requirements:
1. Job types, lanes, and concurrency mappings (AC-9).
2. Status values: strictly 'done', never 'completed' (ck_jobs_status).
3. Concurrency constants (BULK=1, OTHER=2).
4. Atomic enqueue_job with payload and lane derivation.
5. InvalidJobTypeError on unknown job types.
6. Deduplication collision raising JobAlreadyActiveError (AC-11).
7. Exemption of import_file from unique active deduplication.
8. Claim next job: atomic status='running', attempts increment, fresh UUID lease_token.
9. Bulk lane concurrency limit ceiling (1).
10. Other lane concurrency limit ceiling (2).
11. Claim respects run_after timestamp.
12. Empty queue returns None.
13. update_heartbeat updates timestamp with valid lease.
14. update_heartbeat raises LeaseLostError on stale/reassigned lease (FT-2).
15. finish_job marks status='done' with valid lease.
16. finish_job raises LeaseLostError on stale/reassigned lease (FT-2).
17. reap_stale_jobs retry progression up to 3 attempts, failing at 3 (FT-4, B-5).
18. APScheduler enqueue-only integration in Europe/Zurich timezone (AC-10).
19. Worker startup revision assertion aborting unmigrated DB (FT-7, AC-2).
20. Heartbeat continues during CPU-bound tasks via asyncio.to_thread (FT-3).
"""

from __future__ import annotations

import asyncio
import random
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from apscheduler.triggers.cron import CronTrigger

from app.core.jobs import (
    BULK_LANE_CONCURRENCY,
    JOB_TYPE_TO_LANE,
    LANE_CONCURRENCY,
    OTHER_LANE_CONCURRENCY,
    InvalidJobTypeError,
    Job,
    JobAlreadyActiveError,
    JobStatus,
    JobType,
    Lane,
    LeaseLostError,
    claim_next_job,
    enqueue_job,
    finish_job,
    get_lane_status,
    reap_stale_jobs,
    update_heartbeat,
)
from app.core.jobs.service import LANE_ADVISORY_LOCK_KEYS
from app.worker import (
    execute_job,
    register_handler,
    run_heartbeat_loop,
    run_job_lifecycle,
    run_lane_worker,
    setup_scheduler,
    startup_check,
)

# ===========================================================================
# In-Memory Test Double Session for Unit Testing
# ===========================================================================


class InMemoryResult:
    """Synchronous result double returned by InMemoryJobSession.execute."""

    def __init__(self, value: Any = None, rowcount: int = 1) -> None:
        self._value = value
        self.rowcount = rowcount

    def scalar_one_or_none(self) -> Any:
        return self._value

    def scalar_one(self) -> Any:
        if self._value is None:
            raise ValueError("No rows found")
        return self._value

    def scalars(self) -> InMemoryResult:
        return self

    def all(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []


class InMemoryJobSession:
    """AsyncSession double providing isolated job repository mechanics."""

    def __init__(self) -> None:
        self.jobs: dict[uuid.UUID, Job] = {}
        self._pending_add: list[Job] = []
        self.bind: Any = None

    async def __aenter__(self) -> InMemoryJobSession:
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass

    def add(self, obj: Job) -> None:
        self._pending_add.append(obj)

    async def flush(self) -> None:
        for job in self._pending_add:
            if getattr(job, "id", None) is None:
                job.id = uuid.uuid4()
            self.jobs[job.id] = job
        self._pending_add.clear()

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending_add.clear()

    async def execute(self, stmt: Any) -> InMemoryResult:
        compiled = stmt.compile()
        params = compiled.params
        stmt_str = str(stmt).lower()

        if "insert into jobs" in stmt_str:
            job_type = params.get("type") or params.get("type_1")
            if job_type != JobType.IMPORT_FILE.value:
                has_active = any(
                    j.type == job_type
                    and j.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value)
                    for j in self.jobs.values()
                )
                if has_active:
                    return InMemoryResult(None, rowcount=0)

            new_id = uuid.uuid4()
            new_job = Job(
                id=new_id,
                type=str(job_type),
                lane=params.get("lane") or params.get("lane_1"),
                payload=params.get("payload") or params.get("payload_1") or {},
                status=params.get("status") or params.get("status_1") or JobStatus.QUEUED.value,
                attempts=params.get("attempts") or params.get("attempts_1") or 0,
                run_after=params.get("run_after") or params.get("run_after_1") or datetime.now(UTC),
                created_by=params.get("created_by") or params.get("created_by_1"),
                created_at=datetime.now(UTC),
            )
            self.jobs[new_id] = new_job
            return InMemoryResult(new_job, rowcount=1)

        if "update jobs" in stmt_str:
            target_id = params.get("id_1") or params.get("id")
            target_lease = params.get("lease_token_1") or params.get("lease_token")

            for j in self.jobs.values():
                if (target_id is None or j.id == target_id) and (
                    target_lease is None or str(j.lease_token) == str(target_lease)
                ):
                    if "heartbeat_at" in params or "heartbeat_at_1" in params:
                        j.heartbeat_at = params.get("heartbeat_at") or params.get("heartbeat_at_1")
                    if "status" in params or "status_1" in params:
                        j.status = params.get("status") or params.get("status_1")
                    if "finished_at" in params or "finished_at_1" in params:
                        j.finished_at = params.get("finished_at") or params.get("finished_at_1")
                    if "error" in params or "error_1" in params:
                        j.error = params.get("error") or params.get("error_1")
                    if "attempts" in params or "attempts_1" in params:
                        j.attempts = params.get("attempts") or params.get("attempts_1")
                    return InMemoryResult(1, rowcount=1)
            return InMemoryResult(0, rowcount=0)

        if "count" in stmt_str:
            lane_key = next((k for k in params if "lane" in k), None)
            status_key = next((k for k in params if "status" in k), None)
            target_lane = params.get(lane_key) if lane_key else None
            target_status = params.get(status_key) if status_key else None

            cnt = sum(
                1
                for j in self.jobs.values()
                if (target_lane is None or j.lane == target_lane)
                and (target_status is None or j.status == target_status)
            )
            return InMemoryResult(cnt)

        if "coalesce" in stmt_str:
            # Stale jobs query for reaper
            stale_jobs = [j for j in self.jobs.values() if j.status == JobStatus.RUNNING.value]
            return InMemoryResult(stale_jobs)

        type_key = next((k for k in params if "type" in k), None)
        if type_key:
            val = params[type_key]
            for j in sorted(
                self.jobs.values(),
                key=lambda x: getattr(x, "created_at", datetime.min),
                reverse=True,
            ):
                if j.type == val and j.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value):
                    return InMemoryResult(j)
            return InMemoryResult(None)

        lane_key = next((k for k in params if "lane" in k), None)
        if lane_key:
            val = params[lane_key]
            current_time = datetime.now(UTC)
            candidates = [
                j
                for j in sorted(self.jobs.values(), key=lambda x: (x.run_after, x.id))
                if j.lane == val
                and j.status == JobStatus.QUEUED.value
                and j.run_after <= current_time
            ]
            if candidates:
                return InMemoryResult(candidates[0])
            return InMemoryResult(None)

        return InMemoryResult(list(self.jobs.values()))


# ===========================================================================
# 1. Job Types, Status, and Lane Concurrency Specifications
# ===========================================================================


def test_job_types_and_lane_mapping() -> None:
    """Verify all 5 job types are mapped to appropriate execution lanes (ARCHITECTURE §5)."""
    assert JobType.ANILIST_INGEST == "anilist_ingest"
    assert JobType.MAL_SYNC == "mal_sync"
    assert JobType.IMDB_REFRESH == "imdb_refresh"
    assert JobType.ANIBRIDGE_SYNC == "anibridge_sync"
    assert JobType.TMDB_REFRESH_LIBRARY == "tmdb_refresh_library"
    assert JobType.IMPORT_FILE == "import_file"

    assert JOB_TYPE_TO_LANE[JobType.ANILIST_INGEST] == Lane.BULK
    assert JOB_TYPE_TO_LANE[JobType.MAL_SYNC] == Lane.BULK
    assert JOB_TYPE_TO_LANE[JobType.IMDB_REFRESH] == Lane.BULK
    assert JOB_TYPE_TO_LANE[JobType.ANIBRIDGE_SYNC] == Lane.BULK
    assert JOB_TYPE_TO_LANE[JobType.TMDB_REFRESH_LIBRARY] == Lane.OTHER
    assert JOB_TYPE_TO_LANE[JobType.IMPORT_FILE] == Lane.OTHER


def test_job_status_strictly_done_not_completed() -> None:
    """Verify terminal success is strictly 'done', never 'completed' (ck_jobs_status)."""
    assert JobStatus.QUEUED == "queued"
    assert JobStatus.RUNNING == "running"
    assert JobStatus.DONE == "done"
    assert JobStatus.FAILED == "failed"

    status_values = {s.value for s in JobStatus}
    assert "completed" not in status_values
    assert status_values == {"queued", "running", "done", "failed"}


def test_lane_concurrency_constants() -> None:
    """Verify concurrency ceiling constants per lane (bulk=1, other=2)."""
    assert BULK_LANE_CONCURRENCY == 1
    assert OTHER_LANE_CONCURRENCY == 2
    assert LANE_CONCURRENCY[Lane.BULK] == 1
    assert LANE_CONCURRENCY[Lane.OTHER] == 2


# ===========================================================================
# 2. Enqueue Operations & Deduplication
# ===========================================================================


@pytest.mark.asyncio
async def test_enqueue_job_success() -> None:
    """Verify enqueuing a new job sets status='queued' and determines lane."""
    session = InMemoryJobSession()
    payload = {"source": "admin_ui", "full_refresh": True}

    job = await enqueue_job(
        session,
        JobType.ANILIST_INGEST,
        payload=payload,
    )

    assert job.id is not None
    assert job.type == JobType.ANILIST_INGEST.value
    assert job.lane == Lane.BULK.value
    assert job.status == JobStatus.QUEUED.value
    assert job.attempts == 0
    assert job.payload == payload


@pytest.mark.asyncio
async def test_enqueue_job_invalid_type_raises() -> None:
    """Verify enqueuing an invalid or unknown job type raises InvalidJobTypeError."""
    session = InMemoryJobSession()
    with pytest.raises(InvalidJobTypeError) as exc_info:
        await enqueue_job(session, "unsupported_job_type")
    assert "unsupported_job_type" in str(exc_info.value)


@pytest.mark.asyncio
async def test_enqueue_job_deduplication_raises_already_active() -> None:
    """Verify enqueuing active job type raises JobAlreadyActiveError with active job ID."""
    session = InMemoryJobSession()

    job1 = await enqueue_job(session, JobType.MAL_SYNC)
    assert job1.status == JobStatus.QUEUED.value

    with pytest.raises(JobAlreadyActiveError) as exc_info:
        await enqueue_job(session, JobType.MAL_SYNC)

    exc = exc_info.value
    assert exc.job_type == JobType.MAL_SYNC.value
    assert exc.active_job_id == job1.id
    assert exc.status in ("queued", "running")


@pytest.mark.asyncio
async def test_enqueue_job_import_file_not_deduplicated() -> None:
    """Verify import_file jobs are exempt from deduplication (multiple imports can queue)."""
    session = InMemoryJobSession()

    job1 = await enqueue_job(session, JobType.IMPORT_FILE, payload={"user_id": str(uuid.uuid4())})
    job2 = await enqueue_job(session, JobType.IMPORT_FILE, payload={"user_id": str(uuid.uuid4())})

    assert job1.id != job2.id
    assert job1.status == JobStatus.QUEUED.value
    assert job2.status == JobStatus.QUEUED.value


# ===========================================================================
# 3. Claiming & Lease Tokens
# ===========================================================================


@pytest.mark.asyncio
async def test_claim_next_job_assigns_uuid_lease_and_updates_status() -> None:
    """Verify claiming sets status='running', increments attempts, and assigns fresh UUID lease."""
    session = InMemoryJobSession()
    enqueued = await enqueue_job(session, JobType.TMDB_REFRESH_LIBRARY)

    claimed = await claim_next_job(session, Lane.OTHER)
    assert claimed is not None
    assert claimed.id == enqueued.id
    assert claimed.status == JobStatus.RUNNING.value
    assert claimed.attempts == 1
    assert claimed.lease_token is not None
    assert isinstance(claimed.lease_token, uuid.UUID)
    assert claimed.started_at is not None
    assert claimed.heartbeat_at is not None


@pytest.mark.asyncio
async def test_claim_next_job_lane_ceiling_bulk() -> None:
    """Verify bulk lane enforces concurrency limit of 1 (BULK_LANE_CONCURRENCY)."""
    session = InMemoryJobSession()
    # 2 bulk jobs in queue
    await enqueue_job(session, JobType.ANILIST_INGEST)

    # Claim first job
    job1 = await claim_next_job(session, Lane.BULK)
    assert job1 is not None

    # Enqueue second job after first is running
    # Note: different type to avoid deduplication
    await enqueue_job(session, JobType.IMDB_REFRESH)

    # Second claim attempt must return None because running count == 1
    job2 = await claim_next_job(session, Lane.BULK)
    assert job2 is None


@pytest.mark.asyncio
async def test_claim_next_job_lane_ceiling_other() -> None:
    """Verify other lane enforces concurrency limit of 2 (OTHER_LANE_CONCURRENCY)."""
    session = InMemoryJobSession()

    # Enqueue 3 import_file jobs (exempt from deduplication)
    await enqueue_job(session, JobType.IMPORT_FILE)
    await enqueue_job(session, JobType.IMPORT_FILE)
    await enqueue_job(session, JobType.IMPORT_FILE)

    # Claim 1st and 2nd
    c1 = await claim_next_job(session, Lane.OTHER)
    c2 = await claim_next_job(session, Lane.OTHER)
    assert c1 is not None
    assert c2 is not None

    # 3rd claim must return None (ceiling = 2)
    c3 = await claim_next_job(session, Lane.OTHER)
    assert c3 is None


@pytest.mark.asyncio
async def test_claim_next_job_respects_run_after() -> None:
    """Verify jobs scheduled in the future (run_after > now) are not claimed."""
    session = InMemoryJobSession()
    future_time = datetime.now(UTC) + timedelta(hours=2)

    await enqueue_job(
        session,
        JobType.TMDB_REFRESH_LIBRARY,
        run_after=future_time,
    )

    claimed = await claim_next_job(session, Lane.OTHER)
    assert claimed is None


@pytest.mark.asyncio
async def test_claim_next_job_empty_queue_returns_none() -> None:
    """Verify claim returns None when queue has no jobs."""
    session = InMemoryJobSession()
    claimed = await claim_next_job(session, Lane.BULK)
    assert claimed is None


# ===========================================================================
# 4. Heartbeat & Finish Guards (FT-2)
# ===========================================================================


@pytest.mark.asyncio
async def test_update_heartbeat_success() -> None:
    """Verify heartbeat update succeeds with active lease token."""
    session = InMemoryJobSession()
    await enqueue_job(session, JobType.ANILIST_INGEST)
    job = await claim_next_job(session, Lane.BULK)
    assert job is not None
    assert job.lease_token is not None

    success = await update_heartbeat(session, job.id, job.lease_token)
    assert success is True


@pytest.mark.asyncio
async def test_update_heartbeat_lease_lost_raises() -> None:
    """Verify update_heartbeat raises LeaseLostError if lease was reassigned (FT-2)."""
    session = InMemoryJobSession()
    await enqueue_job(session, JobType.ANILIST_INGEST)
    job = await claim_next_job(session, Lane.BULK)
    assert job is not None

    stale_token = uuid.uuid4()
    with pytest.raises(LeaseLostError):
        await update_heartbeat(session, job.id, stale_token)


@pytest.mark.asyncio
async def test_finish_job_success() -> None:
    """Verify finish_job marks status='done' with valid lease token."""
    session = InMemoryJobSession()
    await enqueue_job(session, JobType.ANILIST_INGEST)
    job = await claim_next_job(session, Lane.BULK)
    assert job is not None
    assert job.lease_token is not None

    success = await finish_job(session, job.id, job.lease_token, status=JobStatus.DONE)
    assert success is True
    assert job.status == JobStatus.DONE.value
    assert job.finished_at is not None


@pytest.mark.asyncio
async def test_finish_job_invalid_status_raises() -> None:
    """Verify finish_job raises ValueError if invalid terminal status is passed."""
    session = InMemoryJobSession()
    await enqueue_job(session, JobType.ANILIST_INGEST)
    job = await claim_next_job(session, Lane.BULK)
    assert job is not None
    assert job.lease_token is not None

    with pytest.raises(ValueError):
        await finish_job(session, job.id, job.lease_token, status="completed")


@pytest.mark.asyncio
async def test_finish_job_lease_lost_raises() -> None:
    """Verify finish_job raises LeaseLostError if lease was reassigned or expired (FT-2)."""
    session = InMemoryJobSession()
    await enqueue_job(session, JobType.ANILIST_INGEST)
    job = await claim_next_job(session, Lane.BULK)
    assert job is not None

    stale_token = uuid.uuid4()
    with pytest.raises(LeaseLostError):
        await finish_job(session, job.id, stale_token, status=JobStatus.DONE)


# ===========================================================================
# 5. Background Reaper & Retry Progression (FT-4, B-5)
# ===========================================================================


@pytest.mark.asyncio
async def test_reap_stale_jobs_retry_and_failure_thresholds() -> None:
    """Verify reaper requeues stale jobs (attempts < 3) and fails at attempts >= 3 (FT-4, B-5)."""
    session = InMemoryJobSession()
    now = datetime.now(UTC)
    stale_time = now - timedelta(seconds=700)

    # Job 1: attempts=1, stale -> requeued
    j1 = Job(
        id=uuid.uuid4(),
        type=JobType.ANILIST_INGEST.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=stale_time,
        lease_token=uuid.uuid4(),
    )
    # Job 2: attempts=2, stale -> requeued
    j2 = Job(
        id=uuid.uuid4(),
        type=JobType.MAL_SYNC.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=2,
        heartbeat_at=stale_time,
        lease_token=uuid.uuid4(),
    )
    # Job 3: attempts=3, stale -> failed
    j3 = Job(
        id=uuid.uuid4(),
        type=JobType.IMDB_REFRESH.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=3,
        heartbeat_at=stale_time,
        lease_token=uuid.uuid4(),
    )
    session.jobs[j1.id] = j1
    session.jobs[j2.id] = j2
    session.jobs[j3.id] = j3

    requeued, failed = await reap_stale_jobs(session, stale_threshold_seconds=600, now=now)

    assert requeued == 2
    assert failed == 1

    assert j1.status == JobStatus.QUEUED.value
    assert j1.lease_token is None
    assert j1.heartbeat_at is None

    assert j2.status == JobStatus.QUEUED.value
    assert j2.lease_token is None
    assert j2.heartbeat_at is None

    assert j3.status == JobStatus.FAILED.value
    assert j3.lease_token is None
    assert "3 failed attempts" in str(j3.error)


@pytest.mark.asyncio
async def test_reap_stale_jobs_none_attempts_defensively_handled() -> None:
    """Verify reaper treats attempts=None as 0 attempts and safely requeues."""
    session = InMemoryJobSession()
    now = datetime.now(UTC)
    stale_time = now - timedelta(seconds=700)

    job = Job(
        id=uuid.uuid4(),
        type=JobType.ANILIST_INGEST.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=None,
        heartbeat_at=stale_time,
        lease_token=uuid.uuid4(),
    )
    session.jobs[job.id] = job

    requeued, failed = await reap_stale_jobs(session, stale_threshold_seconds=600, now=now)

    assert requeued == 1
    assert failed == 0
    assert job.status == JobStatus.QUEUED.value
    assert job.lease_token is None
    assert job.heartbeat_at is None


# ===========================================================================
# 6. Operational Status Queries
# ===========================================================================


@pytest.mark.asyncio
async def test_get_lane_status() -> None:
    """Verify get_lane_status returns correct running and queued counts."""
    session = InMemoryJobSession()
    await enqueue_job(session, JobType.ANILIST_INGEST)
    await enqueue_job(session, JobType.TMDB_REFRESH_LIBRARY)

    status = await get_lane_status(session)
    assert "bulk" in status
    assert "other" in status

    assert status["bulk"]["concurrency_limit"] == 1
    assert status["bulk"]["queued"] == 1
    assert status["bulk"]["running"] == 0

    assert status["other"]["concurrency_limit"] == 2
    assert status["other"]["queued"] == 1
    assert status["other"]["running"] == 0


# ===========================================================================
# 7. APScheduler Integration (AC-10)
# ===========================================================================


def test_apscheduler_enqueue_only_registration_and_callback() -> None:
    """Verify APScheduler triggers registered with Europe/Zurich timezone (AC-10)."""
    sched = setup_scheduler()

    jobs = sched.get_jobs()
    job_ids = {j.id for j in jobs}

    assert "job_tmdb_refresh_library" in job_ids
    assert "job_anilist_ingest" in job_ids

    tmdb_job = sched.get_job("job_tmdb_refresh_library")
    assert tmdb_job is not None
    assert isinstance(tmdb_job.trigger, CronTrigger)
    assert str(tmdb_job.trigger.timezone) == "Europe/Zurich"

    ingest_job = sched.get_job("job_anilist_ingest")
    assert ingest_job is not None
    assert isinstance(ingest_job.trigger, CronTrigger)
    assert str(ingest_job.trigger.timezone) == "Europe/Zurich"


# ===========================================================================
# 8. Worker Startup Revision Verification (FT-7, AC-2)
# ===========================================================================


@pytest.mark.asyncio
async def test_worker_startup_asserts_db_at_head() -> None:
    """Verify worker startup check aborts and exits non-zero if migrations not at head (FT-7)."""
    mock_engine = AsyncMock()

    with patch("app.worker.assert_db_at_head", side_effect=SystemExit(1)):
        with pytest.raises(SystemExit) as exc_info:
            await startup_check(mock_engine)
        assert exc_info.value.code != 0


# ===========================================================================
# 9. Worker Heartbeat During CPU-Bound Tasks (FT-3)
# ===========================================================================


@pytest.mark.asyncio
async def test_worker_heartbeat_during_cpu_thread() -> None:
    """Verify heartbeat loop continues ticking during CPU-bound tasks (FT-3)."""
    session_double = InMemoryJobSession()

    def session_factory() -> InMemoryJobSession:
        return session_double

    # Create dummy job in session
    test_id = uuid.uuid4()
    test_lease = uuid.uuid4()
    job = Job(
        id=test_id,
        type="test_cpu_job",
        lane="bulk",
        status="running",
        lease_token=test_lease,
        heartbeat_at=datetime.now(UTC),
    )
    session_double.jobs[test_id] = job

    # Function simulating CPU-bound work
    def cpu_bound_workload() -> int:
        acc = 0
        for i in range(2_000_000):
            acc += (i % 5)
        return acc

    stop_heartbeat = asyncio.Event()
    abort_event = asyncio.Event()

    # Launch heartbeat task with 0.05s interval
    hb_task = asyncio.create_task(
        run_heartbeat_loop(
            job_id=test_id,
            lease_token=test_lease,
            stop_event=stop_heartbeat,
            abort_event=abort_event,
            session_factory=session_factory,
            interval=0.05,
        )
    )

    # Execute CPU task offloaded to worker thread
    result = await asyncio.to_thread(cpu_bound_workload)
    assert result > 0

    stop_heartbeat.set()
    await hb_task

    assert abort_event.is_set() is False


# ===========================================================================
# 10. Worker In-Flight Cancellation on Lost Lease (R4, FT-2)
# ===========================================================================


@pytest.mark.asyncio
async def test_job_lifecycle_cancels_inflight_execution_on_lost_lease() -> None:
    """Verify lost lease during heartbeat cancels in-flight execution immediately."""
    session_double = InMemoryJobSession()

    def session_factory() -> InMemoryJobSession:
        return session_double

    test_id = uuid.uuid4()
    test_lease = uuid.uuid4()
    job = Job(
        id=test_id,
        type="test_cancellable_job",
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        lease_token=test_lease,
        heartbeat_at=datetime.now(UTC),
    )
    session_double.jobs[test_id] = job

    cancelled_event = asyncio.Event()

    async def slow_handler(j_id: uuid.UUID, payload: dict[str, Any]) -> None:
        try:
            await asyncio.sleep(5.0)
        except asyncio.CancelledError:
            cancelled_event.set()
            raise

    from app.worker import register_handler, run_job_lifecycle

    register_handler("test_cancellable_job", slow_handler)

    # Invalidate the lease in database to simulate lease theft/expiry
    job.lease_token = uuid.uuid4()

    start_time = asyncio.get_running_loop().time()
    await run_job_lifecycle(
        job_id=test_id,
        job_type="test_cancellable_job",
        payload={},
        lease_token=test_lease,
        session_factory=session_factory,
        heartbeat_interval=0.02,  # 20ms heartbeat interval
    )
    elapsed = asyncio.get_running_loop().time() - start_time

    # Verification assertions:
    # 1. Execution must abort quickly (< 1.0s) rather than awaiting the 5.0s sleep
    assert elapsed < 1.0, f"Job execution did not abort immediately: took {elapsed:.2f}s"
    # 2. In-flight task was cancelled
    assert cancelled_event.is_set(), "In-flight task did not receive CancelledError"
    # 3. Status must not be marked 'done'
    assert job.status != JobStatus.DONE.value


# ===========================================================================
# Unregistered Job Safety Tests (from M0 fixes)
# ===========================================================================


@pytest.mark.asyncio
async def test_unregistered_job_type_raises_runtime_error() -> None:
    """Unregistered job types must raise RuntimeError and fail rather than being marked done."""
    abort_event = asyncio.Event()
    expected_msg = "No handler registered for job type 'unregistered_dummy_type'"
    with pytest.raises(RuntimeError, match=expected_msg):
        await execute_job(
            uuid.uuid4(),
            "unregistered_dummy_type",
            {},
            abort_event,
        )


@pytest.mark.asyncio
async def test_unregistered_job_lifecycle_marks_failed() -> None:
    """Worker run_job_lifecycle marks unregistered job as failed in the database."""
    session = InMemoryJobSession()

    def session_factory() -> InMemoryJobSession:
        return session

    test_id = uuid.uuid4()
    test_lease = uuid.uuid4()
    session.jobs[test_id] = Job(
        id=test_id,
        type="unregistered_test_job_type",
        lane=Lane.OTHER.value,
        status=JobStatus.RUNNING.value,
        lease_token=test_lease,
        heartbeat_at=datetime.now(UTC),
        payload={},
        attempts=1,
    )

    await run_job_lifecycle(
        job_id=test_id,
        job_type="unregistered_test_job_type",
        payload={},
        lease_token=test_lease,
        session_factory=session_factory,
        heartbeat_interval=1.0,
    )

    assert session.jobs[test_id].status == JobStatus.FAILED.value
    assert "No handler registered" in str(session.jobs[test_id].error)


# ===========================================================================
# Adversarial Stress and Invariance Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_run_lane_worker_zero_busy_polling_when_saturated() -> None:
    """Verify run_lane_worker does NOT spin in a busy-poll loop while saturated."""
    session_double = InMemoryJobSession()

    def session_factory() -> InMemoryJobSession:
        return session_double

    job_id = uuid.uuid4()
    job = Job(
        id=job_id,
        type="test_busy_poll_job",
        lane=Lane.BULK.value,
        status=JobStatus.QUEUED.value,
        attempts=0,
        run_after=datetime.now(UTC) - timedelta(seconds=1),
    )
    session_double.jobs[job_id] = job

    job_started = asyncio.Event()
    job_can_finish = asyncio.Event()

    async def slow_handler(j_id: uuid.UUID, payload: dict[str, Any]) -> None:
        job_started.set()
        await job_can_finish.wait()

    register_handler("test_busy_poll_job", slow_handler)

    stop_event = asyncio.Event()

    claim_count = 0
    original_claim = claim_next_job

    async def monitored_claim(session: Any, lane: Any) -> Job | None:
        nonlocal claim_count
        claim_count += 1
        return await original_claim(session, lane)

    with patch("app.worker.claim_next_job", side_effect=monitored_claim):
        worker_task = asyncio.create_task(
            run_lane_worker(
                lane=Lane.BULK,
                concurrency_limit=1,
                stop_event=stop_event,
                session_factory=session_factory,
                poll_idle_seconds=0.05,
            )
        )

        await asyncio.wait_for(job_started.wait(), timeout=2.0)
        assert job.status == JobStatus.RUNNING.value
        assert claim_count == 1

        # Sleep while saturated. Because semaphore is locked, claim_next_job must not be called.
        initial_claims = claim_count
        await asyncio.sleep(0.3)

        assert claim_count == initial_claims, (
            f"Worker busy-polled! Claims increased from {initial_claims} to {claim_count}"
        )

        job_can_finish.set()
        await asyncio.sleep(0.05)

        stop_event.set()
        await asyncio.wait_for(worker_task, timeout=2.0)

    assert job.status == JobStatus.DONE.value


@pytest.mark.asyncio
async def test_run_lane_worker_strictly_enforces_concurrency_ceiling() -> None:
    """Verify run_lane_worker never exceeds concurrency limits under concurrent load."""
    session_double = InMemoryJobSession()

    def session_factory() -> InMemoryJobSession:
        return session_double

    job_ids = [uuid.uuid4() for _ in range(10)]
    for jid in job_ids:
        job = Job(
            id=jid,
            type="test_ceiling_job",
            lane=Lane.OTHER.value,
            status=JobStatus.QUEUED.value,
            attempts=0,
            run_after=datetime.now(UTC) - timedelta(seconds=1),
        )
        session_double.jobs[jid] = job

    active_count = 0
    max_active_observed = 0
    lock = asyncio.Lock()

    async def concurrent_handler(j_id: uuid.UUID, payload: dict[str, Any]) -> None:
        nonlocal active_count, max_active_observed
        async with lock:
            active_count += 1
            if active_count > max_active_observed:
                max_active_observed = active_count
        try:
            await asyncio.sleep(0.02)
        finally:
            async with lock:
                active_count -= 1

    register_handler("test_ceiling_job", concurrent_handler)

    stop_event = asyncio.Event()
    worker_task = asyncio.create_task(
        run_lane_worker(
            lane=Lane.OTHER,
            concurrency_limit=2,
            stop_event=stop_event,
            session_factory=session_factory,
            poll_idle_seconds=0.01,
        )
    )

    start_wait = asyncio.get_running_loop().time()
    while True:
        done_count = sum(
            1 for j in session_double.jobs.values()
            if j.status == JobStatus.DONE.value
        )
        if done_count == 10:
            break
        if asyncio.get_running_loop().time() - start_wait > 5.0:
            pytest.fail(f"Timed out waiting for 10 jobs: {done_count} done")
        await asyncio.sleep(0.02)

    stop_event.set()
    await asyncio.wait_for(worker_task, timeout=2.0)

    assert max_active_observed == 2
    assert all(j.status == JobStatus.DONE.value for j in session_double.jobs.values())


@pytest.mark.asyncio
async def test_run_lane_worker_clean_permit_release_on_unhandled_exception() -> None:
    """Verify permit is released when job raises unhandled exception and next job runs."""
    session_double = InMemoryJobSession()

    def session_factory() -> InMemoryJobSession:
        return session_double

    j1_id = uuid.uuid4()
    j2_id = uuid.uuid4()

    j1 = Job(
        id=j1_id,
        type="test_failing_job",
        lane=Lane.BULK.value,
        status=JobStatus.QUEUED.value,
        attempts=0,
        run_after=datetime.now(UTC) - timedelta(seconds=1),
    )
    j2 = Job(
        id=j2_id,
        type="test_succeeding_job",
        lane=Lane.BULK.value,
        status=JobStatus.QUEUED.value,
        attempts=0,
        run_after=datetime.now(UTC) - timedelta(seconds=1),
    )
    session_double.jobs[j1_id] = j1
    session_double.jobs[j2_id] = j2

    async def fail_handler(j_id: uuid.UUID, payload: dict[str, Any]) -> None:
        raise RuntimeError("Adversarial catastrophic handler crash")

    async def ok_handler(j_id: uuid.UUID, payload: dict[str, Any]) -> None:
        await asyncio.sleep(0.01)

    register_handler("test_failing_job", fail_handler)
    register_handler("test_succeeding_job", ok_handler)

    stop_event = asyncio.Event()
    worker_task = asyncio.create_task(
        run_lane_worker(
            lane=Lane.BULK,
            concurrency_limit=1,
            stop_event=stop_event,
            session_factory=session_factory,
            poll_idle_seconds=0.01,
        )
    )

    start_wait = asyncio.get_running_loop().time()
    while True:
        j1_terminal = j1.status in (JobStatus.FAILED.value, JobStatus.DONE.value)
        if j1_terminal and j2.status == JobStatus.DONE.value:
            break
        if asyncio.get_running_loop().time() - start_wait > 4.0:
            pytest.fail(f"Worker did not recover: j1={j1.status}, j2={j2.status}")
        await asyncio.sleep(0.02)

    stop_event.set()
    await asyncio.wait_for(worker_task, timeout=2.0)

    assert j1.status == JobStatus.FAILED.value
    assert "Adversarial catastrophic handler crash" in str(j1.error)
    assert j2.status == JobStatus.DONE.value


@pytest.mark.asyncio
async def test_run_lane_worker_shutdown_while_semaphore_locked() -> None:
    """Verify clean shutdown without deadlock when stop_event is set while locked."""
    session_double = InMemoryJobSession()

    def session_factory() -> InMemoryJobSession:
        return session_double

    j_id = uuid.uuid4()
    job = Job(
        id=j_id,
        type="test_long_running_shutdown_job",
        lane=Lane.BULK.value,
        status=JobStatus.QUEUED.value,
        attempts=0,
        run_after=datetime.now(UTC) - timedelta(seconds=1),
    )
    session_double.jobs[j_id] = job

    job_running = asyncio.Event()

    async def long_handler(jid: uuid.UUID, payload: dict[str, Any]) -> None:
        job_running.set()
        await asyncio.sleep(0.2)

    register_handler("test_long_running_shutdown_job", long_handler)

    stop_event = asyncio.Event()
    worker_task = asyncio.create_task(
        run_lane_worker(
            lane=Lane.BULK,
            concurrency_limit=1,
            stop_event=stop_event,
            session_factory=session_factory,
            poll_idle_seconds=0.01,
        )
    )

    await asyncio.wait_for(job_running.wait(), timeout=2.0)
    stop_event.set()

    await asyncio.wait_for(worker_task, timeout=3.0)
    assert job.status == JobStatus.DONE.value


@pytest.mark.asyncio
async def test_reap_stale_jobs_clears_heartbeat_at_on_all_requeued_jobs() -> None:
    """Verify that every requeued job strictly has heartbeat_at = None (invariant)."""
    session = InMemoryJobSession()
    now = datetime.now(UTC)
    stale_time = now - timedelta(seconds=650)

    jobs = [
        Job(
            id=uuid.uuid4(),
            type=JobType.ANILIST_INGEST.value,
            lane=Lane.BULK.value,
            status=JobStatus.RUNNING.value,
            attempts=att,
            heartbeat_at=stale_time,
            lease_token=uuid.uuid4(),
        )
        for att in [0, 1, 2]
    ]
    for j in jobs:
        session.jobs[j.id] = j

    requeued, failed = await reap_stale_jobs(session, stale_threshold_seconds=600, now=now)

    assert requeued == 3
    assert failed == 0

    for j in jobs:
        assert j.status == JobStatus.QUEUED.value
        assert j.lease_token is None
        assert j.heartbeat_at is None


@pytest.mark.asyncio
async def test_reap_stale_jobs_handles_none_attempts_defensively() -> None:
    """Verify attempts=None does not trigger TypeError and is treated as attempts=0."""
    session = InMemoryJobSession()
    now = datetime.now(UTC)
    stale_time = now - timedelta(seconds=700)

    job = Job(
        id=uuid.uuid4(),
        type=JobType.IMDB_REFRESH.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=None,
        heartbeat_at=stale_time,
        lease_token=uuid.uuid4(),
    )
    session.jobs[job.id] = job

    requeued, failed = await reap_stale_jobs(session, stale_threshold_seconds=600, now=now)

    assert requeued == 1
    assert failed == 0
    assert job.status == JobStatus.QUEUED.value
    assert job.lease_token is None
    assert job.heartbeat_at is None


@pytest.mark.asyncio
async def test_reap_stale_jobs_threshold_marks_failed_at_three_attempts() -> None:
    """Verify that attempts >= 3 are marked failed with terminal status and error."""
    session = InMemoryJobSession()
    now = datetime.now(UTC)
    stale_time = now - timedelta(seconds=601)

    jobs = [
        Job(
            id=uuid.uuid4(),
            type=JobType.TMDB_REFRESH_LIBRARY.value,
            lane=Lane.OTHER.value,
            status=JobStatus.RUNNING.value,
            attempts=att,
            heartbeat_at=stale_time,
            lease_token=uuid.uuid4(),
        )
        for att in [3, 4, 10]
    ]
    for j in jobs:
        session.jobs[j.id] = j

    requeued, failed = await reap_stale_jobs(session, stale_threshold_seconds=600, now=now)

    assert requeued == 0
    assert failed == 3

    for j in jobs:
        assert j.status == JobStatus.FAILED.value
        assert j.lease_token is None
        assert j.finished_at == now
        assert "3 failed attempts" in str(j.error)


@pytest.mark.asyncio
async def test_claim_next_job_executes_pg_advisory_xact_lock_under_postgresql() -> None:
    """Verify claim_next_job executes SELECT pg_advisory_xact_lock(:lock_id) on PostgreSQL."""
    mock_session = AsyncMock()
    mock_dialect = MagicMock()
    mock_dialect.name = "postgresql"
    mock_session.bind.dialect = mock_dialect

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_result.scalar_one.return_value = 0
    mock_session.execute.return_value = mock_result

    # 1. Test Bulk Lane
    await claim_next_job(mock_session, Lane.BULK)
    executed_statements = [str(call.args[0]) for call in mock_session.execute.call_args_list]
    assert any("pg_advisory_xact_lock" in s for s in executed_statements)

    bulk_call = next(
        call
        for call in mock_session.execute.call_args_list
        if "pg_advisory_xact_lock" in str(call.args[0])
    )
    assert bulk_call.args[1] == {"lock_id": LANE_ADVISORY_LOCK_KEYS[Lane.BULK]}
    assert bulk_call.args[1]["lock_id"] == 80001

    mock_session.reset_mock()

    # 2. Test Other Lane
    mock_session.bind.dialect = mock_dialect
    mock_session.execute.return_value = mock_result
    await claim_next_job(mock_session, Lane.OTHER)
    other_call = next(
        call
        for call in mock_session.execute.call_args_list
        if "pg_advisory_xact_lock" in str(call.args[0])
    )
    assert other_call.args[1] == {"lock_id": LANE_ADVISORY_LOCK_KEYS[Lane.OTHER]}
    assert other_call.args[1]["lock_id"] == 80002


@pytest.mark.asyncio
async def test_claim_next_job_bypasses_advisory_lock_on_non_postgresql() -> None:
    """Verify claim_next_job does not attempt pg_advisory_xact_lock on non-Postgres engines."""
    mock_session = AsyncMock()
    mock_dialect = MagicMock()
    mock_dialect.name = "sqlite"
    mock_session.bind.dialect = mock_dialect

    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = None
    mock_result.scalar_one.return_value = 0
    mock_session.execute.return_value = mock_result

    await claim_next_job(mock_session, Lane.BULK)
    executed_statements = [str(call.args[0]) for call in mock_session.execute.call_args_list]
    assert not any("pg_advisory_xact_lock" in s for s in executed_statements)


@pytest.mark.asyncio
async def test_run_lane_worker_high_throughput_random_errors_stress() -> None:
    """Stress test run_lane_worker with 50 jobs with random errors and concurrency 2."""
    session_double = InMemoryJobSession()

    def session_factory() -> InMemoryJobSession:
        return session_double

    total_jobs = 50
    job_ids = [uuid.uuid4() for _ in range(total_jobs)]
    for i, jid in enumerate(job_ids):
        job = Job(
            id=jid,
            type="test_stress_random_job",
            lane=Lane.OTHER.value,
            payload={"index": i, "should_fail": (i % 3 == 0)},
            status=JobStatus.QUEUED.value,
            attempts=0,
            run_after=datetime.now(UTC) - timedelta(seconds=1),
        )
        session_double.jobs[jid] = job

    active_count = 0
    max_active_observed = 0
    lock = asyncio.Lock()

    async def stress_handler(jid: uuid.UUID, payload: dict[str, Any]) -> None:
        nonlocal active_count, max_active_observed
        async with lock:
            active_count += 1
            if active_count > max_active_observed:
                max_active_observed = active_count
        try:
            await asyncio.sleep(random.uniform(0.005, 0.02))
            if payload.get("should_fail"):
                raise RuntimeError(f"Random failure simulated for job {jid}")
        finally:
            async with lock:
                active_count -= 1

    register_handler("test_stress_random_job", stress_handler)

    stop_event = asyncio.Event()
    worker_task = asyncio.create_task(
        run_lane_worker(
            lane=Lane.OTHER,
            concurrency_limit=2,
            stop_event=stop_event,
            session_factory=session_factory,
            poll_idle_seconds=0.01,
        )
    )

    start_wait = asyncio.get_running_loop().time()
    while True:
        terminal_count = sum(
            1 for j in session_double.jobs.values()
            if j.status in (JobStatus.DONE.value, JobStatus.FAILED.value)
        )
        if terminal_count == total_jobs:
            break
        if asyncio.get_running_loop().time() - start_wait > 8.0:
            pytest.fail(f"Timed out waiting for {total_jobs} jobs; done: {terminal_count}")
        await asyncio.sleep(0.05)

    stop_event.set()
    await asyncio.wait_for(worker_task, timeout=2.0)

    assert max_active_observed <= 2, f"Peak concurrency exceeded: {max_active_observed}"
    done_count = sum(1 for j in session_double.jobs.values() if j.status == JobStatus.DONE.value)
    failed_count = sum(
        1 for j in session_double.jobs.values()
        if j.status == JobStatus.FAILED.value
    )
    assert done_count + failed_count == total_jobs
    assert failed_count > 0


@pytest.mark.asyncio
async def test_run_lane_worker_db_error_backoff_and_permit_release() -> None:
    """Verify that transient database errors do not leak permits or cause an infinite spin."""
    session_double = InMemoryJobSession()

    def session_factory() -> InMemoryJobSession:
        return session_double

    jid = uuid.uuid4()
    job = Job(
        id=jid,
        type="test_db_error_job",
        lane=Lane.BULK.value,
        status=JobStatus.QUEUED.value,
        attempts=0,
        run_after=datetime.now(UTC) - timedelta(seconds=1),
    )
    session_double.jobs[jid] = job

    async def ok_handler(j_id: uuid.UUID, payload: dict[str, Any]) -> None:
        await asyncio.sleep(0.01)

    register_handler("test_db_error_job", ok_handler)

    stop_event = asyncio.Event()

    call_count = 0
    original_claim = claim_next_job

    async def flaking_claim(session: Any, lane: Any) -> Job | None:
        nonlocal call_count
        call_count += 1
        if call_count <= 3:
            raise ConnectionError("Simulated transient PostgreSQL connection failure")
        return await original_claim(session, lane)

    with patch("app.worker.claim_next_job", side_effect=flaking_claim):
        worker_task = asyncio.create_task(
            run_lane_worker(
                lane=Lane.BULK,
                concurrency_limit=1,
                stop_event=stop_event,
                session_factory=session_factory,
                poll_idle_seconds=0.02,
            )
        )

        start_wait = asyncio.get_running_loop().time()
        while True:
            if job.status == JobStatus.DONE.value:
                break
            if asyncio.get_running_loop().time() - start_wait > 5.0:
                pytest.fail("Worker failed to recover from transient DB error")
            await asyncio.sleep(0.03)

        stop_event.set()
        await asyncio.wait_for(worker_task, timeout=2.0)

    assert call_count > 3
    assert job.status == JobStatus.DONE.value
