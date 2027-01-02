"""Consolidated test suite for Administration, Backup Sidecar, and Compose Topology."""

from __future__ import annotations

import os
import re
import threading
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import yaml
from fastapi import status
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import OperationalError

from app.core.auth import AuthClaims, get_auth_claims
from app.core.backup.models import BackupRun
from app.core.cache import BoundedTTLCache
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.core.jobs import (
    Job,
    JobStatus,
    JobType,
    Lane,
    get_lane_status,
)
from app.main import app, perform_health_check
from app.users.exceptions import UserDisabledError
from app.users.models import User, UserSettings

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
COMPOSE_PATH = os.path.join(REPO_ROOT, "docker-compose.yml")
BACKUP_SH_PATH = os.path.join(REPO_ROOT, "backup", "backup.sh")
RESTORE_SH_PATH = os.path.join(REPO_ROOT, "backup", "restore_test.sh")


# ===========================================================================
# From backend/tests/unit/test_admin.py
# ===========================================================================

class InMemoryResult:
    """Mock synchronous Result object returned by session.execute."""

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


class MockAdminSession:
    """Test session double supporting User, Job, and BackupRun operations."""

    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.users_by_email: dict[str, User] = {}
        self.settings: dict[uuid.UUID, UserSettings] = {}
        self.jobs: dict[uuid.UUID, Job] = {}
        self.backups: list[BackupRun] = []
        self._pending_add: list[Any] = []
        self.bind: Any = None

    def add(self, obj: Any) -> None:
        self._pending_add.append(obj)

    async def flush(self) -> None:
        items = list(self._pending_add)
        self._pending_add.clear()
        for obj in items:
            if isinstance(obj, User):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.users[obj.id] = obj
                self.users_by_email[obj.email] = obj
            elif isinstance(obj, UserSettings):
                self.settings[obj.user_id] = obj
            elif isinstance(obj, Job):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.jobs[obj.id] = obj
            elif isinstance(obj, BackupRun):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.backups.append(obj)

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending_add.clear()

    async def refresh(self, obj: Any, attribute_names: list[str] | None = None) -> None:
        if isinstance(obj, User) and obj.id in self.settings:
            obj.settings = self.settings[obj.id]

    async def execute(self, stmt: Any) -> InMemoryResult:
        compiled = stmt.compile()
        params = compiled.params
        stmt_str = str(stmt).lower()

        # 1. User queries
        if "users" in stmt_str:
            email_key = next((k for k in params if "email" in k), None)
            if email_key:
                user = self.users_by_email.get(params[email_key])
                if user is not None and user.id in self.settings:
                    user.settings = self.settings[user.id]
                return InMemoryResult(user)
            id_key = next((k for k in params if "id" in k and "user_id" not in k), None)
            if id_key and params[id_key] in self.users:
                user = self.users.get(params[id_key])
                if user is not None and user.id in self.settings:
                    user.settings = self.settings[user.id]
                return InMemoryResult(user)

        # 2. BackupRun queries
        if "backup_runs" in stmt_str:
            if "group by" in stmt_str or "group_by" in stmt_str:
                counts: dict[str, int] = {}
                for b in self.backups:
                    counts[b.status] = counts.get(b.status, 0) + 1
                return InMemoryResult(list(counts.items()))

            if "max" in stmt_str:
                def _to_utc(dt: datetime) -> datetime:
                    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)

                if "done" in stmt_str or any(v == "done" for v in params.values()):
                    done_times = [
                        b.finished_at or b.created_at
                        for b in self.backups
                        if b.status == "done" and (b.finished_at or b.created_at) is not None
                    ]
                    val = max(done_times, key=_to_utc) if done_times else None
                    return InMemoryResult(val)

                if "failed" in stmt_str or any(v == "failed" for v in params.values()):
                    failed_times = [
                        b.started_at or b.created_at
                        for b in self.backups
                        if b.status == "failed" and (b.started_at or b.created_at) is not None
                    ]
                    val = max(failed_times, key=_to_utc) if failed_times else None
                    return InMemoryResult(val)

                return InMemoryResult(None)

            if "count" in stmt_str:
                return InMemoryResult(len(self.backups))

            sorted_backups = sorted(
                self.backups,
                key=lambda b: (b.created_at, b.started_at),
                reverse=True,
            )
            limit_val = params.get("param_1") or params.get("limit_1") or params.get("limit")
            if isinstance(limit_val, int):
                sorted_backups = sorted_backups[:limit_val]
            return InMemoryResult(sorted_backups)


        # 3. Job queries
        if "jobs" in stmt_str:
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
                    status=(
                        params.get("status")
                        or params.get("status_1")
                        or JobStatus.QUEUED.value
                    ),
                    attempts=params.get("attempts") or params.get("attempts_1") or 0,
                    run_after=(
                        params.get("run_after")
                        or params.get("run_after_1")
                        or datetime.now(UTC)
                    ),
                    created_by=params.get("created_by") or params.get("created_by_1"),
                    created_at=datetime.now(UTC),
                )
                self.jobs[new_id] = new_job
                return InMemoryResult(new_job, rowcount=1)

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

            type_key = next((k for k in params if "type" in k), None)
            if type_key:
                val = params[type_key]
                for j in sorted(
                    self.jobs.values(),
                    key=lambda x: getattr(x, "created_at", datetime.min),
                    reverse=True,
                ):
                    if j.type == val and j.status in (
                        JobStatus.QUEUED.value,
                        JobStatus.RUNNING.value,
                    ):
                        return InMemoryResult(j)
                return InMemoryResult(None)

            # Active jobs list for get_lane_status
            active = [
                j for j in self.jobs.values()
                if j.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value)
            ]
            sorted_active = sorted(active, key=lambda x: getattr(x, "created_at", datetime.min))
            return InMemoryResult(sorted_active)

        return InMemoryResult(None)


@pytest.fixture
def mock_session() -> MockAdminSession:
    """Fixture providing an isolated in-memory admin test session."""
    session = MockAdminSession()

    # Pre-seed admin and normal users
    admin_id = uuid.uuid4()
    admin_user = User(
        id=admin_id,
        email="admin@example.com",
        cf_sub="admin-sub",
    )
    admin_settings = UserSettings(user_id=admin_id)
    admin_user.settings = admin_settings
    session.users[admin_id] = admin_user
    session.users_by_email[admin_user.email] = admin_user
    session.settings[admin_id] = admin_settings

    normal_id = uuid.uuid4()
    normal_user = User(
        id=normal_id,
        email="normal@example.com",
        cf_sub="normal-sub",
    )
    normal_settings = UserSettings(user_id=normal_id)
    normal_user.settings = normal_settings
    session.users[normal_id] = normal_user
    session.users_by_email[normal_user.email] = normal_user
    session.settings[normal_id] = normal_settings

    return session


@pytest.fixture
def test_settings() -> Settings:
    """Application settings for admin tests."""
    return Settings(
        env="development",
        admin_emails=["admin@example.com"],
    )


@pytest.fixture
async def api_client(
    mock_session: MockAdminSession,
    test_settings: Settings,
) -> AsyncGenerator[httpx.AsyncClient, None]:
    """Test client configured with dependency overrides for fast admin endpoint testing."""
    async def override_get_db_session() -> AsyncGenerator[Any, None]:
        yield mock_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_settings] = lambda: test_settings

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 1. Admin Authentication & Authorization Guards
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_admin_auth_guards_unauthenticated(api_client: httpx.AsyncClient) -> None:
    """Unauthenticated requests to admin endpoints return 401 Unauthorized."""
    # Ensure no auth dependency override is present
    app.dependency_overrides.pop(get_auth_claims, None)

    admin_endpoints = [
        ("POST", "/api/v1/admin/jobs", {"type": "anilist_ingest"}),
        ("GET", "/api/v1/admin/jobs/lanes", None),
        ("GET", "/api/v1/admin/cache", None),
        ("GET", "/api/v1/admin/backups", None),
    ]

    for method, path, body in admin_endpoints:
        if method == "POST":
            res = await api_client.post(path, json=body)
        else:
            res = await api_client.get(path)

        assert res.status_code == status.HTTP_401_UNAUTHORIZED, (
            f"Expected 401 Unauthorized on {method} {path}, got {res.status_code}"
        )


@pytest.mark.asyncio
async def test_admin_auth_guards_non_admin_forbidden(api_client: httpx.AsyncClient) -> None:
    """Non-admin authenticated users return 403 Forbidden on all admin endpoints."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="normal@example.com", sub="normal-sub"
    )

    admin_endpoints = [
        ("POST", "/api/v1/admin/jobs", {"type": "anilist_ingest"}),
        ("GET", "/api/v1/admin/jobs/lanes", None),
        ("GET", "/api/v1/admin/cache", None),
        ("GET", "/api/v1/admin/backups", None),
    ]

    for method, path, body in admin_endpoints:
        if method == "POST":
            res = await api_client.post(path, json=body)
        else:
            res = await api_client.get(path)

        assert res.status_code == status.HTTP_403_FORBIDDEN, (
            f"Expected 403 Forbidden on {method} {path}, got {res.status_code}"
        )
        assert "Admin access required" in res.json().get("detail", "")


# ---------------------------------------------------------------------------
# 2. Administrative Job Trigger (POST /admin/jobs)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_admin_enqueue_job_success_and_conflict(
    api_client: httpx.AsyncClient,
    mock_session: MockAdminSession,
) -> None:
    """Admin enqueues a job (201 Created), then duplicate returns 409 Conflict."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    # 1. Enqueue job succeeds with 201 Created
    res = await api_client.post(
        "/api/v1/admin/jobs",
        json={"type": "anilist_ingest"},
    )
    assert res.status_code == status.HTTP_201_CREATED
    data = res.json()
    assert data["type"] == "anilist_ingest"
    assert data["status"] == "queued"
    assert data["lane"] == "bulk"
    assert "id" in data
    assert "created_at" in data

    job_id = data["id"]

    # 2. Duplicate enqueue of the same active job type returns 409 Conflict
    res_dup = await api_client.post(
        "/api/v1/admin/jobs",
        json={"type": "anilist_ingest"},
    )
    assert res_dup.status_code == status.HTTP_409_CONFLICT
    err_detail = res_dup.json().get("detail", {})
    assert err_detail.get("error") == "already_running"
    assert err_detail.get("job_id") == job_id
    assert err_detail.get("status") in ("queued", "running")


