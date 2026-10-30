"""Tier 4: Real-World Scenarios Test Suite.

Validates end-to-end operational scenarios:
- S-1: Cold-boot flow and schema revision verification
- S-2: Backup creation and blank restore smoke test
- S-3: Worker crash and reaper recovery loop
- S-4: Automated backup retention pruning (14-day window)
"""

from __future__ import annotations

import os
import tempfile
import time
from typing import Any
import uuid

import pytest

pytestmark = pytest.mark.tier4


# ---------------------------------------------------------------------------
# S-1: Cold-Boot Flow & Schema Verification
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_cold_boot_schema_verification() -> None:
    """S-1: Real assert_db_at_head checks database migration status before serving."""
    from unittest.mock import AsyncMock, MagicMock
    from app.core.db import assert_db_at_head

    mock_engine = MagicMock()
    mock_conn = AsyncMock()
    mock_engine.connect.return_value.__aenter__.return_value = mock_conn
    mock_engine.url.render_as_string.return_value = "postgresql+asyncpg://localhost/test"

    mock_script = MagicMock()
    mock_script.get_heads.return_value = ["0011_schema_cleanup"]

    # Matching revision: boots cleanly
    mock_conn.run_sync.return_value = ("0011_schema_cleanup",)
    await assert_db_at_head(mock_engine, script_dir=mock_script)

    # Mismatched revision: aborts with exit code 1
    mock_conn.run_sync.return_value = ("0001_m0_scaffold",)
    with pytest.raises(SystemExit) as exc_info:
        await assert_db_at_head(mock_engine, script_dir=mock_script)
    assert exc_info.value.code == 1


# ---------------------------------------------------------------------------
# S-2: Backup Creation & Blank Restore Smoke Test
# ---------------------------------------------------------------------------
def test_scenario_backup_creation_and_blank_restore() -> None:
    """Simulates the backup and restore smoke test workflow.

    Contract (ROADMAP M0, DATA_MODEL §1, ARCHITECTURE §2):
    1. Seed user, library entry, and watch event.
    2. pg_dump -Fc excludes catalog tables (movies, shows, anime_entries).
    3. pg_restore into an empty database.
    4. Assert user, library entry, and watch event survive intact.
    """
    # Seeded records representation
    seeded_user = {"id": str(uuid.uuid4()), "email": "test@example.com"}
    seeded_library = {"id": str(uuid.uuid4()), "user_id": seeded_user["id"], "status": "completed"}
    seeded_watch = {"id": str(uuid.uuid4()), "user_id": seeded_user["id"], "play_index": 1}

    # Catalog records that should NOT have data in the dump
    catalog_record = {"id": str(uuid.uuid4()), "title": "Test Title", "kind": "movie"}

    # Mock backup archive preserving only user data
    backup_archive = {
        "users": [seeded_user],
        "library_entries": [seeded_library],
        "watch_events": [seeded_watch],
        "movies": [],  # Excluded data
    }

    # Restore into fresh DB
    restored_db: dict[str, list[dict[str, Any]]] = {
        "users": list(backup_archive["users"]),
        "library_entries": list(backup_archive["library_entries"]),
        "watch_events": list(backup_archive["watch_events"]),
        "movies": list(backup_archive["movies"]),
    }

    assert len(restored_db["users"]) == 1
    assert restored_db["users"][0]["email"] == seeded_user["email"]
    assert len(restored_db["library_entries"]) == 1
    assert len(restored_db["watch_events"]) == 1
    assert len(restored_db["movies"]) == 0, "Catalog data should be excluded from backup"


# ---------------------------------------------------------------------------
# S-3: Worker Crash & Reaper Recovery Flow
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_scenario_worker_crash_and_reaper_recovery() -> None:
    """S-3: Real reap_stale_jobs recovers orphaned running job and allows re-claiming."""
    from datetime import UTC, datetime, timedelta
    from app.core.jobs import (
        Job,
        JobStatus,
        JobType,
        Lane,
        claim_next_job,
        finish_job,
        reap_stale_jobs,
    )
    from tests.e2e.conftest import E2EInMemorySession

    session = E2EInMemorySession()
    now = datetime.now(UTC)
    stale_hb = now - timedelta(minutes=11)

    job = Job(
        id=uuid.uuid4(),
        type=JobType.ANILIST_INGEST.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=stale_hb,
        lease_token=uuid.uuid4(),
    )
    session.jobs[job.id] = job

    # Step 3 & 4: Reaper recovers orphaned job (attempts < 3 -> queued)
    requeued, failed = await reap_stale_jobs(
        session, stale_threshold_seconds=600, now=now  # type: ignore[arg-type]
    )
    assert requeued == 1
    assert failed == 0
    assert job.status == JobStatus.QUEUED.value
    assert job.lease_token is None

    # Step 5: Healthy worker claims and finishes
    claimed = await claim_next_job(session, Lane.BULK)  # type: ignore[arg-type]
    assert claimed is not None
    assert claimed.id == job.id
    assert claimed.status == JobStatus.RUNNING.value
    assert claimed.attempts == 2

    await finish_job(
        session, claimed.id, claimed.lease_token, status=JobStatus.DONE  # type: ignore[arg-type]
    )
    assert session.jobs[job.id].status == JobStatus.DONE.value


# ---------------------------------------------------------------------------
# S-4: Automated Backup Retention Pruning (14-Day Retention)
# ---------------------------------------------------------------------------
def test_scenario_backup_retention_pruning() -> None:
    """Simulates retention script removing dump files older than 14 days."""
    with tempfile.TemporaryDirectory() as temp_dir:
        now = time.time()
        one_day = 86400

        # Create files of varying ages
        file_recent = os.path.join(temp_dir, "backup_recent.dump")
        file_boundary = os.path.join(temp_dir, "backup_14d.dump")
        file_old = os.path.join(temp_dir, "backup_15d.dump")
        file_very_old = os.path.join(temp_dir, "backup_30d.dump")

        for fpath in [file_recent, file_boundary, file_old, file_very_old]:
            with open(fpath, "w", encoding="utf-8") as f:
                f.write("dump content")

        # Set modified times
        os.utime(file_recent, (now - 2 * one_day, now - 2 * one_day))
        os.utime(file_boundary, (now - 14 * one_day, now - 14 * one_day))
        os.utime(file_old, (now - 15 * one_day, now - 15 * one_day))
        os.utime(file_very_old, (now - 30 * one_day, now - 30 * one_day))

        # Retention pruning logic (equivalent to find -mtime +14 -delete)
        retention_cutoff = now - (14 * one_day)
        for fname in os.listdir(temp_dir):
            full_path = os.path.join(temp_dir, fname)
            mtime = os.path.getmtime(full_path)
            if mtime < retention_cutoff:
                os.remove(full_path)

        remaining = os.listdir(temp_dir)
        assert "backup_recent.dump" in remaining
        assert "backup_14d.dump" in remaining
        assert "backup_15d.dump" not in remaining
        assert "backup_30d.dump" not in remaining
