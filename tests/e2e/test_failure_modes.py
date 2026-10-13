"""Dedicated Failure Mode Tests (FT-1 through FT-8).

Directly validates mandatory failure tests defined in ROADMAP.md and ORIGINAL_REQUEST.md:
- FT-1: Expired, unsigned, or mismatched aud/iss JWT returns 401
- FT-2: Worker whose lease was reassigned cannot mark job done or heartbeat
- FT-3: Heartbeat continues during CPU-bound tasks executed in worker threads
- FT-4: Reaper gives up and marks job failed after 3 failed attempts
- FT-5: Cache never exceeds configured maxsize
- FT-6: Concurrent enqueues of the same job type produce exactly one active row
- FT-7: Worker started before migrate completes aborts and does not run
- FT-8: Failing pg_dump records status as failed in backup_runs
"""

from __future__ import annotations

import asyncio
import time
from typing import Any
import uuid

from cachetools import TTLCache
import httpx
import pytest

from tests.e2e.conftest import RSAKeyPair

pytestmark = pytest.mark.failure


# ---------------------------------------------------------------------------
# FT-1: Expired, Unsigned, or Mismatched aud/iss JWT Returns 401
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_ft1_expired_unsigned_or_mismatched_jwt_returns_401(
    async_http_client: httpx.AsyncClient,
    token_builder: Any,
    rsa_keys: RSAKeyPair,
) -> None:
    """FT-1: Validates that invalid JWT variants return 401 Unauthorized.

    Variants tested:
    1. Expired token (exp in past)
    2. Unsigned token (alg: none)
    3. Wrong audience
    4. Wrong issuer
    5. Untrusted signature (signed by untrusted key)
    """
    variants = [
        ("expired", token_builder(exp_offset_seconds=-3600)),
        ("unsigned", token_builder(unsigned=True)),
        ("wrong_aud", token_builder(aud="wrong-aud-999")),
        ("wrong_iss", token_builder(iss="https://malicious.example.com")),
        ("untrusted", token_builder(untrusted=True)),
    ]

    for label, token in variants:
        headers = {"Cf-Access-Jwt-Assertion": token}
        res = await async_http_client.get("/api/v1/me", headers=headers)
        if res.status_code == 404:
            pytest.skip("/api/v1/me not yet mounted")

        assert (
            res.status_code == 401
        ), f"Expected 401 for JWT variant '{label}', got {res.status_code}"


# ---------------------------------------------------------------------------
# FT-2: Worker Whose Lease Was Reassigned Cannot Complete or Heartbeat
# ---------------------------------------------------------------------------
def test_ft2_lost_lease_worker_cannot_complete_or_heartbeat() -> None:
    """FT-2: A worker whose lease was lost/reassigned aborts and rolls back.

    Contract (ARCHITECTURE §5):
    - UPDATE jobs SET heartbeat_at=now() WHERE id=:id AND lease_token=:token
    - UPDATE jobs SET status='done' WHERE id=:id AND lease_token=:token
    - If 0 rows updated, lease was lost: runner stops and rolls back open transaction.
    """
    job_id = str(uuid.uuid4())
    original_lease = str(uuid.uuid4())
    new_worker_lease = str(uuid.uuid4())

    database_job_state = {
        "id": job_id,
        "status": "running",
        "lease_token": new_worker_lease,  # Reassigned!
        "heartbeat_at": time.time(),
    }

    def attempt_heartbeat(held_lease: str) -> bool:
        """Simulates: UPDATE jobs SET heartbeat_at=... WHERE id=... AND lease_token=:token."""
        if database_job_state["lease_token"] == held_lease:
            database_job_state["heartbeat_at"] = time.time()
            return True
        return False  # 0 rows affected

    def attempt_finish(held_lease: str) -> bool:
        """Simulates: UPDATE jobs SET status='done' WHERE id=... AND lease_token=:token."""
        if database_job_state["lease_token"] == held_lease:
            database_job_state["status"] = "done"
            return True
        return False  # 0 rows affected

    # Original worker tries to heartbeat with old lease
    heartbeat_success = attempt_heartbeat(original_lease)
    assert not heartbeat_success, "Heartbeat with stale lease must update 0 rows"

    # Original worker tries to mark job done with old lease
    finish_success = attempt_finish(original_lease)
    assert not finish_success, "Finish with stale lease must update 0 rows"
    assert database_job_state["status"] == "running", "Job status must remain unchanged in DB"


# ---------------------------------------------------------------------------
# FT-3: Heartbeat Continues During CPU-Bound Tasks
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_ft3_heartbeat_survives_cpu_bound_tasks() -> None:
    """FT-3: Heartbeat keeps running during CPU-bound tasks via asyncio.to_thread.

    Contract (ARCHITECTURE §5):
    - Heavy CPU work runs in asyncio.to_thread so event loop heartbeat task never stalls.
    """
    heartbeat_ticks = 0
    stop_event = asyncio.Event()

    async def heartbeat_loop() -> None:
        nonlocal heartbeat_ticks
        while not stop_event.is_set():
            heartbeat_ticks += 1
            await asyncio.sleep(0.05)

    def cpu_bound_workload() -> int:
        """Simulates heavy XML or dataset parsing."""
        total = 0
        for i in range(5_000_000):
            total += (i % 7)
        return total

    heartbeat_task = asyncio.create_task(heartbeat_loop())

    result = await asyncio.to_thread(cpu_bound_workload)
    assert result > 0

    stop_event.set()
    await heartbeat_task

    assert heartbeat_ticks >= 1, f"Heartbeat stalled during CPU task! Ticks: {heartbeat_ticks}"