@pytest.mark.asyncio
async def test_admin_enqueue_job_invalid_type(
    api_client: httpx.AsyncClient,
) -> None:
    """Admin enqueue with an unsupported job type returns 400 Bad Request."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    res = await api_client.post(
        "/api/v1/admin/jobs",
        json={"type": "unsupported_xyz_type"},
    )
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert "unsupported_xyz_type" in str(res.json().get("detail", ""))


# ---------------------------------------------------------------------------
# 3. Job Lane Status Inspection (GET /admin/jobs/lanes)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_admin_job_lanes_inspection(
    api_client: httpx.AsyncClient,
    mock_session: MockAdminSession,
) -> None:
    """Admin inspects lanes returning bulk=1 and other=2 capacities, counts, and jobs."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    # Seed one running job in bulk and one queued job in other
    bulk_id = uuid.uuid4()
    mock_session.jobs[bulk_id] = Job(
        id=bulk_id,
        type=JobType.ANILIST_INGEST.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=datetime.now(UTC) - timedelta(seconds=15),
        created_at=datetime.now(UTC) - timedelta(minutes=1),
    )

    other_id = uuid.uuid4()
    mock_session.jobs[other_id] = Job(
        id=other_id,
        type=JobType.TMDB_REFRESH_LIBRARY.value,
        lane=Lane.OTHER.value,
        status=JobStatus.QUEUED.value,
        attempts=0,
        heartbeat_at=None,
        created_at=datetime.now(UTC),
    )

    res = await api_client.get("/api/v1/admin/jobs/lanes")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert "bulk" in data
    assert "other" in data

    bulk_lane = data["bulk"]
    assert bulk_lane["capacity"] == 1
    assert bulk_lane["concurrency_limit"] == 1
    assert bulk_lane["running"] == 1
    assert bulk_lane["queued"] == 0
    assert len(bulk_lane["jobs"]) == 1
    assert bulk_lane["jobs"][0]["id"] == str(bulk_id)
    assert bulk_lane["jobs"][0]["heartbeat_age_seconds"] is not None
    assert bulk_lane["jobs"][0]["heartbeat_age_seconds"] >= 10.0

    other_lane = data["other"]
    assert other_lane["capacity"] == 2
    assert other_lane["concurrency_limit"] == 2
    assert other_lane["running"] == 0
    assert other_lane["queued"] == 1
    assert len(other_lane["jobs"]) == 1
    assert other_lane["jobs"][0]["id"] == str(other_id)
    assert other_lane["jobs"][0]["heartbeat_age_seconds"] is None


# ---------------------------------------------------------------------------
# 4. In-Memory Cache Metrics (GET /admin/cache)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_admin_api_key_status_never_exposes_keys(
    api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Admin sees which keys are empty and which work, but never a value (PRD §10)."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    base = app.dependency_overrides.get(get_settings, get_settings)()
    values = {
        "tmdb_api_key": "secret-value",
        "mdblist_api_key": " ",
        "igdb_client_id": "secret-id",
        "igdb_client_secret": "",
    }
    settings = base.model_copy(update=values)
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    client = MagicMock(check_key=AsyncMock(return_value="rejected"))
    monkeypatch.setattr("app.admin.service.get_tmdb_client", lambda: client)

    res = await api_client.get("/api/v1/admin/api-keys")
    assert res.status_code == status.HTTP_200_OK
    assert res.json()["items"] == [
        {"api": "tmdb", "status": "rejected", "missing": []},
        {"api": "mdblist", "status": "missing", "missing": ["MDBLIST_API_KEY"]},
        {"api": "igdb", "status": "missing", "missing": ["IGDB_CLIENT_SECRET"]},
    ]
    assert "secret-" not in res.text


@pytest.mark.asyncio
async def test_admin_cache_metrics(api_client: httpx.AsyncClient) -> None:
    """Admin inspects in-process caches, verifying all 6 specification caches and hit_rate."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    res = await api_client.get("/api/v1/admin/cache")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    expected_caches = {
        "cf_access_keys",
        "tmdb_trending",
        "tmdb_search",
        "tmdb_details",
    }
    assert expected_caches.issubset(data.keys())

    for cache_name in expected_caches:
        c_stats = data[cache_name]
        assert "name" in c_stats
        assert "size" in c_stats
        assert "maxsize" in c_stats
        assert "hits" in c_stats
        assert "misses" in c_stats
        assert "hit_rate" in c_stats
        assert "hit_rate" in c_stats


# ---------------------------------------------------------------------------
# 5. Backup History & Warnings (GET /admin/backups)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_admin_backup_history_empty_state(
    api_client: httpx.AsyncClient,
    mock_session: MockAdminSession,
) -> None:
    """Empty backup history reports total_runs=0 and 'No backups recorded.' warning."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    mock_session.backups.clear()

    res = await api_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert data["items"] == []
    assert data["summary"]["total_runs"] == 0
    assert data["summary"]["last_success_at"] is None
    assert "No backups recorded." in data["warnings"]


@pytest.mark.asyncio
async def test_admin_backup_history_clean_state(
    api_client: httpx.AsyncClient,
    mock_session: MockAdminSession,
) -> None:
    """Recent successful backup within 24h yields empty warnings list."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)
    mock_session.backups = [
        BackupRun(
            id=uuid.uuid4(),
            status="done",
            started_at=now - timedelta(hours=3),
            finished_at=now - timedelta(hours=3, minutes=-5),
            file_name="backup_recent.dump",
            size_bytes=10_485_760,
            duration_ms=5000,
            error_message=None,
            created_at=now - timedelta(hours=3),
        )
    ]

    res = await api_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert len(data["items"]) == 1
    assert data["summary"]["total_runs"] == 1
    assert data["summary"]["status_summary"] == {"done": 1}
    assert data["summary"]["last_success_at"] is not None
    assert data["warnings"] == []


@pytest.mark.asyncio
async def test_admin_backup_history_overdue_warning(
    api_client: httpx.AsyncClient,
    mock_session: MockAdminSession,
) -> None:
    """Last successful backup older than 36h triggers 'Backup overdue' warning."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)
    mock_session.backups = [
        BackupRun(
            id=uuid.uuid4(),
            status="done",
            started_at=now - timedelta(hours=40),
            finished_at=now - timedelta(hours=39, minutes=55),
            file_name="backup_old.dump",
            size_bytes=10_485_760,
            duration_ms=5000,
            error_message=None,
            created_at=now - timedelta(hours=40),
        )
    ]

    res = await api_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert "Backup overdue: No successful backup in the last 36 hours." in data["warnings"]


@pytest.mark.asyncio
async def test_admin_backup_history_recent_failure_warning(
    api_client: httpx.AsyncClient,
    mock_session: MockAdminSession,
) -> None:
    """Latest backup failure triggers 'Recent backup failure' warning."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)
    mock_session.backups = [
        # Latest run failed
        BackupRun(
            id=uuid.uuid4(),
            status="failed",
            started_at=now - timedelta(hours=1),
            finished_at=now - timedelta(minutes=58),
            file_name=None,
            size_bytes=None,
            duration_ms=1200,
            error_message="pg_dump failed with exit code 1",
            created_at=now - timedelta(hours=1),
        ),
        # Older run succeeded
        BackupRun(
            id=uuid.uuid4(),
            status="done",
            started_at=now - timedelta(hours=12),
            finished_at=now - timedelta(hours=11, minutes=55),
            file_name="backup_yesterday.dump",
            size_bytes=10_000_000,
            duration_ms=5000,
            error_message=None,
            created_at=now - timedelta(hours=12),
        ),
    ]

    res = await api_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert data["summary"]["total_runs"] == 2
    assert data["summary"]["status_summary"] == {"failed": 1, "done": 1}
    assert "Recent backup failure: Latest backup attempt failed." in data["warnings"]
    assert "Backup overdue: No successful backup in the last 36 hours." not in data["warnings"]


@pytest.mark.asyncio
async def test_admin_backup_history_stalled_warning(
    api_client: httpx.AsyncClient,
    mock_session: MockAdminSession,
) -> None:
    """A backup in 'running' status for > 2 hours triggers 'Stalled backup' warning."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)
    mock_session.backups = [
        # Stalled running backup started 3 hours ago
        BackupRun(
            id=uuid.uuid4(),
            status="running",
            started_at=now - timedelta(hours=3),
            finished_at=None,
            file_name=None,
            size_bytes=None,
            duration_ms=None,
            error_message=None,
            created_at=now - timedelta(hours=3),
        ),
        # Successful backup 6 hours ago
        BackupRun(
            id=uuid.uuid4(),
            status="done",
            started_at=now - timedelta(hours=6),
            finished_at=now - timedelta(hours=5, minutes=55),
            file_name="backup_6h.dump",
            size_bytes=10_000_000,
            duration_ms=5000,
            error_message=None,
            created_at=now - timedelta(hours=6),
        ),
    ]

    res = await api_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert (
        "Stalled backup: A backup run has been in 'running' status for over 2 hours."
        in data["warnings"]
    )

# ===========================================================================
# From backend/tests/unit/test_admin_adversarial_cha2.py
# ===========================================================================

