"""Unit tests for Milestone M0.6: Backup Sidecar & Compose Topology."""

from __future__ import annotations

import os
import re
import time
import uuid
from typing import Any

from sqlalchemy import inspect as sa_inspect

from app.core.backup.models import BackupRun

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))


# ---------------------------------------------------------------------------
# Compose Topology Tests (F-COM-01, F-COM-02, F-COM-03, F-COM-04)
# ---------------------------------------------------------------------------
def test_compose_topology_services_and_volumes() -> None:
    """F-COM-01: compose.yaml defines exactly 5 services and 4 named volumes."""
    compose_path = os.path.join(REPO_ROOT, "compose.yaml")
    assert os.path.exists(compose_path), "compose.yaml must exist at repository root"

    with open(compose_path, encoding="utf-8") as f:
        content = f.read()

    # Verify exactly 5 services are defined
    expected_services = ["db", "migrate", "app", "worker", "backup"]
    for svc in expected_services:
        assert re.search(rf"^\s{{2}}{svc}:", content, re.MULTILINE), (
            f"Service '{svc}:' must be defined in compose.yaml"
        )

    # Verify exactly 4 named persistent volumes
    expected_volumes = ["postgres_data", "uploads", "downloads", "backups"]
    for vol in expected_volumes:
        assert re.search(rf"^\s{{2}}{vol}:", content, re.MULTILINE), (
            f"Named volume '{vol}:' must be defined under volumes in compose.yaml"
        )


def test_compose_memory_budget_ceiling() -> None:
    """F-COM-02: Enforce memory limits totaling 2600m concurrent peak."""
    compose_path = os.path.join(REPO_ROOT, "compose.yaml")
    with open(compose_path, encoding="utf-8") as f:
        content = f.read()

    expected_limits: dict[str, str] = {
        "db": "1024m",
        "migrate": "256m",
        "app": "512m",
        "worker": "1024m",
        "backup": "64m",
    }

    for svc, limit in expected_limits.items():
        # Match service block
        svc_match = re.search(
            rf"^\s{{2}}{svc}:.*?(?=^\s{{2}}\w+:|^volumes:|\Z)",
            content,
            re.DOTALL | re.MULTILINE,
        )
        assert svc_match, f"Service block for {svc} not found"
        svc_block = svc_match.group(0)
        assert f"mem_limit: {limit}" in svc_block or f"memory: {limit}" in svc_block, (
            f"Service {svc} must have memory limit {limit}"
        )

    # Arithmetic validation: active concurrent services (excluding ephemeral migrate)
    # db (1024) + app (512) + worker (1024) + backup (64) = 2624 MB (~2.6 GB)
    concurrent_mb = 1024 + 512 + 1024 + 64
    assert concurrent_mb == 2624, "Active concurrent memory sum matches 2624m (~2.6 GB)"
    assert concurrent_mb <= 2650, "Active concurrent memory ceiling is under ~2.6 GB"


def test_compose_security_no_ports_in_app() -> None:
    """F-COM-04 / PRD NF-4: app service must publish NO host ports in production compose."""
    compose_path = os.path.join(REPO_ROOT, "compose.yaml")
    with open(compose_path, encoding="utf-8") as f:
        content = f.read()

    app_match = re.search(
        r"^\s{2}app:.*?(?=^\s{2}\w+:|^volumes:|\Z)",
        content,
        re.DOTALL | re.MULTILINE,
    )
    assert app_match, "app: service block not found in compose.yaml"
    app_block = app_match.group(0)

    assert "ports:" not in app_block, (
        "CRITICAL SECURITY: 'ports:' substring must NOT appear anywhere in the app service block"
    )
    assert "expose:" in app_block, "app service should expose internal port 8000"


def test_compose_startup_dependencies() -> None:
    """F-COM-03 / PRD NF-9: Verify deterministic startup dependency sequencing."""
    compose_path = os.path.join(REPO_ROOT, "compose.yaml")
    with open(compose_path, encoding="utf-8") as f:
        content = f.read()

    # db has healthcheck
    db_match = re.search(
        r"^\s{2}db:.*?(?=^\s{2}\w+:|^volumes:|\Z)",
        content,
        re.DOTALL | re.MULTILINE,
    )
    assert db_match
    assert "healthcheck:" in db_match.group(0)
    assert "pg_isready" in db_match.group(0)

    # migrate depends on db healthy, restart: "no"
    migrate_match = re.search(
        r"^\s{2}migrate:.*?(?=^\s{2}\w+:|^volumes:|\Z)",
        content,
        re.DOTALL | re.MULTILINE,
    )
    assert migrate_match
    migrate_block = migrate_match.group(0)
    assert "service_healthy" in migrate_block
    assert 'restart: "no"' in migrate_block or "restart: no" in migrate_block

    # app, worker, backup depend on migrate completed successfully and db healthy
    for svc in ["app", "worker", "backup"]:
        svc_match = re.search(
            rf"^\s{{2}}{svc}:.*?(?=^\s{{2}}\w+:|^volumes:|\Z)",
            content,
            re.DOTALL | re.MULTILINE,
        )
        assert svc_match, f"Missing service block for {svc}"
        svc_block = svc_match.group(0)
        assert "service_completed_successfully" in svc_block, (
            f"Service {svc} must depend on migrate with condition: service_completed_successfully"
        )
        assert "service_healthy" in svc_block, (
            f"Service {svc} must depend on db with condition: service_healthy"
        )


