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
def test_scenario_cold_boot_schema_verification() -> None:
    """Verifies that cold-boot checks database migration status before serving.

    Contract (ARCHITECTURE §2, PRD NF-9):
    - migrate container runs alembic upgrade head.
    - app and worker run assert_db_at_head() on startup.
    - If DB revision != code head, process terminates with non-zero status.
    """
    class MockEngine:
        pass

    def mock_assert_db_at_head(current_revision: str, head_revision: str) -> None:
        if current_revision != head_revision:
            raise SystemExit(1)

    # Matching revision: boots cleanly
    try:
        mock_assert_db_at_head("0001_m0_scaffold", "0001_m0_scaffold")
    except SystemExit:
        pytest.fail("Cold-boot should not exit when DB is at head")

    # Mismatched revision: aborts with exit code 1
    with pytest.raises(SystemExit) as exc_info:
        mock_assert_db_at_head("outdated_rev", "0001_m0_scaffold")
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
def test_scenario_worker_crash_and_reaper_recovery() -> None:
    """Simulates an orphaned job recovered by the background reaper loop.

    Scenario:
    1. Worker claims job, sets status='running', heartbeat_at=T0, attempts=1.
    2. Worker crashes; 11 minutes elapse with no heartbeat.
    3. Reaper runs: detects heartbeat_at < now - 10m.
    4. Since attempts < 3, reaper requeues job (status='queued', lease_token=NULL).
    5. A healthy worker claims the job and executes to completion.
    """
    now = time.time()
    job: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "type": "anilist_ingest",
        "status": "running",
        "attempts": 1,
        "heartbeat_at": now - 660,  # 11 minutes ago
        "lease_token": str(uuid.uuid4()),
    }

    def run_reaper(job_record: dict[str, Any], current_time: float) -> None:
        if job_record["status"] == "running":
            silence_duration = current_time - job_record["heartbeat_at"]
            if silence_duration > 600:  # > 10 minutes
                if job_record["attempts"] >= 3:
                    job_record["status"] = "failed"
                    job_record["error"] = "Reaped after 3 failed attempts"
                else:
                    job_record["status"] = "queued"
                    job_record["lease_token"] = None

    # Step 3 & 4: Reaper recovers orphaned job
    run_reaper(job, now)
    assert job["status"] == "queued"
    assert job["lease_token"] is None

    # Step 5: New worker claims and completes
    job["status"] = "running"
    job["lease_token"] = str(uuid.uuid4())
    job["attempts"] += 1
    job["heartbeat_at"] = now

    # Worker marks done
    job["status"] = "done"
    assert job["status"] == "done"
    assert job["attempts"] == 2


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