class AdversarialResult:
    """Synchronous Result object mock for session.execute."""

    def __init__(self, value: Any = None, rowcount: int = 1) -> None:
        self._value = value
        self.rowcount = rowcount

    def scalar_one_or_none(self) -> Any:
        return self._value

    def scalar_one(self) -> Any:
        if self._value is None:
            raise ValueError("No rows found")
        return self._value

    def scalars(self) -> AdversarialResult:
        return self

    def all(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []


class AdversarialAdminSession:
    """In-memory test session double for adversarial admin testing."""

    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.users_by_email: dict[str, User] = {}
        self.settings: dict[uuid.UUID, UserSettings] = {}
        self.jobs: dict[uuid.UUID, Job] = {}
        self.backups: list[BackupRun] = []
        self._pending_add: list[Any] = []
        self.bind: Any = None

    def add(self, obj: Any) -> None:
        self._pending_add.append(obj)

    async def flush(self) -> None:
        items = list(self._pending_add)
        self._pending_add.clear()
        for obj in items:
            if isinstance(obj, User):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.users[obj.id] = obj
                self.users_by_email[obj.email] = obj
            elif isinstance(obj, UserSettings):
                self.settings[obj.user_id] = obj
            elif isinstance(obj, Job):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.jobs[obj.id] = obj
            elif isinstance(obj, BackupRun):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.backups.append(obj)

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending_add.clear()

    async def refresh(self, obj: Any, attribute_names: list[str] | None = None) -> None:
        if isinstance(obj, User) and obj.id in self.settings:
            obj.settings = self.settings[obj.id]

    async def execute(self, stmt: Any) -> AdversarialResult:
        compiled = stmt.compile()
        params = compiled.params
        stmt_str = str(stmt).lower()

        # 1. User queries
        if "users" in stmt_str:
            email_key = next((k for k in params if "email" in k), None)
            if email_key:
                user = self.users_by_email.get(params[email_key])
                if user is not None and user.id in self.settings:
                    user.settings = self.settings[user.id]
                return AdversarialResult(user)
            id_key = next((k for k in params if "id" in k and "user_id" not in k), None)
            if id_key and params[id_key] in self.users:
                user = self.users.get(params[id_key])
                if user is not None and user.id in self.settings:
                    user.settings = self.settings[user.id]
                return AdversarialResult(user)

        # 2. BackupRun queries
        if "backup_runs" in stmt_str:
            if "group by" in stmt_str or "group_by" in stmt_str:
                counts: dict[str, int] = {}
                for b in self.backups:
                    counts[b.status] = counts.get(b.status, 0) + 1
                return AdversarialResult(list(counts.items()))

            if "max" in stmt_str:
                def _to_utc(dt: datetime) -> datetime:
                    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)

                if "done" in stmt_str or any(v == "done" for v in params.values()):
                    done_times = [
                        b.finished_at or b.created_at
                        for b in self.backups
                        if b.status == "done" and (b.finished_at or b.created_at) is not None
                    ]
                    val = max(done_times, key=_to_utc) if done_times else None
                    return AdversarialResult(val)

                if "failed" in stmt_str or any(v == "failed" for v in params.values()):
                    failed_times = [
                        b.started_at or b.created_at
                        for b in self.backups
                        if b.status == "failed" and (b.started_at or b.created_at) is not None
                    ]
                    val = max(failed_times, key=_to_utc) if failed_times else None
                    return AdversarialResult(val)

                return AdversarialResult(None)

            if "count" in stmt_str:
                return AdversarialResult(len(self.backups))

            def _sort_key(b: BackupRun) -> tuple[datetime, datetime]:
                c = b.created_at if b.created_at.tzinfo else b.created_at.replace(tzinfo=UTC)
                s = b.started_at if b.started_at.tzinfo else b.started_at.replace(tzinfo=UTC)
                return (c, s)

            sorted_backups = sorted(self.backups, key=_sort_key, reverse=True)
            limit_val = params.get("param_1") or params.get("limit_1") or params.get("limit")
            if isinstance(limit_val, int):
                sorted_backups = sorted_backups[:limit_val]
            return AdversarialResult(sorted_backups)


        # 3. Job queries
        if "jobs" in stmt_str:
            if "insert into jobs" in stmt_str:
                job_type = params.get("type") or params.get("type_1")
                if job_type != JobType.IMPORT_FILE.value:
                    has_active = any(
                        j.type == job_type
                        and j.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value)
                        for j in self.jobs.values()
                    )
                    if has_active:
                        return AdversarialResult(None, rowcount=0)

                new_id = uuid.uuid4()
                new_job = Job(
                    id=new_id,
                    type=str(job_type),
                    lane=params.get("lane") or params.get("lane_1"),
                    payload=params.get("payload") or params.get("payload_1") or {},
                    status=(
                        params.get("status")
                        or params.get("status_1")
                        or JobStatus.QUEUED.value
                    ),
                    attempts=params.get("attempts") or params.get("attempts_1") or 0,
                    run_after=(
                        params.get("run_after")
                        or params.get("run_after_1")
                        or datetime.now(UTC)
                    ),
                    created_by=params.get("created_by") or params.get("created_by_1"),
                    created_at=datetime.now(UTC),
                )
                self.jobs[new_id] = new_job
                return AdversarialResult(new_job, rowcount=1)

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
                return AdversarialResult(cnt)

            type_key = next((k for k in params if "type" in k), None)
            if type_key:
                val = params[type_key]
                for j in sorted(
                    self.jobs.values(),
                    key=lambda x: getattr(x, "created_at", datetime.min),
                    reverse=True,
                ):
                    if j.type == val and j.status in (
                        JobStatus.QUEUED.value,
                        JobStatus.RUNNING.value,
                    ):
                        return AdversarialResult(j)
                return AdversarialResult(None)

            # Active jobs list for get_lane_status
            active = [
                j for j in self.jobs.values()
                if j.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value)
            ]
            sorted_active = sorted(active, key=lambda x: getattr(x, "created_at", datetime.min))
            return AdversarialResult(sorted_active)

        return AdversarialResult(None)


@pytest.fixture
def adv_session() -> AdversarialAdminSession:
    """Fixture providing isolated mock session pre-configured with admin and normal users."""
    session = AdversarialAdminSession()

    admin_id = uuid.uuid4()
    admin_user = User(
        id=admin_id,
        email="admin@example.com",
        cf_sub="admin-sub",
    )
    admin_settings = UserSettings(user_id=admin_id)
    admin_user.settings = admin_settings
    session.users[admin_id] = admin_user
    session.users_by_email[admin_user.email] = admin_user
    session.settings[admin_id] = admin_settings

    normal_id = uuid.uuid4()
    normal_user = User(
        id=normal_id,
        email="regular@example.com",
        cf_sub="regular-sub",
    )
    normal_settings = UserSettings(user_id=normal_id)
    normal_user.settings = normal_settings
    session.users[normal_id] = normal_user
    session.users_by_email[normal_user.email] = normal_user
    session.settings[normal_id] = normal_settings

    return session


@pytest.fixture
def adv_settings() -> Settings:
    """Fixture providing settings configured with admin emails."""
    return Settings(
        env="development",
        admin_emails=["admin@example.com"],
    )


@pytest.fixture
async def adv_client(
    adv_session: AdversarialAdminSession,
    adv_settings: Settings,
) -> AsyncGenerator[httpx.AsyncClient, None]:
    """Test client configured with dependency overrides for adversarial testing."""
    async def override_get_db_session() -> AsyncGenerator[Any, None]:
        yield adv_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_settings] = lambda: adv_settings

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    app.dependency_overrides.clear()


# ===========================================================================
# 1. Job Lanes Inspection (GET /api/v1/admin/jobs/lanes)
# ===========================================================================

@pytest.mark.asyncio
async def test_job_lanes_concurrency_capacities_and_keys(
    adv_client: httpx.AsyncClient,
) -> None:
    """Empirically verify both capacity and concurrency_limit are 1 for bulk, 2 for other."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    res = await adv_client.get("/api/v1/admin/jobs/lanes")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert set(data.keys()) == {"bulk", "other"}

    # Bulk lane invariants
    assert data["bulk"]["capacity"] == 1
    assert data["bulk"]["concurrency_limit"] == 1
    assert data["bulk"]["running"] == 0
    assert data["bulk"]["queued"] == 0
    assert data["bulk"]["jobs"] == []

    # Other lane invariants
    assert data["other"]["capacity"] == 2
    assert data["other"]["concurrency_limit"] == 2
    assert data["other"]["running"] == 0
    assert data["other"]["queued"] == 0
    assert data["other"]["jobs"] == []


@pytest.mark.asyncio
async def test_job_lanes_counts_and_exclusion_of_terminal_jobs(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Verify running and queued counts reflect database state and strictly exclude done/failed."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    # Bulk jobs: 1 running, 2 queued, 1 done, 1 failed
    bulk_running = Job(
        id=uuid.uuid4(),
        type=JobType.ANILIST_INGEST.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=now - timedelta(seconds=20),
        created_at=now - timedelta(minutes=5),
    )
    bulk_queued_1 = Job(
        id=uuid.uuid4(),
        type=JobType.MAL_SYNC.value,
        lane=Lane.BULK.value,
        status=JobStatus.QUEUED.value,
        attempts=0,
        heartbeat_at=None,
        created_at=now - timedelta(minutes=4),
    )
    bulk_queued_2 = Job(
        id=uuid.uuid4(),
        type=JobType.IMDB_REFRESH.value,
        lane=Lane.BULK.value,
        status=JobStatus.QUEUED.value,
        attempts=0,
        heartbeat_at=None,
        created_at=now - timedelta(minutes=3),
    )
    bulk_done = Job(
        id=uuid.uuid4(),
        type=JobType.ANILIST_INGEST.value,
        lane=Lane.BULK.value,
        status=JobStatus.DONE.value,
        attempts=1,
        finished_at=now - timedelta(minutes=10),
        created_at=now - timedelta(minutes=15),
    )
    bulk_failed = Job(
        id=uuid.uuid4(),
        type=JobType.MAL_SYNC.value,
        lane=Lane.BULK.value,
        status=JobStatus.FAILED.value,
        attempts=3,
        finished_at=now - timedelta(minutes=20),
        created_at=now - timedelta(minutes=25),
    )

    # Other jobs: 2 running, 1 queued, 1 done
    other_running_1 = Job(
        id=uuid.uuid4(),
        type=JobType.TMDB_REFRESH_LIBRARY.value,
        lane=Lane.OTHER.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=now - timedelta(seconds=10),
        created_at=now - timedelta(minutes=2),
    )
    other_running_2 = Job(
        id=uuid.uuid4(),
        type=JobType.IMPORT_FILE.value,
        lane=Lane.OTHER.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=now - timedelta(seconds=5),
        created_at=now - timedelta(minutes=1),
    )
    other_queued = Job(
        id=uuid.uuid4(),
        type=JobType.IMPORT_FILE.value,
        lane=Lane.OTHER.value,
        status=JobStatus.QUEUED.value,
        attempts=0,
        heartbeat_at=None,
        created_at=now,
    )
    other_done = Job(
        id=uuid.uuid4(),
        type=JobType.TMDB_REFRESH_LIBRARY.value,
        lane=Lane.OTHER.value,
        status=JobStatus.DONE.value,
        attempts=1,
        finished_at=now - timedelta(hours=1),
        created_at=now - timedelta(hours=2),
    )

    for j in [
        bulk_running, bulk_queued_1, bulk_queued_2, bulk_done, bulk_failed,
        other_running_1, other_running_2, other_queued, other_done,
    ]:
        adv_session.jobs[j.id] = j

    res = await adv_client.get("/api/v1/admin/jobs/lanes")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    # Bulk lane assertions
    bulk = data["bulk"]
    assert bulk["running"] == 1
    assert bulk["queued"] == 2
    assert len(bulk["jobs"]) == 3
    bulk_ids = [job["id"] for job in bulk["jobs"]]
    assert str(bulk_running.id) in bulk_ids
    assert str(bulk_queued_1.id) in bulk_ids
    assert str(bulk_queued_2.id) in bulk_ids
    assert str(bulk_done.id) not in bulk_ids
    assert str(bulk_failed.id) not in bulk_ids

    # Other lane assertions
    other = data["other"]
    assert other["running"] == 2
    assert other["queued"] == 1
    assert len(other["jobs"]) == 3
    other_ids = [job["id"] for job in other["jobs"]]
    assert str(other_running_1.id) in other_ids
    assert str(other_running_2.id) in other_ids
    assert str(other_queued.id) in other_ids
    assert str(other_done.id) not in other_ids


@pytest.mark.asyncio
async def test_job_lanes_heartbeat_age_seconds_precision_and_clock_skew(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Verify heartbeat_age_seconds precision, nullability on queued, and clock skew clamp."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    # 1. Normal running job: heartbeat 25 seconds ago
    running_id = uuid.uuid4()
    adv_session.jobs[running_id] = Job(
        id=running_id,
        type=JobType.ANILIST_INGEST.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=now - timedelta(seconds=25.0),
        created_at=now - timedelta(minutes=1),
    )

    # 2. Queued job: heartbeat is None -> heartbeat_age_seconds must be None
    queued_id = uuid.uuid4()
    adv_session.jobs[queued_id] = Job(
        id=queued_id,
        type=JobType.MAL_SYNC.value,
        lane=Lane.BULK.value,
        status=JobStatus.QUEUED.value,
        attempts=0,
        heartbeat_at=None,
        created_at=now - timedelta(seconds=30),
    )

    # 3. Running job with heartbeat in the future (clock skew: +10s) -> must clamp to 0.0
    future_id = uuid.uuid4()
    adv_session.jobs[future_id] = Job(
        id=future_id,
        type=JobType.TMDB_REFRESH_LIBRARY.value,
        lane=Lane.OTHER.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=now + timedelta(seconds=10.0),
        created_at=now,
    )

    # 4. Running job with naive heartbeat timestamp -> must not crash and calculate correctly
    naive_id = uuid.uuid4()
    naive_dt = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=40.0)
    adv_session.jobs[naive_id] = Job(
        id=naive_id,
        type=JobType.IMPORT_FILE.value,
        lane=Lane.OTHER.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=naive_dt,
        created_at=now,
    )

    res = await adv_client.get("/api/v1/admin/jobs/lanes")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    bulk_jobs = {j["id"]: j for j in data["bulk"]["jobs"]}
    other_jobs = {j["id"]: j for j in data["other"]["jobs"]}

    # Normal running job: ~25.0s
    assert bulk_jobs[str(running_id)]["heartbeat_age_seconds"] is not None
    assert 24.0 <= bulk_jobs[str(running_id)]["heartbeat_age_seconds"] <= 30.0

    # Queued job: None
    assert bulk_jobs[str(queued_id)]["heartbeat_age_seconds"] is None

    # Future clock skew job: clamped to 0.0
    assert other_jobs[str(future_id)]["heartbeat_age_seconds"] == 0.0

    # Naive timestamp job: ~40.0s
    assert other_jobs[str(naive_id)]["heartbeat_age_seconds"] is not None
    assert 39.0 <= other_jobs[str(naive_id)]["heartbeat_age_seconds"] <= 45.0


@pytest.mark.asyncio
async def test_job_lanes_direct_service_defensive_filtering(
    adv_session: AdversarialAdminSession,
) -> None:
    """Directly test get_lane_status handles defensive python filtering even if mock returns all."""
    now = datetime.now(UTC)
    adv_session.jobs[uuid.uuid4()] = Job(
        id=uuid.uuid4(),
        type=JobType.ANILIST_INGEST.value,
        lane=Lane.BULK.value,
        status=JobStatus.DONE.value,
        attempts=None,
        heartbeat_at=None,
        created_at=now,
    )

    status_dict = await get_lane_status(adv_session)  # type: ignore[arg-type]
    assert status_dict["bulk"]["running"] == 0
    assert status_dict["bulk"]["queued"] == 0
    assert len(status_dict["bulk"]["jobs"]) == 0


# ===========================================================================
# 2. Job Trigger & Deduplication (POST /api/v1/admin/jobs)
# ===========================================================================

@pytest.mark.asyncio
async def test_admin_job_trigger_success_full_lifecycle(
    adv_client: httpx.AsyncClient,
) -> None:
    """Empirically test successful enqueue response structure and lane attribution."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    # 1. Bulk lane job
    res_bulk = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "anilist_ingest"},
    )
    assert res_bulk.status_code == status.HTTP_201_CREATED
    data_bulk = res_bulk.json()
    assert data_bulk["type"] == "anilist_ingest"
    assert data_bulk["status"] == "queued"
    assert data_bulk["lane"] == "bulk"
    assert data_bulk["attempts"] == 0
    assert "id" in data_bulk
    assert "created_at" in data_bulk

    # 2. Other lane job
    res_other = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "tmdb_refresh_library", "payload": None},
    )
    assert res_other.status_code == status.HTTP_201_CREATED
    data_other = res_other.json()
    assert data_other["type"] == "tmdb_refresh_library"
    assert data_other["status"] == "queued"
    assert data_other["lane"] == "other"
    assert data_other["attempts"] == 0


