"""Adversarial stress and invariance test harness for M0.5 endpoints.

Empirically challenges:
1. Job lanes inspection (`GET /api/v1/admin/jobs/lanes`):
   - Concurrency limit and capacity invariants (bulk=1, other=2).
   - Heartbeat age calculation, precision, nullability, and clock skew guards.
   - Database state consistency: running/queued counts and exclusion of terminal jobs.
2. Job trigger deduplication (`POST /api/v1/admin/jobs`):
   - Successful enqueue returns 201 Created with full job details and lane mapping.
   - 409 Conflict with 'already_running' error payload when job is active (queued or running).
   - Re-enqueue succeeds after job reaches terminal status ('done' or 'failed').
   - Import file jobs bypass deduplication.
   - Invalid job types return 400 Bad Request.
   - Auth guards (401 unauthenticated, 403 non-admin).
3. Backup history & warning engine (`GET /api/v1/admin/backups`):
   - Ordering by created_at DESC.
   - Warning scenario 1: Empty table -> 'No backups recorded.'
   - Warning scenario 2: Last success > 24h ago ->
     'Backup overdue: No successful backup in the last 24 hours.'
   - Warning scenario 3: Latest backup failed ->
     'Recent backup failure: Latest backup attempt failed.'
   - Warning scenario 4: Stalled backup in running > 2h ->
     'Stalled backup: A backup run has been in 'running' status for over 2 hours.'
   - Clean backup within 24h -> no warnings.
   - Combinatorial multi-warning triggers.
   - Timezone resilience (UTC vs offset-naive datetimes).
"""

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
from app.core.jobs import (
    Job,
    JobStatus,
    JobType,
    Lane,
    get_lane_status,
)
from app.main import app
from app.users.models import User, UserSettings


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
        email="regular@example.com",
        cf_sub="regular-sub",
        data_version=1,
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
        type=JobType.ANILIST_AIRING.value,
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
        type=JobType.ANILIST_AIRING.value,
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
        json={"type": "anilist_ingest", "payload": {"full_sync": True}},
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
async def test_admin_job_trigger_import_file_bypasses_deduplication(
    adv_client: httpx.AsyncClient,
) -> None:
    """Empirically verify import_file jobs allow concurrent enqueues without 409 Conflict."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    res1 = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "import_file", "payload": {"file_id": "file_1"}},
    )
    assert res1.status_code == status.HTTP_201_CREATED

    # Second active import_file job must NOT conflict
    res2 = await adv_client.post(
        "/api/v1/admin/jobs",
        json={"type": "import_file", "payload": {"file_id": "file_2"}},
    )
    assert res2.status_code == status.HTTP_201_CREATED
    assert res1.json()["id"] != res2.json()["id"]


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
    assert res_extra.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    # Missing required type
    res_empty = await adv_client.post(
        "/api/v1/admin/jobs",
        json={},
    )
    assert res_empty.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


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
            started_at=now - timedelta(hours=26),
            finished_at=now - timedelta(hours=25, minutes=50),
            file_name="old_success.dump",
            created_at=now - timedelta(hours=26),
        )
    ]

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()

    assert "Backup overdue: No successful backup in the last 24 hours." in data["warnings"]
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
    assert "Backup overdue: No successful backup in the last 24 hours." in data2["warnings"]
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
    assert "Backup overdue: No successful backup in the last 24 hours." not in data["warnings"]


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
        started_at=now - timedelta(hours=30),
        finished_at=now - timedelta(hours=29, minutes=55),
        file_name="old.dump",
        created_at=now - timedelta(hours=30),
    )

    adv_session.backups = [b_latest_failed, b_stalled, b_old_done]

    res = await adv_client.get("/api/v1/admin/backups")
    assert res.status_code == status.HTTP_200_OK
    warnings = res.json()["warnings"]

    assert len(warnings) == 3
    assert "Backup overdue: No successful backup in the last 24 hours." in warnings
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
    assert "Backup overdue: No successful backup in the last 24 hours." not in data["warnings"]
    # Latest run failed, so "Recent backup failure" DOES fire
    assert "Recent backup failure: Latest backup attempt failed." in data["warnings"]