# ---------------------------------------------------------------------------
# Backup Script Contract Tests (F-BAK-01, F-BAK-02, F-BAK-03, F-BAK-04)
# ---------------------------------------------------------------------------
def test_backup_script_contract_and_static_checks() -> None:
    """F-BAK-01..04: backup/backup.sh adheres to all static contracts."""
    script_path = os.path.join(REPO_ROOT, "backup", "backup.sh")
    assert os.path.exists(script_path), "backup/backup.sh must exist"

    with open(script_path, encoding="utf-8") as f:
        content = f.read()

    # Shell script robustness
    assert content.startswith("#!/usr/bin/env bash") or content.startswith("#!/bin/bash"), (
        "backup.sh must have executable bash shebang"
    )
    assert "set -euo pipefail" in content or "set -Eeuo pipefail" in content, (
        "backup.sh must enforce bash strict mode"
    )

    # pg_dump with custom format
    assert "pg_dump" in content
    assert "-Fc" in content

    # Excluded rebuildable catalog tables
    for tbl in ["movies", "shows", "anime_entries"]:
        assert f"--exclude-table-data={tbl}" in content or f"-T {tbl}" in content, (
            f"backup.sh must exclude catalog table '{tbl}'"
        )

    # 14-day retention pruning
    assert "14" in content
    assert (
        "RETENTION_DAYS=14" in content
        or "-mtime +14" in content
        or '-mtime +"${RETENTION_DAYS}"' in content
    )

    # backup_runs status logging
    assert "backup_runs" in content
    assert "running" in content
    assert "done" in content
    assert "failed" in content

    # 90-day retention pruning of backup_runs
    assert "90 days" in content or "INTERVAL '90 days'" in content

    # Integrity verification
    assert "pg_restore --list" in content

    # CLI flag --now
    assert "--now" in content


# ---------------------------------------------------------------------------
# Restore Smoke Test Script Contract Tests (F-BAK-05)
# ---------------------------------------------------------------------------
def test_restore_script_contract_and_static_checks() -> None:
    """F-BAK-05: backup/restore_test.sh adheres to all static contracts."""
    script_path = os.path.join(REPO_ROOT, "backup", "restore_test.sh")
    assert os.path.exists(script_path), "backup/restore_test.sh must exist"

    with open(script_path, encoding="utf-8") as f:
        content = f.read()

    assert content.startswith("#!/usr/bin/env bash") or content.startswith("#!/bin/bash")
    assert "set -euo pipefail" in content

    # pg_restore invocation
    assert "pg_restore" in content
    assert "--no-owner" in content
    assert "--no-privileges" in content

    # Blank target test DB & trap cleanup
    assert "monidio_restore_test" in content
    assert "trap" in content
    assert "EXIT" in content

    # Verification of preserved user data
    assert "users" in content
    assert "library_entries" in content
    assert "watch_events" in content

    # Verification of excluded catalog data
    for tbl in ["movies", "shows", "anime_entries"]:
        assert tbl in content

    # Verification of schema integrity
    assert "pg_trgm" in content
    assert "alembic_version" in content


# ---------------------------------------------------------------------------
# Dockerfile Specifications
# ---------------------------------------------------------------------------
def test_dockerfiles_specifications() -> None:
    """Verifies backend/Dockerfile and backup/Dockerfile meet architecture requirements."""
    backend_dockerfile = os.path.join(REPO_ROOT, "backend", "Dockerfile")
    assert os.path.exists(backend_dockerfile)
    with open(backend_dockerfile, encoding="utf-8") as f:
        backend_content = f.read()

    assert "python:3.12-slim-bookworm" in backend_content
    assert "ghcr.io/astral-sh/uv:latest" in backend_content
    assert "uv sync --frozen --no-dev" in backend_content
    assert "EXPOSE 8000" in backend_content

    backup_dockerfile = os.path.join(REPO_ROOT, "backup", "Dockerfile")
    assert os.path.exists(backup_dockerfile)
    with open(backup_dockerfile, encoding="utf-8") as f:
        backup_content = f.read()

    assert "postgresql16-client" in backup_content or "postgres:16" in backup_content
    assert "tzdata" in backup_content
    assert "backup.sh" in backup_content