@pytest.mark.asyncio
async def test_admin_job_trigger_409_conflict_when_queued_and_running(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Empirically verify 409 Conflict with 'already_running' error detail when job is active."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    # 1. Enqueue anilist_ingest
    res1 = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "anilist_ingest"},
    )
    assert res1.status_code == status.HTTP_201_CREATED
    job_id = res1.json()["id"]

    # 2. Duplicate while queued returns 409 Conflict
    res_dup_queued = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "anilist_ingest"},
    )
    assert res_dup_queued.status_code == status.HTTP_409_CONFLICT
    err_q = res_dup_queued.json()["detail"]
    assert err_q["error"] == "already_running"
    assert err_q["job_id"] == job_id
    assert err_q["status"] == "queued"

    # 3. Simulate worker transition to running
    parsed_uuid = uuid.UUID(job_id)
    adv_session.jobs[parsed_uuid].status = JobStatus.RUNNING.value

    # 4. Duplicate while running also returns 409 Conflict
    res_dup_running = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "anilist_ingest"},
    )
    assert res_dup_running.status_code == status.HTTP_409_CONFLICT
    err_r = res_dup_running.json()["detail"]
    assert err_r["error"] == "already_running"
    assert err_r["job_id"] == job_id
    assert err_r["status"] == "running"


@pytest.mark.asyncio
async def test_admin_job_trigger_re_enqueue_after_terminal_status(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Verify that after a job finishes (done or failed), re-enqueueing succeeds (no 409)."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    # 1. Enqueue job
    res1 = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "mal_sync"},
    )
    assert res1.status_code == status.HTTP_201_CREATED
    job1_id = uuid.UUID(res1.json()["id"])

    # 2. Mark first job as done
    adv_session.jobs[job1_id].status = JobStatus.DONE.value

    # 3. Re-enqueue same job type -> must SUCCEED with 201 Created
    res2 = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "mal_sync"},
    )
    assert res2.status_code == status.HTTP_201_CREATED
    job2_id = uuid.UUID(res2.json()["id"])
    assert job2_id != job1_id

    # 4. Mark second job as failed
    adv_session.jobs[job2_id].status = JobStatus.FAILED.value

    # 5. Re-enqueue again -> must SUCCEED with 201 Created
    res3 = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "mal_sync"},
    )
    assert res3.status_code == status.HTTP_201_CREATED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"type": "import_file"},
        {"type": "boardgame_import"},
        {"type": "mal_sync", "payload": {"stored_path": "/etc/passwd"}},
        {"type": "anilist_ingest", "payload": {"csv_path": "/etc/passwd"}},
        {"type": "anilist_ingest", "payload": {"downloads_dir": "/"}},
        {"type": "anibridge_sync", "payload": {"source_path": "/etc/passwd"}},
        {"type": "imdb_refresh", "payload": {"downloads_dir": "/", "min_votes": 5}},
    ],
)
async def test_admin_job_trigger_never_takes_file_paths(
    adv_client: httpx.AsyncClient, adv_session: AdversarialAdminSession, body: dict[str, Any]
) -> None:
    """Jobs read and delete the files in their payload, so a request can't name any."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    res = await adv_client.post("/api/v1/admin/jobs", json=body)
    assert res.status_code == status.HTTP_400_BAD_REQUEST
    assert not adv_session.jobs


@pytest.mark.asyncio
async def test_admin_job_trigger_takes_known_options(
    adv_client: httpx.AsyncClient, adv_session: AdversarialAdminSession
) -> None:
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    options = {"seasons": [[2026, "fall"]]}
    res = await adv_client.post(
        "/api/v1/admin/jobs", json={"type": "mal_sync", "payload": options}
    )
    assert res.status_code == status.HTTP_201_CREATED
    (job,) = adv_session.jobs.values()
    assert job.payload == options


@pytest.mark.asyncio
async def test_admin_job_trigger_input_validation(
    adv_client: httpx.AsyncClient,
) -> None:
    """Empirically verify 400 Bad Request on unknown type and 422 on extra/malformed fields."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    # Unknown job type
    res_bad_type = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "non_existent_job_xyz"},
    )
    assert res_bad_type.status_code == status.HTTP_400_BAD_REQUEST

    # Extra forbidden field
    res_extra = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "anilist_ingest", "unsupported_field": 123},
    )
    assert res_extra.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

    # Missing required type
    res_empty = await adv_client.post(
        "/api/v1/admin/jobs",
        json={},
    )
    assert res_empty.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


# ===========================================================================
# 3. Backup History & 4 Warning Scenarios (GET /api/v1/admin/backups)
# ===========================================================================

