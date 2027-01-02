"""Weekly refresh of the anime data, switched on in Settings (R132)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.app_settings import set_weekly_refresh
from app.core.jobs import Job, JobStatus, JobType, claim_next_job
from app.users.models import User, UserSettings
from app.users.service import get_or_create_user
from app.worker import (
    WEEKLY_REFRESH_JOBS,
    enqueue_scheduled_job,
    enqueue_weekly_refresh,
    is_weekly_refresh_due,
    setup_scheduler,
)

pytestmark = pytest.mark.docker

Maker = async_sessionmaker[AsyncSession]
URL = "/api/v1/admin/settings"
SUNDAY = datetime(2027, 1, 3, 2, 0, tzinfo=UTC)  # 03:00 in Zurich


async def _switch(maker: Maker, enabled: bool, timezone: str = "Europe/Zurich") -> None:
    async with maker() as session:
        admin = await get_or_create_user(session, email="admin@example.com")
        await session.execute(
            update(UserSettings).where(UserSettings.user_id == admin.id).values(timezone=timezone)
        )
        await set_weekly_refresh(session, enabled, admin_id=admin.id)
        await session.commit()


async def _job_types(maker: Maker) -> list[str]:
    async with maker() as session:
        return list(await session.scalars(select(Job.type).order_by(Job.run_after)))


def _due_times(timezone: str, first_day: datetime, days: int) -> list[datetime]:
    """Every check of the scheduler in these days that starts the refresh."""
    checks = (first_day + timedelta(minutes=15 * i) for i in range(days * 96))
    return [check for check in checks if is_weekly_refresh_due(check, ZoneInfo(timezone))]


@pytest.mark.parametrize(
    ("timezone", "first_day", "expected"),
    [
        # Two weeks in winter
        ("Europe/Zurich", (2027, 1, 1), ["2027-01-03T02:00", "2027-01-10T02:00"]),
        ("America/New_York", (2027, 1, 1), ["2027-01-03T08:00", "2027-01-10T08:00"]),
        ("Asia/Tokyo", (2027, 1, 1), ["2027-01-02T18:00", "2027-01-09T18:00"]),
        ("Asia/Kathmandu", (2027, 1, 1), ["2027-01-02T21:15", "2027-01-09T21:15"]),
        # The clocks change on the first Sunday
        ("Europe/Zurich", (2027, 3, 27), ["2027-03-28T01:00", "2027-04-04T01:00"]),
        ("Europe/Zurich", (2027, 10, 30), ["2027-10-31T02:00", "2027-11-07T02:00"]),
        # Athens has no 03:00 on that day
        ("Europe/Athens", (2027, 3, 27), ["2027-03-28T01:00", "2027-04-04T00:00"]),
        # And has it twice on this one
        ("Europe/Athens", (2027, 10, 30), ["2027-10-31T00:00", "2027-11-07T01:00"]),
    ],
)
def test_due_sundays_at_three_in_the_time_zone(
    timezone: str, first_day: tuple[int, int, int], expected: list[str]
) -> None:
    due = _due_times(timezone, datetime(*first_day, tzinfo=UTC), 14)
    assert [d.strftime("%Y-%m-%dT%H:%M") for d in due] == expected


def test_checked_every_quarter_of_an_hour_even_if_a_little_late() -> None:
    job = setup_scheduler().get_job("job_weekly_refresh")
    assert job is not None
    first = job.trigger.get_next_fire_time(None, SUNDAY - timedelta(minutes=5))
    assert first == SUNDAY
    assert job.trigger.get_next_fire_time(first, first + timedelta(seconds=1)) == (
        SUNDAY + timedelta(minutes=15)
    )
    zurich = ZoneInfo("Europe/Zurich")
    assert is_weekly_refresh_due(SUNDAY + timedelta(minutes=9, seconds=30), zurich)
    assert not is_weekly_refresh_due(SUNDAY - timedelta(seconds=1), zurich)


async def test_follows_the_time_zone_of_the_admin(session_factory: Maker) -> None:
    await _switch(session_factory, True, timezone="America/New_York")
    assert await enqueue_weekly_refresh(session_factory, now=SUNDAY) == []
    new_york = SUNDAY + timedelta(hours=6)
    assert len(await enqueue_weekly_refresh(session_factory, now=new_york)) == 4


async def test_stays_on_in_swiss_time_when_the_admin_is_deleted(session_factory: Maker) -> None:
    await _switch(session_factory, True, timezone="America/New_York")
    async with session_factory() as session:
        await session.execute(delete(User))
        await session.commit()
    assert len(await enqueue_weekly_refresh(session_factory, now=SUNDAY)) == 4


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
        # Waited behind the jobs before it: what counts is when it was done
        queued, done = SUNDAY - timedelta(hours=2), SUNDAY + timedelta(minutes=5)
        await session.execute(
            update(Job).values(status="done", created_at=queued, finished_at=done)
        )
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
    assert first.json() == {
        "weekly_refresh": False,
        "weekly_refresh_timezone": "Europe/Zurich",
    }
    for enabled in (True, False, True):
        body = {"weekly_refresh": enabled}
        res = await async_client.patch(URL, json=body, headers=admin_headers)
        assert res.status_code == 200 and res.json()["weekly_refresh"] is enabled
        assert (await async_client.get(URL, headers=admin_headers)).json() == res.json()
    zone = {"timezone": "Asia/Tokyo"}
    await async_client.patch("/api/v1/me/settings", json=zone, headers=admin_headers)
    shown = (await async_client.get(URL, headers=admin_headers)).json()
    assert shown == {"weekly_refresh": True, "weekly_refresh_timezone": "Asia/Tokyo"}