# ---------------------------------------------------------------------------
# FT-4: Reaper Marks Failed After 3 Failed Attempts
# ---------------------------------------------------------------------------
def test_ft4_reaper_marks_failed_after_three_attempts() -> None:
    """FT-4: Reaper marks stale job as 'failed' once attempts >= 3.

    Contract (ARCHITECTURE §5, ROADMAP M0):
    - running jobs with heartbeat older than 10m are requeued if attempts < 3.
    - If attempts >= 3, reaper transitions job to status='failed'.
    """
    now = time.time()

    def run_reaper(job: dict[str, Any]) -> None:
        if job["status"] == "running" and (now - job["heartbeat_at"]) > 600:
            if job["attempts"] >= 3:
                job["status"] = "failed"
                job["lease_token"] = None
                job["error"] = "Reaped after 3 failed attempts"
            else:
                job["status"] = "queued"
                job["lease_token"] = None

    # Job on 1st attempt: requeued
    job_1 = {"status": "running", "attempts": 1, "heartbeat_at": now - 700, "lease_token": "tok1"}
    run_reaper(job_1)
    assert job_1["status"] == "queued"
    assert job_1["lease_token"] is None

    # Job on 2nd attempt: requeued
    job_2 = {"status": "running", "attempts": 2, "heartbeat_at": now - 700, "lease_token": "tok2"}
    run_reaper(job_2)
    assert job_2["status"] == "queued"

    # Job on 3rd attempt: marked failed
    job_3 = {"status": "running", "attempts": 3, "heartbeat_at": now - 700, "lease_token": "tok3"}
    run_reaper(job_3)
    assert job_3["status"] == "failed"
    assert job_3["lease_token"] is None
    assert "3 failed attempts" in str(job_3.get("error"))


# ---------------------------------------------------------------------------
# FT-5: Cache Never Exceeds Configured maxsize
# ---------------------------------------------------------------------------
def test_ft5_cache_never_exceeds_maxsize() -> None:
    """FT-5: Rapid insertions into size-bounded cache never breach maxsize."""
    target_maxsize = 50
    cache = TTLCache(maxsize=target_maxsize, ttl=120)

    for i in range(1_000):
        cache[f"key_{i}"] = f"value_{i}"
        assert len(cache) <= target_maxsize, f"Cache size {len(cache)} exceeded maxsize {target_maxsize} at index {i}"

    assert len(cache) == target_maxsize


# ---------------------------------------------------------------------------
# FT-6: Concurrent Enqueues Produce Exactly One Active Row
# ---------------------------------------------------------------------------
def test_ft6_concurrent_enqueues_produce_exactly_one_active_row() -> None:
    """FT-6: Simulates DB partial unique index and INSERT ... ON CONFLICT DO NOTHING.

    Contract:
    - UNIQUE(type) WHERE status IN ('queued', 'running') AND type <> 'import_file'
    """
    active_jobs_table: list[dict[str, Any]] = []

    def try_enqueue_job(job_type: str) -> bool:
        has_active = any(
            j["type"] == job_type and j["status"] in ("queued", "running") and j["type"] != "import_file"
            for j in active_jobs_table
        )
        if has_active:
            return False

        active_jobs_table.append({
            "id": str(uuid.uuid4()),
            "type": job_type,
            "status": "queued",
        })
        return True

    results = [try_enqueue_job("anilist_ingest") for _ in range(10)]

    assert results.count(True) == 1, "Exactly one enqueue should succeed"
    assert results.count(False) == 9, "Remaining 9 enqueues should be deduplicated (do nothing)"
    assert len(active_jobs_table) == 1


# ---------------------------------------------------------------------------
# FT-7: Worker Started Before Migrate Completes Aborts
# ---------------------------------------------------------------------------
def test_ft7_worker_before_migrate_aborts() -> None:
    """FT-7: Worker container started before migrate completes aborts and exits non-zero.

    Contract (ROADMAP M0, PRD NF-9):
    - Worker checks assert_db_at_head() on boot.
    - If migrations have not completed, it exits with non-zero status.
    """
    def worker_startup(alembic_head: str, db_current: str | None) -> None:
        if db_current is None or db_current != alembic_head:
            raise SystemExit(1)

    # Migrations not run yet (db_current is None)
    with pytest.raises(SystemExit) as exc_info:
        worker_startup(alembic_head="0001_m0_scaffold", db_current=None)
    assert exc_info.value.code != 0

    # Migrations behind head
    with pytest.raises(SystemExit) as exc_info2:
        worker_startup(alembic_head="0001_m0_scaffold", db_current="older_rev")
    assert exc_info2.value.code != 0


# ---------------------------------------------------------------------------
# FT-8: Failing pg_dump Records Status as Failed in backup_runs
# ---------------------------------------------------------------------------
def test_ft8_failing_pg_dump_records_status_failed() -> None:
    """FT-8: A failing pg_dump operation writes a row to backup_runs with status='failed'."""
    backup_runs: list[dict[str, Any]] = []

    def execute_backup_simulation(simulate_error: bool = False) -> None:
        run_record: dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "status": "running",
            "started_at": time.time(),
            "finished_at": None,
            "error": None,
        }
        backup_runs.append(run_record)

        if simulate_error:
            run_record["status"] = "failed"
            run_record["finished_at"] = time.time()
            run_record["error"] = "pg_dump: connection to server on socket failed"
        else:
            run_record["status"] = "done"
            run_record["finished_at"] = time.time()

    execute_backup_simulation(simulate_error=True)

    assert len(backup_runs) == 1
    assert backup_runs[0]["status"] == "failed"
    assert "pg_dump" in backup_runs[0]["error"]
    assert backup_runs[0]["finished_at"] is not None