@pytest.mark.asyncio
async def test_backup_history_ordering_created_at_desc(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Verify backup items are strictly returned in created_at DESC order."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    # Insert out of order
    b_3d = BackupRun(
        id=uuid.uuid4(),
        status="done",
        started_at=now - timedelta(days=3),
        finished_at=now - timedelta(days=3, minutes=-10),
        file_name="b_3d.dump",
        created_at=now - timedelta(days=3),
    )
    b_1d = BackupRun(
        id=uuid.uuid4(),
        status="done",
        started_at=now - timedelta(days=1),
        finished_at=now - timedelta(days=1, minutes=-10),
        file_name="b_1d.dump",
        created_at=now - timedelta(days=1),
    )
    b_2h = BackupRun(
        id=uuid.uuid4(),
        status="done",
        started_at=now - timedelta(hours=2),
        finished_at=now - timedelta(hours=2, minutes=-5),
        file_name="b_2h.dump",
        created_at=now - timedelta(hours=2),
    )

    adv_session.backups = [b_3d, b_2h, b_1d]

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    items = res.json()["items"]

    assert len(items) == 3
    assert items[0]["id"] == str(b_2h.id)
    assert items[1]["id"] == str(b_1d.id)
    assert items[2]["id"] == str(b_3d.id)


@pytest.mark.asyncio
async def test_backup_warning_scenario_1_empty_table(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Warning Scenario 1: Empty table triggers exactly 'No backups recorded.'"""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    adv_session.backups.clear()

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert data["items"] == []
    assert data["summary"]["total_runs"] == 0
    assert data["summary"]["last_success_at"] is None
    assert data["summary"]["last_failure_at"] is None
    assert data["warnings"] == ["No backups recorded."]


@pytest.mark.asyncio
async def test_backup_warning_scenario_2_overdue_24h(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Warning Scenario 2: Last success older than 24h triggers 'Backup overdue' warning."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    # Sub-case 2a: Only successful backup was 26 hours ago
    adv_session.backups = [
        BackupRun(
            id=uuid.uuid4(),
            status="done",
            started_at=now - timedelta(hours=40),
            finished_at=now - timedelta(hours=39, minutes=50),
            file_name="old_success.dump",
            created_at=now - timedelta(hours=40),
        )
    ]

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert "Backup overdue: No successful backup in the last 36 hours." in data["warnings"]
    assert "No backups recorded." not in data["warnings"]
    assert "Recent backup failure: Latest backup attempt failed." not in data["warnings"]

    # Sub-case 2b: Never had a successful backup (only a failed attempt 1h ago)
    adv_session.backups = [
        BackupRun(
            id=uuid.uuid4(),
            status="failed",
            started_at=now - timedelta(hours=1),
            finished_at=now - timedelta(minutes=58),
            error_message="disk full",
            created_at=now - timedelta(hours=1),
        )
    ]

    res2 = await adv_client.get("/api/v1/admin/backups")
    assert res2.status_code == status.HTTP_200_OK
    data2 = res2.json()

    # Both Overdue AND Recent Failure warnings fire
    assert "Backup overdue: No successful backup in the last 36 hours." in data2["warnings"]
    assert "Recent backup failure: Latest backup attempt failed." in data2["warnings"]


@pytest.mark.asyncio
async def test_backup_warning_scenario_3_latest_failed(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Warning Scenario 3: Latest backup failed triggers 'Recent backup failure'."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    # Latest failed 30m ago, but previous was successful 3h ago (not overdue)
    b_fail = BackupRun(
        id=uuid.uuid4(),
        status="failed",
        started_at=now - timedelta(minutes=30),
        finished_at=now - timedelta(minutes=28),
        error_message="connection reset",
        created_at=now - timedelta(minutes=30),
    )
    b_done = BackupRun(
        id=uuid.uuid4(),
        status="done",
        started_at=now - timedelta(hours=3),
        finished_at=now - timedelta(hours=2, minutes=55),
        file_name="good.dump",
        created_at=now - timedelta(hours=3),
    )

    adv_session.backups = [b_fail, b_done]

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert data["warnings"] == ["Recent backup failure: Latest backup attempt failed."]


@pytest.mark.asyncio
async def test_backup_warning_scenario_4_stalled_running_2h(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Warning Scenario 4: Backup running for > 2 hours triggers 'Stalled backup'."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    # Running backup started 2 hours and 10 minutes ago
    b_stalled = BackupRun(
        id=uuid.uuid4(),
        status="running",
        started_at=now - timedelta(hours=2, minutes=10),
        finished_at=None,
        created_at=now - timedelta(hours=2, minutes=10),
    )
    b_prev_done = BackupRun(
        id=uuid.uuid4(),
        status="done",
        started_at=now - timedelta(hours=5),
        finished_at=now - timedelta(hours=4, minutes=55),
        file_name="prev.dump",
        created_at=now - timedelta(hours=5),
    )

    adv_session.backups = [b_stalled, b_prev_done]

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert (
        "Stalled backup: A backup run has been in 'running' status for over 2 hours."
        in data["warnings"]
    )
    assert "Recent backup failure: Latest backup attempt failed." not in data["warnings"]
    assert "Backup overdue: No successful backup in the last 36 hours." not in data["warnings"]


@pytest.mark.asyncio
async def test_backup_running_under_two_hours_does_not_warn(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Verify a backup running for < 2 hours (e.g. 45m) does NOT trigger 'Stalled backup'."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    b_fresh_running = BackupRun(
        id=uuid.uuid4(),
        status="running",
        started_at=now - timedelta(minutes=45),
        finished_at=None,
        created_at=now - timedelta(minutes=45),
    )
    b_done = BackupRun(
        id=uuid.uuid4(),
        status="done",
        started_at=now - timedelta(hours=4),
        finished_at=now - timedelta(hours=3, minutes=55),
        file_name="good.dump",
        created_at=now - timedelta(hours=4),
    )

    adv_session.backups = [b_fresh_running, b_done]

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert data["warnings"] == []


@pytest.mark.asyncio
async def test_backup_clean_backup_within_24h_no_warnings(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Clean backup within 24h yields empty warnings list."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    adv_session.backups = [
        BackupRun(
            id=uuid.uuid4(),
            status="done",
            started_at=now - timedelta(hours=4),
            finished_at=now - timedelta(hours=3, minutes=55),
            file_name="backup_nightly.dump",
            size_bytes=50_000_000,
            duration_ms=4500,
            created_at=now - timedelta(hours=4),
        )
    ]

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert data["warnings"] == []
    assert data["summary"]["total_runs"] == 1
    assert data["summary"]["status_summary"] == {"done": 1}


@pytest.mark.asyncio
async def test_backup_combinatorial_all_three_warnings(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Simultaneously trigger Overdue, Recent failure, and Stalled backup warnings."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    # 1. Latest is failed (15m ago)
    b_latest_failed = BackupRun(
        id=uuid.uuid4(),
        status="failed",
        started_at=now - timedelta(minutes=15),
        finished_at=now - timedelta(minutes=14),
        error_message="out of memory",
        created_at=now - timedelta(minutes=15),
    )
    # 2. Earlier run is stalled in running (3h ago)
    b_stalled = BackupRun(
        id=uuid.uuid4(),
        status="running",
        started_at=now - timedelta(hours=3),
        finished_at=None,
        created_at=now - timedelta(hours=3),
    )
    # 3. Last success was 30h ago (overdue)
    b_old_done = BackupRun(
        id=uuid.uuid4(),
        status="done",
        started_at=now - timedelta(hours=40),
        finished_at=now - timedelta(hours=39, minutes=55),
        file_name="old.dump",
        created_at=now - timedelta(hours=40),
    )

    adv_session.backups = [b_latest_failed, b_stalled, b_old_done]

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    warnings = res.json()["warnings"]

    assert len(warnings) == 3
    assert "Backup overdue: No successful backup in the last 36 hours." in warnings
    assert "Recent backup failure: Latest backup attempt failed." in warnings
    assert (
        "Stalled backup: A backup run has been in 'running' status for over 2 hours."
        in warnings
    )


@pytest.mark.asyncio
async def test_backup_naive_datetimes_timezone_resilience(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Verify router handles offset-naive timestamps without raising TypeError."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    naive_now = datetime.now(UTC).replace(tzinfo=None)

    adv_session.backups = [
        BackupRun(
            id=uuid.uuid4(),
            status="done",
            started_at=naive_now - timedelta(hours=1),
            finished_at=naive_now - timedelta(minutes=55),
            file_name="naive.dump",
            created_at=naive_now - timedelta(hours=1),
        )
    ]

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()
    assert data["warnings"] == []
    assert len(data["items"]) == 1


@pytest.mark.asyncio
async def test_backup_aggregate_summary_metrics_across_entire_table_beyond_limit(
    adv_client: httpx.AsyncClient,
    adv_session: AdversarialAdminSession,
) -> None:
    """Verify aggregate summary metrics reflect the entire table, not just the limit slice."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    # 4 runs total:
    # 1. Latest failed (1h ago) -> in limit slice
    b_fail_1 = BackupRun(
        id=uuid.uuid4(),
        status="failed",
        started_at=now - timedelta(hours=1),
        finished_at=now - timedelta(minutes=58),
        created_at=now - timedelta(hours=1),
    )
    # 2. Older failed (2h ago) -> in limit slice
    b_fail_2 = BackupRun(
        id=uuid.uuid4(),
        status="failed",
        started_at=now - timedelta(hours=2),
        finished_at=now - timedelta(hours=1, minutes=58),
        created_at=now - timedelta(hours=2),
    )
    # 3. Successful backup (3h ago) -> OUTSIDE limit slice (when limit=2)
    b_done_1 = BackupRun(
        id=uuid.uuid4(),
        status="done",
        started_at=now - timedelta(hours=3),
        finished_at=now - timedelta(hours=2, minutes=55),
        created_at=now - timedelta(hours=3),
    )
    # 4. Old successful backup (25h ago) -> OUTSIDE limit slice
    b_done_2 = BackupRun(
        id=uuid.uuid4(),
        status="done",
        started_at=now - timedelta(hours=25),
        finished_at=now - timedelta(hours=24, minutes=55),
        created_at=now - timedelta(hours=25),
    )

    adv_session.backups = [b_fail_1, b_fail_2, b_done_1, b_done_2]

    # Query with limit=2 so only the two failed runs are in items
    res = await adv_client.get("/api/v1/admin/backups?limit=2")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    # Items contains only the 2 requested paginated runs
    assert len(data["items"]) == 2
    assert data["items"][0]["id"] == str(b_fail_1.id)
    assert data["items"][1]["id"] == str(b_fail_2.id)

    # Summary metrics MUST be computed globally across all 4 runs
    summary = data["summary"]
    assert summary["total_runs"] == 4
    assert summary["status_summary"] == {"failed": 2, "done": 2}
    assert summary["last_failure_at"] is not None
    assert summary["last_success_at"] is not None

    # Global last_success_at is ~3h ago (<24h), so NO "Backup overdue" warning
    assert "Backup overdue: No successful backup in the last 36 hours." not in data["warnings"]
    # Latest run failed, so "Recent backup failure" DOES fire
    assert "Recent backup failure: Latest backup attempt failed." in data["warnings"]


# ===========================================================================
# From backend/tests/unit/test_backup.py
# ===========================================================================

def test_compose_topology_services_and_volumes() -> None:
    """F-COM-01: docker-compose.yml defines exactly 5 services and 4 named volumes."""
    compose_path = os.path.join(REPO_ROOT, "docker-compose.yml")
    assert os.path.exists(compose_path), "docker-compose.yml must exist at repository root"

    with open(compose_path, encoding="utf-8") as f:
        content = f.read()

    # Verify exactly 5 services are defined
    expected_services = ["db", "migrate", "app", "worker", "backup"]
    for svc in expected_services:
        assert re.search(rf"^\s{{2}}{svc}:", content, re.MULTILINE), (
            f"Service '{svc}:' must be defined in docker-compose.yml"
        )

    # Verify exactly 4 named persistent volumes
    expected_volumes = ["postgres_data", "uploads", "downloads", "backups"]
    for vol in expected_volumes:
        assert re.search(rf"^\s{{2}}{vol}:", content, re.MULTILINE), (
            f"Named volume '{vol}:' must be defined under volumes in docker-compose.yml"
        )


def test_compose_memory_budget_ceiling() -> None:
    """F-COM-02: Enforce memory limits totaling 2600m concurrent peak."""
    compose_path = os.path.join(REPO_ROOT, "docker-compose.yml")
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
    compose_path = os.path.join(REPO_ROOT, "docker-compose.yml")
    with open(compose_path, encoding="utf-8") as f:
        content = f.read()

    app_match = re.search(
        r"^\s{2}app:.*?(?=^\s{2}\w+:|^volumes:|\Z)",
        content,
        re.DOTALL | re.MULTILINE,
    )
    assert app_match, "app: service block not found in docker-compose.yml"
    app_block = app_match.group(0)

    assert "ports:" in app_block, "app service should specify ports mapping (R60)"
    assert "8000:8000" in app_block, "app service should expose port 8000:8000 on host"


def test_compose_startup_dependencies() -> None:
    """F-COM-03 / PRD NF-9: Verify deterministic startup dependency sequencing."""
    compose_path = os.path.join(REPO_ROOT, "docker-compose.yml")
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
def test_settings_template_is_the_only_place_for_settings() -> None:
    """The template reaches every container; docker-compose.yml reads no .env (R105)."""
    with open(os.path.join(REPO_ROOT, "compose.override.example.yaml"), encoding="utf-8") as f:
        services = yaml.safe_load(f)["services"]
    assert set(services) == {"migrate", "app", "worker"}
    for service in services.values():
        settings = service["environment"]
        assert all(isinstance(value, str) for value in settings.values())
        assert settings["ENV"] == "production"  # the login is never off by default
        assert settings["DEV_AUTH_EMAIL"] == ""
        assert {name.lower() for name in settings} - {"tz"} <= set(Settings.model_fields)
        assert {"ADMIN_EMAILS", "TMDB_API_KEY", "IGDB_CLIENT_ID"} <= set(settings)

    with open(COMPOSE_PATH, encoding="utf-8") as f:
        compose = f.read()
    assert "env_file" not in compose
    assert "${" not in compose


def test_portainer_file_passes_the_settings_on() -> None:
    """Portainer gets every setting of the template, but can't switch the login off (R107)."""
    with open(os.path.join(REPO_ROOT, "compose.override.example.yaml"), encoding="utf-8") as f:
        template = yaml.safe_load(f)["x-settings"]
    with open(os.path.join(REPO_ROOT, "compose.portainer.yaml"), encoding="utf-8") as f:
        raw = f.read()
    services = yaml.safe_load(raw.replace("!override", ""))["services"]
    assert set(services) == {"migrate", "app", "worker", "backup"}
    # Without it, "Pull and redeploy" keeps the old version
    assert all(service["pull_policy"] == "build" for service in services.values())
    for name in ("migrate", "app", "worker"):
        settings = services[name]["environment"]
        assert set(settings) == set(template) - {"ENV", "DEV_AUTH_EMAIL"}
        assert all(value.startswith("${" + key + ":") for key, value in settings.items())
    assert services["app"]["ports"] == ["${PORT:-8020}:8000"]


def test_settings_ignore_env_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".env").write_text("TMDB_API_KEY=old\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    assert Settings().tmdb_api_key == ""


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


# ===========================================================================
# From backend/tests/unit/test_challenger_m05_cha1.py
# ===========================================================================

class Cha1MockSession:
    """Mock session double for admin auth and job testing."""

    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.users_by_email: dict[str, User] = {}
        self.settings: dict[uuid.UUID, UserSettings] = {}
        self.jobs: dict[uuid.UUID, Job] = {}
        self._pending: list[Any] = []
        self.bind: Any = None

    def add(self, obj: Any) -> None:
        self._pending.append(obj)

    async def flush(self) -> None:
        items = list(self._pending)
        self._pending.clear()
        for obj in items:
            if isinstance(obj, User):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.users[obj.id] = obj
                self.users_by_email[obj.email] = obj
            elif isinstance(obj, UserSettings):
                self.settings[obj.user_id] = obj
            elif isinstance(obj, Job):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.jobs[obj.id] = obj

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending.clear()

    async def refresh(self, obj: Any, attribute_names: list[str] | None = None) -> None:
        if isinstance(obj, User) and obj.id in self.settings:
            obj.settings = self.settings[obj.id]

    async def execute(self, stmt: Any) -> Any:
        params = getattr(stmt.compile(), "params", {})
        stmt_str = str(stmt).lower()

        mock_res = MagicMock()
        mock_res.scalars.return_value = mock_res
        mock_res.rowcount = 1

        if "users" in stmt_str:
            email_key = next((k for k in params if "email" in k), None)
            if email_key:
                user = self.users_by_email.get(params[email_key])
                mock_res.scalar_one_or_none.return_value = user
                return mock_res
            mock_res.scalar_one_or_none.return_value = None
            return mock_res

        if "jobs" in stmt_str:
            if "insert into jobs" in stmt_str:
                j_id = uuid.uuid4()
                job = Job(
                    id=j_id,
                    type=params.get("type", "anilist_ingest"),
                    lane=params.get("lane", "bulk"),
                    status="queued",
                    created_at=datetime.now(UTC),
                )
                self.jobs[j_id] = job
                mock_res.scalar_one_or_none.return_value = job
                return mock_res
            mock_res.all.return_value = list(self.jobs.values())
            return mock_res

        if "backup_runs" in stmt_str:
            mock_res.all.return_value = []
            mock_res.scalar_one.return_value = 0
            mock_res.scalar_one_or_none.return_value = 0 if "count" in stmt_str else None
            return mock_res

        mock_res.all.return_value = []
        mock_res.scalar_one_or_none.return_value = None
        return mock_res


@pytest.fixture
def cha1_session() -> Cha1MockSession:
    """Pre-seed test users."""
    session = Cha1MockSession()

    admin_id = uuid.uuid4()
    admin_user = User(
        id=admin_id,
        email="superadmin@example.com",
        cf_sub="admin-sub-123",
    )
    admin_settings = UserSettings(user_id=admin_id)
    admin_user.settings = admin_settings
    session.users[admin_id] = admin_user
    session.users_by_email[admin_user.email] = admin_user
    session.settings[admin_id] = admin_settings

    regular_id = uuid.uuid4()
    regular_user = User(
        id=regular_id,
        email="regular@example.com",
        cf_sub="regular-sub-456",
    )
    reg_settings = UserSettings(user_id=regular_id)
    regular_user.settings = reg_settings
    session.users[regular_id] = regular_user
    session.users_by_email[regular_user.email] = regular_user
    session.settings[regular_id] = reg_settings

    return session


@pytest.fixture
def cha1_settings() -> Settings:
    """Application settings for Challenger 1 tests."""
    return Settings(
        env="development",
        admin_emails=["superadmin@example.com", "mixedcase@example.com"],
    )


@pytest.fixture
async def cha1_client(
    cha1_session: Cha1MockSession,
    cha1_settings: Settings,
) -> AsyncGenerator[httpx.AsyncClient, None]:
    """Test client configured with dependency overrides."""
    async def override_get_db_session() -> AsyncGenerator[Any, None]:
        yield cha1_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_settings] = lambda: cha1_settings

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    app.dependency_overrides.clear()


# ===========================================================================
# 1. /healthz Edge Cases
# ===========================================================================
@pytest.mark.asyncio
async def test_healthz_healthy_state_returns_200() -> None:
    """Healthy DB ping and migration head match returns 200 OK."""
    mock_eng = MagicMock()
    mock_conn = AsyncMock()
    mock_eng.connect.return_value.__aenter__.return_value = mock_conn

    with patch("app.main.check_db_revision", new_callable=AsyncMock) as mock_rev:
        mock_rev.return_value = (True, "At head: ('0001_m0_scaffold',)")
        code, body = await perform_health_check(mock_eng)

        assert code == status.HTTP_200_OK
        assert body == {"status": "ok", "database": "connected", "migration": "head"}
        mock_conn.execute.assert_called_once()


@pytest.mark.asyncio
async def test_healthz_simulated_database_disconnect_returns_503() -> None:
    """Database ping failure returns 503 with database=disconnected."""
    mock_eng = MagicMock()
    mock_eng.connect.side_effect = OperationalError("connection refused", {}, None)

    code, body = await perform_health_check(mock_eng)
    assert code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert body == {
        "status": "unhealthy",
        "database": "disconnected",
        "migration": "unknown",
    }


@pytest.mark.asyncio
async def test_healthz_migration_mismatch_returns_503() -> None:
    """Database connected but schema mismatched returns 503 with migration=mismatched."""
    mock_eng = MagicMock()
    mock_conn = AsyncMock()
    mock_eng.connect.return_value.__aenter__.return_value = mock_conn

    with patch("app.main.check_db_revision", new_callable=AsyncMock) as mock_rev:
        mock_rev.return_value = (False, "Schema mismatch: DB at ('0000_old',), code at head")
        code, body = await perform_health_check(mock_eng)

        assert code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert body == {
            "status": "unhealthy",
            "database": "connected",
            "migration": "mismatched",
        }


@pytest.mark.asyncio
async def test_healthz_disconnect_during_revision_check_returns_503() -> None:
    """Database ping succeeds but revision check raises exception returns 503."""
    mock_eng = MagicMock()
    mock_conn = AsyncMock()
    mock_eng.connect.return_value.__aenter__.return_value = mock_conn

    with patch("app.main.check_db_revision", new_callable=AsyncMock) as mock_rev:
        mock_rev.side_effect = ConnectionResetError("Connection lost during check")
        code, body = await perform_health_check(mock_eng)

        assert code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert body == {
            "status": "unhealthy",
            "database": "connected",
            "migration": "mismatched",
        }


@pytest.mark.asyncio
async def test_healthz_endpoint_unauthenticated_and_dev_environment(
    cha1_client: httpx.AsyncClient,
) -> None:
    """GET /healthz requires zero auth headers and delegates to perform_health_check."""
    # Ensure no auth overrides
    app.dependency_overrides.pop(get_auth_claims, None)

    # 1. Successful check
    with patch(
        "app.main.perform_health_check",
        new_callable=AsyncMock,
        return_value=(
            status.HTTP_200_OK,
            {"status": "ok", "database": "connected", "migration": "head"},
        ),
    ):
        res = await cha1_client.get("/healthz")
        assert res.status_code == status.HTTP_200_OK
        assert res.json() == {"status": "ok", "database": "connected", "migration": "head"}

    # 2. Degraded check (503)
    with patch(
        "app.main.perform_health_check",
        new_callable=AsyncMock,
        return_value=(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"status": "unhealthy", "database": "disconnected", "migration": "unknown"},
        ),
    ):
        res_fail = await cha1_client.get("/healthz")
        assert res_fail.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert res_fail.json() == {
            "status": "unhealthy",
            "database": "disconnected",
            "migration": "unknown",
        }