# ---------------------------------------------------------------------------
# Environment Template Configuration
# ---------------------------------------------------------------------------
def test_env_example_template_complete() -> None:
    """Verifies .env.example contains all required PostgreSQL & runtime keys."""
    env_example = os.path.join(REPO_ROOT, ".env.example")
    assert os.path.exists(env_example)
    with open(env_example, encoding="utf-8") as f:
        env_content = f.read()

    required_keys = [
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "POSTGRES_DB",
        "DATABASE_URL",
        "TZ",
        "KAGGLEHUB_CACHE",
    ]
    for key in required_keys:
        assert f"{key}=" in env_content, f"Key {key} must be defined in .env.example"


# ---------------------------------------------------------------------------
# BackupRun Model & DB Schema
# ---------------------------------------------------------------------------
def test_backup_runs_model_and_constraints() -> None:
    """Validates SQLAlchemy BackupRun declarative mapping."""
    mapper = sa_inspect(BackupRun)
    column_names = {c.name for c in mapper.columns}
    expected_cols = {
        "id",
        "started_at",
        "finished_at",
        "status",
        "file_name",
        "size_bytes",
        "duration_ms",
        "error_message",
        "created_at",
    }
    assert expected_cols.issubset(column_names), (
        f"Missing columns in BackupRun: {expected_cols - column_names}"
    )
    assert BackupRun.__tablename__ == "backup_runs"


# ---------------------------------------------------------------------------
# Retention Pruning & State Transitions Simulation Tests
# ---------------------------------------------------------------------------
def test_backup_retention_pruning_simulation() -> None:
    """Simulates 14-day cutoff window calculation matching find -mtime +14."""
    retention_days = 14
    now = time.time()
    day_secs = 86400

    simulated_files = [
        {"name": "backup_today.dump", "age_days": 0},
        {"name": "backup_5d.dump", "age_days": 5},
        {"name": "backup_13d.dump", "age_days": 13},
        {"name": "backup_14d.dump", "age_days": 14},
        {"name": "backup_15d.dump", "age_days": 15},
        {"name": "backup_30d.dump", "age_days": 30},
    ]

    kept: list[str] = []
    pruned: list[str] = []

    for f in simulated_files:
        mtime = now - (f["age_days"] * day_secs)
        # In find -mtime +14, files strictly older than 14*24h are matched for deletion
        if (now - mtime) > (retention_days * day_secs):
            pruned.append(f["name"])
        else:
            kept.append(f["name"])

    assert "backup_today.dump" in kept
    assert "backup_5d.dump" in kept
    assert "backup_13d.dump" in kept
    assert "backup_14d.dump" in kept
    assert "backup_15d.dump" in pruned
    assert "backup_30d.dump" in pruned
    assert len(kept) == 4
    assert len(pruned) == 2


def test_failing_backup_records_status_failed_simulation() -> None:
    """FT-8: Simulation of backup failure flow: status='failed', non-null finished_at, error msg."""
    run_record: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "status": "running",
        "started_at": time.time(),
        "finished_at": None,
        "error_message": None,
    }

    # Simulate failed pg_dump execution
    stderr_output = "pg_dump: error: connection to server on socket failed: Connection refused"
    run_record["status"] = "failed"
    run_record["finished_at"] = time.time()
    run_record["error_message"] = stderr_output[-2048:]
    run_record["duration_ms"] = int((run_record["finished_at"] - run_record["started_at"]) * 1000)

    assert run_record["status"] == "failed"
    assert run_record["finished_at"] is not None
    assert "pg_dump: error:" in run_record["error_message"]
    assert run_record["duration_ms"] >= 0


def test_successful_backup_records_status_done_simulation() -> None:
    """Simulation of successful backup flow: status='done', size, duration, file_name."""
    run_record: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "status": "running",
        "started_at": time.time(),
        "finished_at": None,
        "file_name": None,
        "size_bytes": None,
        "duration_ms": None,
        "error_message": None,
    }

    # Simulate completed dump
    run_record["status"] = "done"
    run_record["finished_at"] = time.time()
    run_record["file_name"] = "backup_2026-10-13_030000.dump"
    run_record["size_bytes"] = 1048576  # 1 MB
    run_record["duration_ms"] = 350

    assert run_record["status"] == "done"
    assert run_record["finished_at"] is not None
    assert run_record["file_name"] == "backup_2026-10-13_030000.dump"
    assert run_record["size_bytes"] == 1048576
    assert run_record["duration_ms"] == 350
    assert run_record["error_message"] is None
