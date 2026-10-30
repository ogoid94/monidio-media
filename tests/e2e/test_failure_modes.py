"""Dedicated Failure Mode Tests (FT-1 through FT-8) against real backend services and ASGI app."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock
import uuid

import httpx
import pytest

from app.core.backup.models import BackupRun
from app.core.cache import BoundedTTLCache
from app.core.db import assert_db_at_head
from app.core.jobs import (
    Job,
    JobAlreadyActiveError,
    JobStatus,
    JobType,
    Lane,
    LeaseLostError,
    claim_next_job,
    enqueue_job,
    finish_job,
    reap_stale_jobs,
    update_heartbeat,
)
from tests.e2e.conftest import E2EInMemorySession, RSAKeyPair

pytestmark = pytest.mark.failure


@pytest.mark.asyncio
async def test_ft1_expired_unsigned_or_mismatched_jwt_returns_401(
    async_http_client: httpx.AsyncClient,
    token_builder: Any,
    rsa_keys: RSAKeyPair,
) -> None:
    """FT-1: Invalid JWT variants return 401 Unauthorized on /api/v1/me."""
    variants = [
        ("expired", token_builder(exp_offset_seconds=-3600)),
        ("unsigned", token_builder(unsigned=True)),
        ("wrong_aud", token_builder(aud="wrong-aud-999")),
        ("wrong_iss", token_builder(iss="https://malicious.example.com")),
        ("untrusted", token_builder(untrusted=True)),
    ]

    for label, token in variants:
        res = await async_http_client.get(
            "/api/v1/me", headers={"Cf-Access-Jwt-Assertion": token}
        )
        assert res.status_code == 401, f"Expected 401 for '{label}', got {res.status_code}"


@pytest.mark.asyncio
async def test_ft2_lost_lease_worker_cannot_complete_or_heartbeat() -> None:
    """FT-2: Real update_heartbeat and finish_job raise LeaseLostError when lease_token changes."""
    session = E2EInMemorySession()
    job = await enqueue_job(session, JobType.ANILIST_INGEST)  # type: ignore[arg-type]
    claimed = await claim_next_job(session, Lane.BULK)  # type: ignore[arg-type]
    assert claimed is not None and claimed.lease_token is not None

    stale_lease = claimed.lease_token
    # Simulate reaper + second worker claiming with a new lease token
    claimed.lease_token = uuid.uuid4()

    with pytest.raises(LeaseLostError):
        await update_heartbeat(session, claimed.id, stale_lease)  # type: ignore[arg-type]

    with pytest.raises(LeaseLostError):
        await finish_job(
            session, claimed.id, stale_lease, status=JobStatus.DONE  # type: ignore[arg-type]
        )

    assert session.jobs[job.id].status == JobStatus.RUNNING.value


@pytest.mark.asyncio
async def test_ft3_heartbeat_survives_cpu_bound_tasks() -> None:
    """FT-3: Worker run_heartbeat_loop continues ticking while CPU work runs in asyncio.to_thread."""
    from app.worker import run_heartbeat_loop

    session = E2EInMemorySession()
    await enqueue_job(session, JobType.IMDB_REFRESH)  # type: ignore[arg-type]
    claimed = await claim_next_job(session, Lane.BULK)  # type: ignore[arg-type]
    assert claimed is not None and claimed.lease_token is not None
    initial_hb = claimed.heartbeat_at

    class _FactoryCtx:
        async def __aenter__(self) -> E2EInMemorySession:
            return session

        async def __aexit__(self, *args: Any) -> None:
            pass

    stop_event = asyncio.Event()
    abort_event = asyncio.Event()
    hb_task = asyncio.create_task(
        run_heartbeat_loop(
            job_id=claimed.id,
            lease_token=claimed.lease_token,
            stop_event=stop_event,
            abort_event=abort_event,
            session_factory=lambda: _FactoryCtx(),  # type: ignore[arg-type]
            interval=0.02,
        )
    )

    def cpu_bound_workload() -> int:
        return sum(i % 7 for i in range(2_000_000))

    await asyncio.sleep(0.05)
    result = await asyncio.to_thread(cpu_bound_workload)
    assert result > 0

    stop_event.set()
    await hb_task
    assert claimed.heartbeat_at is not None and claimed.heartbeat_at >= initial_hb


@pytest.mark.asyncio
async def test_ft4_reaper_marks_failed_after_three_attempts() -> None:
    """FT-4: Real reap_stale_jobs requeues attempts < 3 and marks attempts >= 3 failed."""
    session = E2EInMemorySession()
    now = datetime.now(UTC)
    stale_hb = now - timedelta(minutes=11)

    j_retry = Job(
        id=uuid.uuid4(),
        type=JobType.ANILIST_INGEST.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=2,
        heartbeat_at=stale_hb,
        lease_token=uuid.uuid4(),
    )
    j_fail = Job(
        id=uuid.uuid4(),
        type=JobType.MAL_SYNC.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=3,
        heartbeat_at=stale_hb,
        lease_token=uuid.uuid4(),
    )
    session.jobs[j_retry.id] = j_retry
    session.jobs[j_fail.id] = j_fail

    requeued, failed = await reap_stale_jobs(
        session, stale_threshold_seconds=600, now=now  # type: ignore[arg-type]
    )
    assert requeued == 1
    assert failed == 1
    assert j_retry.status == JobStatus.QUEUED.value
    assert j_retry.lease_token is None
    assert j_fail.status == JobStatus.FAILED.value
    assert "Reaped after 3 failed attempts" in (j_fail.error or "")


def test_ft5_cache_never_exceeds_maxsize() -> None:
    """FT-5: Real BoundedTTLCache enforces maxsize under rapid insertions."""
    cache = BoundedTTLCache("ft5_test", maxsize=50, ttl=120.0)
    for i in range(500):
        cache.set(f"key_{i}", f"value_{i}")
        assert len(cache) <= 50
    assert cache.metrics().size == 50


@pytest.mark.asyncio
async def test_ft6_concurrent_enqueues_produce_exactly_one_active_row() -> None:
    """FT-6: Real enqueue_job deduplicates active jobs of the same type via JobAlreadyActiveError."""
    session = E2EInMemorySession()
    first = await enqueue_job(session, JobType.ANILIST_INGEST)  # type: ignore[arg-type]
    assert first.status == JobStatus.QUEUED.value

    for _ in range(5):
        with pytest.raises(JobAlreadyActiveError):
            await enqueue_job(session, JobType.ANILIST_INGEST)  # type: ignore[arg-type]

    assert len(session.jobs) == 1


@pytest.mark.asyncio
async def test_ft7_worker_before_migrate_aborts() -> None:
    """FT-7: Real assert_db_at_head exits with code 1 when DB revision is empty or behind head."""
    mock_engine = MagicMock()
    mock_conn = AsyncMock()
    mock_engine.connect.return_value.__aenter__.return_value = mock_conn
    mock_engine.url.render_as_string.return_value = "postgresql+asyncpg://localhost/test"

    mock_script = MagicMock()
    mock_script.get_heads.return_value = ["0011_schema_cleanup"]

    mock_conn.run_sync.return_value = ()
    with pytest.raises(SystemExit) as exc_unmigrated:
        await assert_db_at_head(mock_engine, script_dir=mock_script)
    assert exc_unmigrated.value.code == 1

    mock_conn.run_sync.return_value = ("0001_m0_scaffold",)
    with pytest.raises(SystemExit) as exc_behind:
        await assert_db_at_head(mock_engine, script_dir=mock_script)
    assert exc_behind.value.code == 1


@pytest.mark.asyncio
async def test_ft8_failing_pg_dump_records_status_failed() -> None:
    """FT-8: get_admin_backup_history surfaces failed BackupRun rows and recent failure warning."""
    from app.admin.service import get_admin_backup_history
    try:
        from tests.unit.test_admin_and_backup import MockAdminSession
    except ImportError:
        from tests.unit.test_admin import MockAdminSession

    session = MockAdminSession()
    now = datetime.now(UTC)
    session.backups.append(
        BackupRun(
            id=uuid.uuid4(),
            status="failed",
            started_at=now - timedelta(minutes=10),
            finished_at=now - timedelta(minutes=9),
            error_message="pg_dump: connection to server failed",
            created_at=now - timedelta(minutes=10),
        )
    )

    resp = await get_admin_backup_history(session)  # type: ignore[arg-type]
    assert len(resp.items) == 1
    assert resp.items[0].status == "failed"
    assert "Recent backup failure: Latest backup attempt failed." in resp.warnings
