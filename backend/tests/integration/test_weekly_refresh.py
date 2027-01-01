"""Weekly refresh of the anime data, switched on in Settings (R132)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.app_settings import set_weekly_refresh
from app.core.jobs import Job, JobStatus, JobType, claim_next_job
from app.worker import (
    WEEKLY_REFRESH_JOBS,
    build_weekly_refresh_trigger,
    enqueue_scheduled_job,
    enqueue_weekly_refresh,
    setup_scheduler,
)

pytestmark = pytest.mark.docker

Maker = async_sessionmaker[AsyncSession]
URL = "/api/v1/admin/settings"
SUNDAY = datetime(2027, 1, 3, 2, 0, tzinfo=UTC)  # 03:00 in Zurich


async def _switch(maker: Maker, enabled: bool) -> None:
    async with maker() as session:
        await set_weekly_refresh(session, enabled)
        await session.commit()


async def _job_types(maker: Maker) -> list[str]:
    async with maker() as session:
        return list(await session.scalars(select(Job.type).order_by(Job.run_after)))


def test_runs_sundays_at_three_in_zurich() -> None:
    assert setup_scheduler().get_job("job_weekly_refresh") is not None
    trigger = build_weekly_refresh_trigger()
    zurich = ZoneInfo("Europe/Zurich")
    # A week in winter, then the Sundays on which the clocks change
    for after, expected in (
        (datetime(2027, 1, 1, 16, tzinfo=zurich), SUNDAY),
        (datetime(2027, 3, 27, 12, tzinfo=zurich), datetime(2027, 3, 28, 1, tzinfo=UTC)),
        (datetime(2027, 10, 30, 12, tzinfo=zurich), datetime(2027, 10, 31, 2, tzinfo=UTC)),
    ):
        first = trigger.get_next_fire_time(None, after)
        assert first is not None and first == expected
        second = trigger.get_next_fire_time(first, first + timedelta(seconds=1))
        assert second is not None and (second.date() - first.date()).days == 7


async def test_off_until_switched_on_and_off_again(session_factory: Maker) -> None:
    assert await enqueue_weekly_refresh(session_factory, now=SUNDAY) == []
    await _switch(session_factory, True)
    await _switch(session_factory, False)
    assert await enqueue_weekly_refresh(session_factory, now=SUNDAY) == []
    assert await _job_types(session_factory) == []


async def test_jobs_run_one_after_the_other_in_order(session_factory: Maker) -> None:
    await _switch(session_factory, True)
    await enqueue_weekly_refresh(session_factory, now=SUNDAY)
    later = SUNDAY + timedelta(minutes=1)
    claimed = []
    for _ in WEEKLY_REFRESH_JOBS:
        async with session_factory() as session:
            job = await claim_next_job(session, "bulk", now=later)
            assert job is not None
            claimed.append(job.type)
            assert await claim_next_job(session, "bulk", now=later) is None
            job.status = JobStatus.DONE.value
            await session.commit()
    assert claimed == ["anilist_ingest", "anibridge_sync", "mal_sync", "imdb_refresh"]


async def test_running_job_does_not_stop_the_others(session_factory: Maker) -> None:
    await _switch(session_factory, True)
    await enqueue_scheduled_job(session_factory, JobType.MAL_SYNC, now=SUNDAY)
    jobs = await enqueue_weekly_refresh(session_factory, now=SUNDAY)
    assert [job.type for job in jobs] == ["anilist_ingest", "anibridge_sync", "imdb_refresh"]


async def test_daily_runs_do_not_repeat_what_sunday_did(session_factory: Maker) -> None:
    await _switch(session_factory, True)
    await enqueue_weekly_refresh(session_factory, now=SUNDAY)
    async with session_factory() as session:
        await session.execute(update(Job).values(status="done", created_at=SUNDAY))
        await session.commit()
    for job_type, delay in ((JobType.ANILIST_INGEST, 90), (JobType.ANIBRIDGE_SYNC, 105)):
        daily = SUNDAY + timedelta(minutes=delay)
        assert await enqueue_scheduled_job(session_factory, job_type, now=daily) is None
        next_day = daily + timedelta(days=1)
        assert await enqueue_scheduled_job(session_factory, job_type, now=next_day) is not None


async def test_only_admins_read_and_change_it(
    async_client: httpx.AsyncClient, admin_headers: dict[str, str], user_headers: dict[str, str]
) -> None:
    assert (await async_client.get(URL, headers=user_headers)).status_code == 403
    body = {"weekly_refresh": True}
    assert (await async_client.patch(URL, json=body, headers=user_headers)).status_code == 403
    first = await async_client.get(URL, headers=admin_headers)
    assert first.json() == {"weekly_refresh": False}
    for enabled in (True, False, True):
        body = {"weekly_refresh": enabled}
        res = await async_client.patch(URL, json=body, headers=admin_headers)
        assert res.status_code == 200 and res.json() == body
        assert (await async_client.get(URL, headers=admin_headers)).json() == body
