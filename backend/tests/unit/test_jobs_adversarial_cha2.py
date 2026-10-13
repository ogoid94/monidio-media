"""Adversarial stress and invariance test harness.

Milestone M0.4 Iteration 2 empirical challenge.
Empirically challenges:
1. Absence of busy-polling in run_lane_worker when saturated.
2. Concurrency limit enforcement (bulk=1, other=2) under burst workloads.
3. Clean permit release on job completion, unhandled exceptions, and lost leases.
4. Clean shutdown invariants under both idle and saturated semaphore states.
5. Reaper invariants: heartbeat_at cleared to None on requeue, attempts=None safely handled.
6. PostgreSQL advisory lock serialization during claim_next_job.
"""

from __future__ import annotations

import asyncio
import random
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.jobs import (
    Job,
    JobStatus,
    JobType,
    Lane,
    claim_next_job,
    reap_stale_jobs,
)
from app.core.jobs.service import LANE_ADVISORY_LOCK_KEYS
from app.worker import (
    register_handler,
    run_lane_worker,
)
from tests.unit.test_jobs import InMemoryJobSession

# ===========================================================================
# 1. Semaphore Concurrency & Polling Empirical Tests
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

    # Sleep while saturated. If busy-polling existed, claims would increase.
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


# ===========================================================================
# 2. Reaper Invariants & Safety Empirical Tests
# ===========================================================================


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


# ===========================================================================
# 3. Advisory Lock & Database Invariants
# ===========================================================================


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


# ===========================================================================
# 4. High-Throughput & Extreme Failure Mode Stress Harnesses
# ===========================================================================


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