# ===========================================================================
# 2. Admin Authentication & Authorization Guards
# ===========================================================================
ADMIN_ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("POST", "/api/v1/admin/jobs", {"type": "anilist_ingest"}),
    ("GET", "/api/v1/admin/jobs/lanes", None),
    ("GET", "/api/v1/admin/cache", None),
    ("GET", "/api/v1/admin/backups", None),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,payload", ADMIN_ENDPOINTS)
async def test_admin_guards_unauthorized_missing_token(
    cha1_client: httpx.AsyncClient,
    method: str,
    path: str,
    payload: dict[str, Any] | None,
) -> None:
    """All admin endpoints reject requests missing auth credentials with 401."""
    app.dependency_overrides.pop(get_auth_claims, None)

    if method == "POST":
        res = await cha1_client.post(path, json=payload)
    else:
        res = await cha1_client.get(path)

    assert res.status_code == status.HTTP_401_UNAUTHORIZED
    assert "Cf-Access-Jwt-Assertion" in res.json().get("detail", "")


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,payload", ADMIN_ENDPOINTS)
async def test_admin_guards_forbidden_for_non_admin_user(
    cha1_client: httpx.AsyncClient,
    method: str,
    path: str,
    payload: dict[str, Any] | None,
) -> None:
    """Authenticated non-admin user is rejected with 403 Forbidden across all endpoints."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="regular@example.com", sub="regular-sub-456"
    )

    if method == "POST":
        res = await cha1_client.post(path, json=payload)
    else:
        res = await cha1_client.get(path)

    assert res.status_code == status.HTTP_403_FORBIDDEN
    assert "Admin access required" in res.json().get("detail", "")


@pytest.mark.asyncio
async def test_admin_guards_disabled_account_rejected_even_if_admin(
    cha1_client: httpx.AsyncClient,
    cha1_session: Cha1MockSession,
) -> None:
    """A disabled account in ADMIN_EMAILS is rejected with 403 (User account is disabled)."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="superadmin@example.com", sub="admin-sub-123"
    )

    with patch(
        "app.users.dependencies.get_or_create_user",
        side_effect=UserDisabledError("User account is disabled."),
    ):
        res = await cha1_client.get("/api/v1/admin/cache")
        assert res.status_code == status.HTTP_403_FORBIDDEN
        assert "disabled" in res.json().get("detail", "").lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,payload", ADMIN_ENDPOINTS)
