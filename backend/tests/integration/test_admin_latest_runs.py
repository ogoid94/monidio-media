"""The last job of every type and the last run of every source, for the Admin overview (R126)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.jobs import Job
from app.ingestion.models import IngestionRun
from app.users.models import User

pytestmark = pytest.mark.docker

NOW = datetime(2027, 1, 1, 12, tzinfo=UTC)


async def test_latest_runs_forget_a_failure_after_a_success(
    async_client: httpx.AsyncClient,
    db_session: AsyncSession,
    admin_user: User,
    admin_headers: dict[str, str],
) -> None:
    def job(job_type: str, status: str, hours_ago: int, error: str | None = None) -> Job:
        at = NOW - timedelta(hours=hours_ago)
        return Job(type=job_type, lane="bulk", status=status, finished_at=at, error=error)

    db_session.add_all(
        [
            job("anilist_ingest", "failed", 20, "columns missing"),
            job("anilist_ingest", "done", 10),
            job("imdb_refresh", "done", 20),
            job("imdb_refresh", "failed", 1, "no connection"),
            Job(type="game_refresh", lane="other", status="queued"),
            IngestionRun(source="imdb", status="done", started_at=NOW - timedelta(hours=20)),
            IngestionRun(
                source="imdb",
                status="failed",
                started_at=NOW - timedelta(hours=1),
                log_tail="no connection",
            ),
            IngestionRun(source="anilist", status="done", started_at=NOW, counts={"upserted": 3}),
        ]
    )
    await db_session.commit()

    response = await async_client.get("/api/v1/admin/latest-runs", headers=admin_headers)

    assert response.status_code == 200
    data = response.json()
    assert {j["type"]: (j["status"], j["error"]) for j in data["jobs"]} == {
        "anilist_ingest": ("done", None),
        "imdb_refresh": ("failed", "no connection"),
    }
    assert {r["source"]: r["status"] for r in data["runs"]} == {
        "imdb": "failed",
        "anilist": "done",
    }


async def test_latest_runs_are_only_for_admins(
    async_client: httpx.AsyncClient, sample_user: User, user_headers: dict[str, str]
) -> None:
    response = await async_client.get("/api/v1/admin/latest-runs", headers=user_headers)
    assert response.status_code == 403
