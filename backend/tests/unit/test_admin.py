"""Unit tests for administrative API endpoints, observability, and backup auditing (M0.5)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import status

from app.core.auth import AuthClaims, get_auth_claims
from app.core.backup.models import BackupRun
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.core.jobs.models import Job
from app.core.jobs.types import JobStatus, JobType, Lane
from app.main import app
from app.users.models import User, UserSettings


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
        data_version=1,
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
        data_version=1,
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
        json={"type": "anilist_ingest", "payload": {"full_sync": True}},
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
async def test_admin_cache_metrics(api_client: httpx.AsyncClient) -> None:
    """Admin inspects in-process caches, verifying all 6 specification caches and hit_ratio."""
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
        "tmdb_recommendations",
        "for_you",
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
        assert "hit_ratio" in c_stats
        assert c_stats["hit_ratio"] == c_stats["hit_rate"]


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