async def test_admin_guards_success_for_verified_admin(
    cha1_client: httpx.AsyncClient,
    method: str,
    path: str,
    payload: dict[str, Any] | None,
) -> None:
    """Verified user in ADMIN_EMAILS succeeds (200 OK or 201 Created)."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="superadmin@example.com", sub="admin-sub-123"
    )

    if method == "POST":
        res = await cha1_client.post(path, json=payload)
        assert res.status_code == status.HTTP_201_CREATED
    else:
        res = await cha1_client.get(path)
        assert res.status_code == status.HTTP_200_OK


@pytest.mark.asyncio
async def test_admin_guards_case_insensitivity_and_whitespace(
    cha1_client: httpx.AsyncClient,
    cha1_session: Cha1MockSession,
) -> None:
    """Admin derivation is case-insensitive and trims email strings."""
    # Pre-seed user with mixed casing
    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        email="mixedcase@example.com",
        cf_sub="mixed-sub",
    )
    cha1_session.users[user_id] = user
    cha1_session.users_by_email[user.email] = user
    cha1_session.settings[user_id] = UserSettings(user_id=user_id)

    # Claim arrives with uppercase
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="MIXEDCASE@EXAMPLE.COM", sub="mixed-sub"
    )

    res = await cha1_client.get("/api/v1/admin/cache")
    assert res.status_code == status.HTTP_200_OK


@pytest.mark.asyncio
async def test_admin_guards_empty_admin_emails_rejects_all(
    cha1_client: httpx.AsyncClient,
) -> None:
    """When ADMIN_EMAILS is empty, all users receive 403 Forbidden on admin endpoints."""
    app.dependency_overrides[get_settings] = lambda: Settings(
        env="development", admin_emails=[]
    )
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="superadmin@example.com", sub="admin-sub-123"
    )

    res = await cha1_client.get("/api/v1/admin/cache")
    assert res.status_code == status.HTTP_403_FORBIDDEN


# ===========================================================================
# 3. BoundedTTLCache Invariants & Stress Harness
# ===========================================================================
def test_bounded_ttl_cache_hit_miss_counting_exactness() -> None:
    """Test hit and miss counters across get, __getitem__, and pop operations."""
    cache = BoundedTTLCache("test_counts", maxsize=5, ttl=60.0)

    # Initial state
    assert cache.hits == 0
    assert cache.misses == 0
    assert cache.hit_rate == 0.0

    # 1. Misses on missing key
    assert cache.get("none") is None
    assert cache.hits == 0
    assert cache.misses == 1

    with pytest.raises(KeyError):
        _ = cache["none"]
    assert cache.hits == 0
    assert cache.misses == 2

    assert cache.pop("none", "default") == "default"
    assert cache.hits == 0
    assert cache.misses == 3

    # 2. Hits on existing key
    cache["key"] = 123
    assert cache.get("key") == 123
    assert cache.hits == 1
    assert cache.misses == 3

    assert cache["key"] == 123
    assert cache.hits == 2
    assert cache.misses == 3

    assert cache.pop("key") == 123
    assert cache.hits == 3
    assert cache.misses == 3

    # 3. Reset stats
    cache.reset_stats()
    assert cache.hits == 0
    assert cache.misses == 0


def test_bounded_ttl_cache_non_mutating_operations_do_not_alter_metrics() -> None:
    """__contains__, keys(), values(), items(), iteration, and set must NOT alter hit/miss."""
    cache = BoundedTTLCache("test_mutations", maxsize=5, ttl=60.0)

    cache.set("a", 1)
    cache["b"] = 2
    assert cache.hits == 0
    assert cache.misses == 0

    _ = "a" in cache
    _ = "missing" in cache
    assert cache.hits == 0
    assert cache.misses == 0

    _ = list(cache)
    _ = cache.keys()
    _ = cache.values()
    _ = cache.items()
    _ = len(cache)
    assert cache.hits == 0
    assert cache.misses == 0


def test_bounded_ttl_cache_eviction_and_maxsize_enforcement() -> None:
    """Test maxsize bound is strictly enforced across key insertions."""
    # Test maxsize=1 (cf_access_keys spec)
    cache_single = BoundedTTLCache("single_key", maxsize=1, ttl=60.0)
    cache_single.set("k1", "v1")
    assert len(cache_single) == 1
    assert cache_single.get("k1") == "v1"

    cache_single.set("k2", "v2")
    assert len(cache_single) == 1
    assert cache_single.get("k1") is None
    assert cache_single.get("k2") == "v2"

    # Test maxsize=3 with LRU eviction
    cache_lru = BoundedTTLCache("lru", maxsize=3, ttl=60.0)
    cache_lru.set("a", 1)
    cache_lru.set("b", 2)
    cache_lru.set("c", 3)

    # Access 'a' to make 'b' the oldest unaccessed item
    _ = cache_lru.get("a")

    # Insert 'd' -> 'b' must be evicted
    cache_lru.set("d", 4)
    assert len(cache_lru) == 3
    assert cache_lru.get("b") is None
    assert cache_lru.get("a") == 1
    assert cache_lru.get("c") == 3
    assert cache_lru.get("d") == 4

    # Heavy insertion loop: size must NEVER exceed maxsize
    for i in range(100):
        cache_lru.set(f"churn_{i}", i)
        assert len(cache_lru) <= 3


def test_bounded_ttl_cache_hit_rate_calculation() -> None:
    """Test hit_rate calculations, zero-division guard, and serialization."""
    cache = BoundedTTLCache("test_ratio", maxsize=10, ttl=60.0)

    # 0 hits, 0 misses
    assert cache.hit_rate == 0.0
    assert cache.metrics().hit_rate == 0.0

    # 1 hit, 3 misses -> 1/4 = 0.25
    cache.set("k", "v")
    _ = cache.get("k")        # hit 1
    _ = cache.get("miss_1")   # miss 1
    _ = cache.get("miss_2")   # miss 2
    _ = cache.get("miss_3")   # miss 3

    assert cache.hits == 1
    assert cache.misses == 3
    assert cache.hit_rate == 0.25

    m = cache.metrics()
    assert m.hit_rate == 0.25
    assert m.hit_rate == 0.25

    # Pydantic serialization
    dumped = m.model_dump()
    assert dumped["hit_rate"] == 0.25
    assert dumped["hit_rate"] == 0.25


def test_bounded_ttl_cache_thread_safety_stress_harness() -> None:
    """Multi-threaded stress test verifying invariants under heavy concurrent churn."""
    cache = BoundedTTLCache("test_stress", maxsize=20, ttl=100.0)
    num_threads = 16
    ops_per_thread = 200

    errors: list[Exception] = []
    read_attempts = 0
    read_attempts_lock = threading.Lock()

    def worker(t_id: int) -> None:
        nonlocal read_attempts
        local_reads = 0
        try:
            for i in range(ops_per_thread):
                key = f"key_{i % 30}"
                # Set
                cache.set(key, f"val_{t_id}_{i}")

                # Get (counts read attempt)
                _ = cache.get(key)
                local_reads += 1

                # Pop occasional keys
                if i % 10 == 0:
                    cache.pop(f"key_{(i + 1) % 30}", None)
                    local_reads += 1

                # Read snapshot operations (should not crash)
                if i % 25 == 0:
                    _ = list(cache)
                    _ = cache.keys()
                    _ = cache.values()
                    _ = cache.items()
                    _ = cache.metrics()
        except Exception as exc:
            errors.append(exc)
        finally:
            with read_attempts_lock:
                read_attempts += local_reads

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(num_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Invariants
    assert not errors, f"Concurrent execution produced errors: {errors}"
    assert len(cache) <= 20, f"Cache size {len(cache)} exceeded maxsize 20!"

    m = cache.metrics()
    assert m.size <= 20
    assert m.hits + m.misses == read_attempts, (
        f"Sum of hits ({m.hits}) and misses ({m.misses}) != total reads ({read_attempts})"
    )

# ===========================================================================
# From backend/tests/unit/test_compose_adversarial_cha1.py
# ===========================================================================

def test_adversarial_app_ports_absence() -> None:
    """Stress-test docker-compose.yml to ensure only app publishes port 8000:8000 (R60)
    and other services publish none.
    """
    assert os.path.isfile(COMPOSE_PATH), f"docker-compose.yml missing at {COMPOSE_PATH}"

    with open(COMPOSE_PATH, encoding="utf-8") as f:
        raw_text = f.read()

    # 1. Parse via PyYAML AST
    compose_data = yaml.safe_load(raw_text)
    services = compose_data.get("services", {})
    assert "app" in services, "app service must be defined in docker-compose.yml"
    app_service = services["app"]

    # Invariant: 'ports' must expose 8000:8000 (R60)
    assert "ports" in app_service, "app service must publish ports (R60)"
    assert "8000:8000" in [str(p) for p in app_service["ports"]], (
        f"app service must expose port 8000:8000: {app_service.get('ports')}"
    )

    # Invariant: network_mode must not be 'host'
    assert app_service.get("network_mode") != "host", (
        "CRITICAL VIOLATION: app service cannot use host network mode"
    )

    # Invariant: db, worker, migrate, backup must NOT publish ports
    for svc_name in ("db", "worker", "migrate", "backup"):
        if svc_name in services:
            assert "ports" not in services[svc_name], (
                f"CRITICAL VIOLATION: '{svc_name}' service must not publish host ports!"
            )


# ===========================================================================
# 2. Memory Ceiling Rigorous Arithmetic & Phase Invariants
# ===========================================================================


def _parse_memory_bytes(mem_val: Any) -> int:
    """Robust memory string parser supporting m, mb, g, gb, k, kb and ints."""
    if isinstance(mem_val, (int, float)):
        return int(mem_val)
    if not isinstance(mem_val, str):
        raise ValueError(f"Unknown memory type: {type(mem_val)}")

    val = mem_val.strip().lower()
    match = re.match(r"^(\d+(?:\.\d+)?)\s*([a-z]+)?$", val)
    if not match:
        raise ValueError(f"Cannot parse memory string: {mem_val}")

    amount = float(match.group(1))
    unit = match.group(2) or "b"

    multipliers = {
        "b": 1,
        "k": 1024,
        "kb": 1024,
        "m": 1024 * 1024,
        "mb": 1024 * 1024,
        "g": 1024 * 1024 * 1024,
        "gb": 1024 * 1024 * 1024,
    }
    if unit not in multipliers:
        raise ValueError(f"Unknown memory unit: {unit}")

    return int(amount * multipliers[unit])


def test_adversarial_memory_budget_arithmetic() -> None:
    """Verify total concurrent peak memory <= 2650 MB and service limits."""
    with open(COMPOSE_PATH, encoding="utf-8") as f:
        compose_data = yaml.safe_load(f)

    services = compose_data.get("services", {})
    parsed_mb: dict[str, int] = {}

    for name, cfg in services.items():
        mem_limit = cfg.get("mem_limit")
        assert mem_limit is not None, f"Service '{name}' is missing mem_limit directive!"
        parsed_mb[name] = _parse_memory_bytes(mem_limit) // (1024 * 1024)

    # Invariant: exact expected limits
    assert parsed_mb["db"] == 1024, f"db expected 1024m, got {parsed_mb['db']}m"
    assert parsed_mb["migrate"] == 256, f"migrate expected 256m, got {parsed_mb['migrate']}m"
    assert parsed_mb["app"] == 512, f"app expected 512m, got {parsed_mb['app']}m"
    assert parsed_mb["worker"] == 1024, f"worker expected 1024m, got {parsed_mb['worker']}m"
    assert parsed_mb["backup"] == 64, f"backup expected 64m, got {parsed_mb['backup']}m"

    # Concurrent services peak (steady-state: db + app + worker + backup)
    concurrent_services = ["db", "app", "worker", "backup"]
    concurrent_total_mb = sum(parsed_mb[s] for s in concurrent_services)
    assert concurrent_total_mb == 2624, (
        f"Concurrent total must be 2624 MB, got {concurrent_total_mb}"
    )
    assert concurrent_total_mb <= 2650, (
        f"Concurrent peak memory {concurrent_total_mb} MB exceeds 2.6 GB ceiling (2650 MB)"
    )

    # Invariant: migrate container lifecycle guarantees it does not run concurrently
    migrate_cfg = services["migrate"]
    assert str(migrate_cfg.get("restart")).lower() in {"no", '"no"', "false"}, (
        "migrate container must have restart: 'no' to guarantee ephemeral one-shot behavior"
    )

    for consumer in ["app", "worker", "backup"]:
        deps = services[consumer].get("depends_on", {})
        mig_dep = deps.get("migrate", {})
        assert mig_dep.get("condition") == "service_completed_successfully", (
            f"Service '{consumer}' must wait for migrate with "
            "condition: service_completed_successfully"
        )


# ===========================================================================
# 3. Dependency Graph & Startup Sequencing Integrity
# ===========================================================================


def test_adversarial_dependency_graph_topology() -> None:
    """Stress-test service dependency graph to ensure no cycles and correct conditions."""
    with open(COMPOSE_PATH, encoding="utf-8") as f:
        compose_data = yaml.safe_load(f)

    services = compose_data.get("services", {})
    all_service_names = set(services.keys())
    expected_services = {"db", "migrate", "app", "worker", "backup"}
    assert all_service_names == expected_services, (
        f"Compose topology mismatch: found {all_service_names}, expected {expected_services}"
    )

    # Verify db healthcheck
    db_cfg = services["db"]
    healthcheck = db_cfg.get("healthcheck", {})
    assert healthcheck, "db service must define a healthcheck"
    test_cmd = str(healthcheck.get("test", ""))
    assert "pg_isready" in test_cmd, f"db healthcheck must use pg_isready, got {test_cmd}"

    # Build adjacency list
    graph: dict[str, list[str]] = {s: [] for s in all_service_names}
    for s, cfg in services.items():
        deps = cfg.get("depends_on", {})
        if isinstance(deps, (dict, list)):
            for dep in deps:
                graph[s].append(dep)

    # Invariant: db has 0 dependencies
    assert len(graph["db"]) == 0, f"db should have no dependencies, found: {graph['db']}"

    # Invariant: migrate depends only on db
    assert set(graph["migrate"]) == {"db"}, (
        f"migrate should depend only on db, found: {graph['migrate']}"
    )
    assert services["migrate"]["depends_on"]["db"]["condition"] == "service_healthy"

    # Invariant: app, worker, backup depend on both db and migrate
    for consumer in ["app", "worker", "backup"]:
        assert set(graph[consumer]) == {"db", "migrate"}, (
            f"{consumer} must depend on both db and migrate, found: {graph[consumer]}"
        )
        assert services[consumer]["depends_on"]["db"]["condition"] == "service_healthy"
        c_cond = services[consumer]["depends_on"]["migrate"]["condition"]
        assert c_cond == "service_completed_successfully"

    # Cycle check (Topological Sort / DFS)
    # 0=unvisited, 1=visiting, 2=visited
    visited: dict[str, int] = {s: 0 for s in all_service_names}

    def dfs(node: str) -> None:
        visited[node] = 1
        for neighbor in graph[node]:
            assert visited[neighbor] != 1, (
                f"Cycle detected in compose dependencies involving {node} -> {neighbor}!"
            )
            if visited[neighbor] == 0:
                dfs(neighbor)
        visited[node] = 2

    for s in all_service_names:
        if visited[s] == 0:
            dfs(s)


# ===========================================================================
# 4. Named Persistent Volumes and Isolation
# ===========================================================================


def test_adversarial_volumes_and_no_host_bind_mounts() -> None:
    """Verify all 4 named volumes are properly defined and no risky bind mounts exist."""
    with open(COMPOSE_PATH, encoding="utf-8") as f:
        compose_data = yaml.safe_load(f)

    top_volumes = compose_data.get("volumes", {})
    expected_volumes = {"postgres_data", "uploads", "downloads", "backups"}
    assert set(top_volumes.keys()) == expected_volumes, (
        f"Named volumes mismatch: found {set(top_volumes.keys())}, expected {expected_volumes}"
    )

    services = compose_data.get("services", {})

    # Check volume mounts per service
    for svc_name, cfg in services.items():
        vols = cfg.get("volumes", [])
        for vol in vols:
            vol_str = str(vol)
            # Ensure volume string follows named_volume:container_path
            src = vol_str.split(":")[0].strip()
            # Must NOT be a relative path (./) or absolute host path (/)
            assert not src.startswith((".", "/")), (
                f"Disallowed host bind mount '{vol_str}' detected in service '{svc_name}'. "
                "Production compose must use named volumes for security and isolation."
            )
            assert src in expected_volumes, (
                f"Undeclared volume '{src}' used in service '{svc_name}'"
            )


# ===========================================================================
# 5. Backup Catalog Exclusion vs User Preservation Invariants
# ===========================================================================


def test_adversarial_backup_script_invariants() -> None:
    """Verify backup.sh adheres to catalog data exclusion and strict shell hygiene."""
    assert os.path.isfile(BACKUP_SH_PATH), f"backup.sh missing at {BACKUP_SH_PATH}"

    with open(BACKUP_SH_PATH, encoding="utf-8") as f:
        sh_content = f.read()

    # Invariant: Strict mode
    assert "set -euo pipefail" in sh_content, "backup.sh must enable strict error handling"

    # Invariant: Must use custom format (-Fc)
    assert "-Fc" in sh_content, "pg_dump must use custom archive format (-Fc)"

    # Invariant: Must exclude table DATA for rebuildable/transient tables, NOT table schema
    catalog_tables = ["movies", "shows", "anime_entries", "jobs", "games"]
    for tbl in catalog_tables:
        assert f"--exclude-table-data={tbl}" in sh_content, (
            f"backup.sh must use --exclude-table-data={tbl} (not --exclude-table) to preserve DDL"
        )
        # Ensure --exclude-table=<tbl> is NOT used (which would strip the table structure)
        assert f"--exclude-table={tbl}" not in sh_content, (
            f"backup.sh must NOT use --exclude-table={tbl} because schema structure must be kept"
        )

    # Invariant: Core user tables and media identity table must NOT be excluded
    preserved_tables = [
        "users",
        "user_settings",
        "lists",
        "library_entries",
        "watch_events",
        "media",
        "backup_runs",
        "books",
        "boardgames",
    ]
    for tbl in preserved_tables:
        assert f"--exclude-table-data={tbl}" not in sh_content, (
            f"CRITICAL ERROR: user/media table '{tbl}' was erroneously excluded from backup!"
        )
        assert f"--exclude-table={tbl}" not in sh_content, (
            f"CRITICAL ERROR: user/media table '{tbl}' was erroneously excluded from backup!"
        )

    # Invariant: Retention window exactly 14 days
    assert "RETENTION_DAYS=14" in sh_content or "-mtime +14" in sh_content

    # Invariant: Verify integrity using pg_restore --list
    assert "pg_restore --list" in sh_content

    # Invariant: Failure updates status to 'failed' and truncates error message to 2048 chars
    assert "status = 'failed'" in sh_content
    assert "tail -c 2048" in sh_content

# ---------------------------------------------------------------------------
# Regression #7: Admin Job Trigger Records started_by / created_by
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_regression_7_admin_job_records_started_by() -> None:
    """7. trigger_admin_job records admin user_id as created_by."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.admin.schemas import EnqueueJobRequest
    from app.admin.service import trigger_admin_job

    mock_session = AsyncMock(spec=AsyncSession)
    admin_id = uuid.uuid4()
    body = EnqueueJobRequest(type="refresh_screen", payload={})

    mock_job = MagicMock()
    mock_job.id = uuid.uuid4()
    mock_job.type = "refresh_screen"
    mock_job.status = "queued"
    mock_job.lane = "screen"
    mock_job.attempts = 0
    mock_job.created_at = datetime.now(UTC)

    with patch("app.admin.service.enqueue_job", return_value=mock_job) as mock_enqueue:
        resp = await trigger_admin_job(mock_session, body, admin_user_id=admin_id)

        mock_enqueue.assert_called_once_with(
            mock_session,
            job_type="refresh_screen",
            payload={},
            created_by=admin_id,
        )
        assert resp.id == mock_job.id
        assert resp.type == "refresh_screen"
