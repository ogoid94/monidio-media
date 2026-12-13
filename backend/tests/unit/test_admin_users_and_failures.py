"""Unit tests for admin user management (U-5) and job failure/lost-lease observability."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import status

from app.core.auth import AuthClaims, get_auth_claims
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.core.jobs import Job, JobStatus
from app.main import app
from app.users.models import User, UserSettings


class _Result:
    def __init__(self, value: Any = None) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        if isinstance(self._value, list):
            return self._value[0] if self._value else None
        return self._value

    def scalar_one(self) -> Any:
        if self._value is None:
            raise ValueError("No scalar value")
        return self._value

    def scalars(self) -> _Result:
        return self

    def all(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []


class _FakeAdminSession:
    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.jobs: dict[uuid.UUID, Job] = {}
        self.committed = False

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        return None

    async def refresh(self, obj: Any, attribute_names: list[str] | None = None) -> None:
        return None

    async def execute(self, stmt: Any) -> _Result:
        compiled = stmt.compile()
        params = compiled.params
        sql = str(stmt).lower()

        if sql.startswith("delete from users"):
            target_id = next((v for v in params.values() if isinstance(v, uuid.UUID)), None)
            if target_id is not None:
                self.users.pop(target_id, None)
            return _Result(None)

        if "from users" in sql:
            email_val = next(
                (v for k, v in params.items() if "email" in k and isinstance(v, str)),
                None,
            )
            if email_val is not None:
                user = next(
                    (u for u in self.users.values() if u.email == email_val),
                    None,
                )
                return _Result(user)

            id_val = next(
                (v for k, v in params.items() if "id" in k and isinstance(v, uuid.UUID)),
                None,
            )
            if id_val is not None:
                return _Result(self.users.get(id_val))

            ordered = sorted(
                self.users.values(),
                key=lambda u: u.created_at,
                reverse=True,
            )
            return _Result(ordered)

        if "from jobs" in sql:
            if "count(" in sql:
                if "reaped" in str(params.values()).lower() or "or" in sql:
                    cnt = sum(
                        1
                        for j in self.jobs.values()
                        if (j.attempts or 0) > 1
                        or (j.status == JobStatus.QUEUED.value and (j.attempts or 0) >= 1)
                        or (
                            j.status == JobStatus.FAILED.value
                            and j.error is not None
                            and "reaped" in j.error.lower()
                        )
                    )
                    return _Result(cnt)
                cnt = sum(1 for j in self.jobs.values() if j.status == JobStatus.FAILED.value)
                return _Result(cnt)

            failed = [j for j in self.jobs.values() if j.status == JobStatus.FAILED.value]
            failed.sort(
                key=lambda j: (j.finished_at or datetime.min.replace(tzinfo=UTC), j.created_at),
                reverse=True,
            )
            limit_val = next(
                (v for k, v in params.items() if "param" in k and isinstance(v, int)),
                20,
            )
            return _Result(failed[:limit_val])

        return _Result(None)


@pytest.fixture
def fake_session() -> _FakeAdminSession:
    session = _FakeAdminSession()
    now = datetime.now(UTC)

    admin_id = uuid.uuid4()
    admin = User(
        id=admin_id,
        email="admin@example.com",
        cf_sub="admin-sub",
        display_name="Admin User",
        is_disabled=False,
        created_at=now - timedelta(days=2),
        last_seen_at=now,
    )
    admin.settings = UserSettings(user_id=admin_id)
    session.users[admin_id] = admin

    member_id = uuid.uuid4()
    member = User(
        id=member_id,
        email="member@example.com",
        cf_sub="member-sub",
        display_name="Member User",
        is_disabled=False,
        created_at=now - timedelta(days=1),
        last_seen_at=now - timedelta(hours=3),
    )
    member.settings = UserSettings(user_id=member_id)
    session.users[member_id] = member

    return session


@pytest.fixture
def admin_settings() -> Settings:
    return Settings(env="development", admin_emails=["admin@example.com"])


@pytest.fixture
async def client(
    fake_session: _FakeAdminSession,
    admin_settings: Settings,
) -> AsyncGenerator[httpx.AsyncClient, None]:
    async def _db() -> AsyncGenerator[Any, None]:
        yield fake_session

    app.dependency_overrides[get_db_session] = _db
    app.dependency_overrides[get_settings] = lambda: admin_settings

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_new_admin_endpoints_require_auth_and_admin(
    client: httpx.AsyncClient,
    fake_session: _FakeAdminSession,
) -> None:
    target_id = next(u.id for u in fake_session.users.values() if u.email == "member@example.com")
    endpoints = [
        ("GET", "/api/v1/admin/jobs/failures", None),
        ("GET", "/api/v1/admin/users", None),
        ("PATCH", f"/api/v1/admin/users/{target_id}", {"is_disabled": True}),
        ("DELETE", f"/api/v1/admin/users/{target_id}", None),
    ]

    app.dependency_overrides.pop(get_auth_claims, None)
    for method, path, body in endpoints:
        res = await client.request(method, path, json=body)
        assert res.status_code == status.HTTP_401_UNAUTHORIZED

    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="member@example.com", sub="member-sub"
    )
    for method, path, body in endpoints:
        res = await client.request(method, path, json=body)
        assert res.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.asyncio
async def test_admin_users_list_disable_and_delete(
    client: httpx.AsyncClient,
    fake_session: _FakeAdminSession,
) -> None:
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    admin_id = next(u.id for u in fake_session.users.values() if u.email == "admin@example.com")
    member_id = next(u.id for u in fake_session.users.values() if u.email == "member@example.com")

    list_res = await client.get("/api/v1/admin/users")
    assert list_res.status_code == status.HTTP_200_OK
    items = list_res.json()["items"]
    assert len(items) == 2
    by_email = {item["email"]: item for item in items}
    assert by_email["admin@example.com"]["is_admin"] is True
    assert by_email["member@example.com"]["is_admin"] is False

    # Prevent disabling self
    self_disable = await client.patch(
        f"/api/v1/admin/users/{admin_id}",
        json={"is_disabled": True},
    )
    assert self_disable.status_code == status.HTTP_400_BAD_REQUEST

    # Disable then re-enable member
    disable_res = await client.patch(
        f"/api/v1/admin/users/{member_id}",
        json={"is_disabled": True},
    )
    assert disable_res.status_code == status.HTTP_200_OK
    assert disable_res.json()["is_disabled"] is True

    enable_res = await client.patch(
        f"/api/v1/admin/users/{member_id}",
        json={"is_disabled": False},
    )
    assert enable_res.status_code == status.HTTP_200_OK
    assert enable_res.json()["is_disabled"] is False

    # Unknown user returns 404
    missing_id = uuid.uuid4()
    missing_patch = await client.patch(
        f"/api/v1/admin/users/{missing_id}",
        json={"is_disabled": True},
    )
    assert missing_patch.status_code == status.HTTP_404_NOT_FOUND

    # Prevent deleting self
    self_delete = await client.delete(f"/api/v1/admin/users/{admin_id}")
    assert self_delete.status_code == status.HTTP_400_BAD_REQUEST

    # Delete member succeeds and removes user
    delete_res = await client.delete(f"/api/v1/admin/users/{member_id}")
    assert delete_res.status_code == status.HTTP_204_NO_CONTENT
    assert member_id not in fake_session.users

    # Deleting unknown user returns 404
    missing_delete = await client.delete(f"/api/v1/admin/users/{member_id}")
    assert missing_delete.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.asyncio
async def test_admin_job_failures_and_lost_leases(
    client: httpx.AsyncClient,
    fake_session: _FakeAdminSession,
) -> None:
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )
    now = datetime.now(UTC)

    # 1. Normal succeeded job (no lost lease)
    j1 = Job(
        id=uuid.uuid4(),
        type="mal_sync",
        lane="bulk",
        status=JobStatus.DONE.value,
        attempts=1,
        created_at=now - timedelta(hours=3),
        finished_at=now - timedelta(hours=2, minutes=50),
    )
    # 2. Reaped & requeued job (attempts=1, status=queued => lost lease)
    j2 = Job(
        id=uuid.uuid4(),
        type="anilist_ingest",
        lane="bulk",
        status=JobStatus.QUEUED.value,
        attempts=1,
        created_at=now - timedelta(hours=2),
    )
    # 3. Failed job after 3 reaped attempts (lost lease + failed)
    j3 = Job(
        id=uuid.uuid4(),
        type="imdb_refresh",
        lane="bulk",
        status=JobStatus.FAILED.value,
        attempts=3,
        error="Reaped after 3 failed attempts",
        created_at=now - timedelta(hours=1),
        started_at=now - timedelta(minutes=50),
        finished_at=now - timedelta(minutes=10),
    )
    # 4. Direct failure on first attempt (failed, not lost lease)
    j4 = Job(
        id=uuid.uuid4(),
        type="anibridge_sync",
        lane="bulk",
        status=JobStatus.FAILED.value,
        attempts=1,
        error="HTTP 502 Bad Gateway",
        created_at=now - timedelta(minutes=30),
        started_at=now - timedelta(minutes=29),
        finished_at=now - timedelta(minutes=28),
    )
    for job in (j1, j2, j3, j4):
        fake_session.jobs[job.id] = job

    res = await client.get("/api/v1/admin/jobs/failures?limit=10")
    assert res.status_code == status.HTTP_200_OK
    payload = res.json()
    assert payload["failed_count"] == 2
    assert payload["lost_leases_count"] == 2
    assert [item["type"] for item in payload["items"]] == [
        "imdb_refresh",
        "anibridge_sync",
    ]
    assert payload["items"][0]["error"] == "Reaped after 3 failed attempts"
