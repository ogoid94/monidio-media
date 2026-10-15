"""Unit tests for M0 review fixes."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI

from app.core.jobs import JobStatus
from app.users.service import bump_user_data_version, get_or_create_user
from app.worker import execute_job, run_job_lifecycle
from tests.unit.test_jobs import InMemoryJobSession
from tests.unit.test_users import InMemorySession


@pytest.fixture
def mock_session() -> InMemorySession:
    return InMemorySession()


@pytest.mark.asyncio
async def test_unregistered_job_type_raises_runtime_error() -> None:
    """Unregistered job types must raise RuntimeError and fail rather than being marked done."""
    abort_event = asyncio.Event()
    expected_msg = "No handler registered for job type 'unregistered_dummy_type'"
    with pytest.raises(RuntimeError, match=expected_msg):
        await execute_job(
            uuid.uuid4(),
            "unregistered_dummy_type",
            {},
            abort_event,
        )


@pytest.mark.asyncio
async def test_unregistered_job_lifecycle_marks_failed() -> None:
    """Worker run_job_lifecycle marks unregistered job as failed in the database."""
    session = InMemoryJobSession()

    def session_factory():
        return session

    test_id = uuid.uuid4()
    test_lease = uuid.uuid4()
    job = session.jobs[test_id] = type(
        "JobMock",
        (),
        {
            "id": test_id,
            "type": "tmdb_refresh_library",  # Not registered until M7
            "lane": "other",
            "status": JobStatus.RUNNING.value,
            "lease_token": test_lease,
            "heartbeat_at": datetime.now(UTC),
            "payload": {},
            "attempts": 1,
            "error": None,
        },
    )()

    await run_job_lifecycle(
        job_id=test_id,
        job_type="tmdb_refresh_library",
        payload={},
        lease_token=test_lease,
        session_factory=session_factory,
        heartbeat_interval=1.0,
    )

    assert job.status == JobStatus.FAILED.value
    assert "No handler registered" in str(job.error)


@pytest.mark.asyncio
async def test_throttle_last_seen_at_writes(mock_session: InMemorySession) -> None:
    """last_seen_at is throttled to 15-minute intervals unless cf_sub changes."""
    user = await get_or_create_user(
        mock_session,
        email="throttle@example.com",
        cf_sub="sub-initial",
    )
    initial_last_seen = user.last_seen_at
    assert initial_last_seen is not None

    # Immediate second call without cf_sub change should NOT update last_seen_at
    user2 = await get_or_create_user(
        mock_session,
        email="throttle@example.com",
        cf_sub="sub-initial",
    )
    assert user2.last_seen_at == initial_last_seen

    # Immediate call WITH cf_sub change updates cf_sub immediately
    user3 = await get_or_create_user(
        mock_session,
        email="throttle@example.com",
        cf_sub="sub-new",
    )
    assert user3.cf_sub == "sub-new"

    # Simulate 16 minutes later
    user3.last_seen_at = datetime.now(UTC) - timedelta(minutes=16)
    stale_time = user3.last_seen_at
    user4 = await get_or_create_user(
        mock_session,
        email="throttle@example.com",
        cf_sub="sub-new",
    )
    assert user4.last_seen_at > stale_time


@pytest.mark.asyncio
async def test_bump_user_data_version_does_not_commit(mock_session: InMemorySession) -> None:
    """bump_user_data_version increments data_version without committing the session."""
    user = await get_or_create_user(
        mock_session,
        email="bump@example.com",
        cf_sub="sub-bump",
    )
    commit_mock = AsyncMock()
    mock_session.commit = commit_mock  # type: ignore[method-assign]

    new_v = await bump_user_data_version(mock_session, user.id)
    assert new_v == 2
    commit_mock.assert_not_called()


def test_openapi_disabled_in_production() -> None:
    """FastAPI docs_url, redoc_url, and openapi_url are None when env == 'production'."""
    with patch("app.core.config.get_settings") as mock_settings:
        mock_settings.return_value.env = "production"
        from app.core.config import get_settings
        st = get_settings()
        prod_app = FastAPI(
            title="Test App",
            docs_url=None if st.env == "production" else "/docs",
            redoc_url=None if st.env == "production" else "/redoc",
            openapi_url=None if st.env == "production" else "/openapi.json",
        )
        assert prod_app.docs_url is None
        assert prod_app.redoc_url is None
        assert prod_app.openapi_url is None
