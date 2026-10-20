"""M7 Calendar acceptance and failure tests (PRD §8, INGESTION §3, ROADMAP M7)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI, status
from httpx import ASGITransport, AsyncClient

from app.calendar import calendar_router
from app.calendar.schemas import CalendarResponse
from app.calendar.service import (
    _as_date,
    compute_calendar_bounds,
    estimate_anime_episode_dates,
    get_user_calendar,
    resolve_user_zoneinfo,
)
from app.core.jobs import (
    Job,
    JobStatus,
    JobType,
    claim_next_job,
    finish_job,
)
from app.screen.service import run_tmdb_refresh_library
from app.users.dependencies import get_current_user
from app.users.models import User, UserSettings
from app.worker import build_scheduled_triggers, enqueue_scheduled_job

# ===========================================================================
# 1. Anime Calendar Estimation (Anchor, Fallback, 12-Week Projection)
# ===========================================================================


def test_anime_calendar_estimate_anchored_on_next_airing() -> None:
    """Anchor on (next_airing_episode, next_airing_at) when not in the past (C-3)."""
    tz = ZoneInfo("Europe/Zurich")
    now = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
    next_airing_at = datetime(2026, 10, 22, 16, 0, tzinfo=UTC)

    pairs = estimate_anime_episode_dates(
        next_airing_episode=5,
        next_airing_at=next_airing_at,
        start_date_str="2026-09-24",
        episodes=8,
        user_tz=tz,
        now_utc=now,
    )
    assert pairs == [
        (5, date(2026, 10, 22)),
        (6, date(2026, 10, 29)),
        (7, date(2026, 11, 5)),
        (8, date(2026, 11, 12)),
    ]


def test_anime_calendar_estimate_fallback_to_start_date_and_12_weeks() -> None:
    """Fallback to (episode 1, start_date) when next_airing_at is in the past.

    Projects 12 weeks ahead if episodes is unknown.
    """
    tz = ZoneInfo("Europe/Zurich")
    now = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
    past_airing = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)

    pairs = estimate_anime_episode_dates(
        next_airing_episode=2,
        next_airing_at=past_airing,
        start_date_str="2026-10-20",
        episodes=None,
        user_tz=tz,
        now_utc=now,
    )
    # Episode 1 on 2026-10-20 through Episode 13 on 2027-01-12 (12 weeks ahead)
    assert pairs[0] == (1, date(2026, 10, 20))
    assert pairs[-1] == (13, date(2027, 1, 12))
    assert len(pairs) == 13


def test_anime_calendar_estimate_window_filtering() -> None:
    """Only return estimated episodes that fall strictly within [window_start, window_end]."""
    tz = ZoneInfo("Europe/Zurich")
    now = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)

    pairs = estimate_anime_episode_dates(
        next_airing_episode=1,
        next_airing_at=datetime(2026, 10, 1, 12, 0, tzinfo=UTC),
        start_date_str="2026-10-01",
        episodes=12,
        user_tz=tz,
        now_utc=now,
        window_start=date(2026, 10, 10),
        window_end=date(2026, 10, 25),
    )
    # Ep 1: 10-01 (before window)
    # Ep 2: 10-08 (before window)
    # Ep 3: 10-15 (in window)
    # Ep 4: 10-22 (in window)
    # Ep 5: 10-29 (after window)
    assert pairs == [
        (3, date(2026, 10, 15)),
        (4, date(2026, 10, 22)),
    ]


def test_as_date_coercion_handles_datetime_subclass() -> None:
    """_as_date coerces datetime objects to date (avoiding datetime subclass trap)."""
    dt = datetime(2026, 10, 20, 18, 45, 30, tzinfo=UTC)
    res_dt = _as_date(dt)
    assert res_dt == date(2026, 10, 20)
    assert type(res_dt) is date

    d = date(2026, 10, 20)
    res_d = _as_date(d)
    assert res_d == date(2026, 10, 20)
    assert type(res_d) is date

    res_str = _as_date("2026-10-20")
    assert res_str == date(2026, 10, 20)
    assert type(res_str) is date

    assert _as_date(None) is None
    assert _as_date("invalid") is None


# ===========================================================================
# 2. Calendar Bounds & Timezone Resolution (C-4)
# ===========================================================================


def test_calendar_bounds_computation_week_and_month() -> None:
    """Verify week is Monday-Sunday and month covers full grid bounds (C-4)."""
    # 2026-10-21 is a Wednesday
    ref = date(2026, 10, 21)

    # Week bounds: Monday 2026-10-19 to Sunday 2026-10-25
    w_start, w_end = compute_calendar_bounds("week", ref)
    assert w_start == date(2026, 10, 19)
    assert w_end == date(2026, 10, 25)
    assert (w_end - w_start).days == 6

    # List bounds: full target month (2026-10-01 to 2026-10-31)
    l_start, l_end = compute_calendar_bounds("list", ref)
    assert l_start == date(2026, 10, 1)
    assert l_end == date(2026, 10, 31)

    # Month bounds: October 2026 begins on Thursday (2026-10-01) -> grid starts Monday 2026-09-28
    # October 2026 ends on Saturday (2026-10-31) -> grid ends Sunday 2026-11-01
    m_start, m_end = compute_calendar_bounds("month", ref)
    assert m_start == date(2026, 9, 28)
    assert m_end == date(2026, 11, 1)
    assert m_start.weekday() == 0  # Monday
    assert m_end.weekday() == 6    # Sunday


def test_calendar_bounds_custom_dates_validation() -> None:
    """Custom start/end dates are validated for order and max 93-day window."""
    ref = date(2026, 10, 1)

    # Valid custom window
    s, e = compute_calendar_bounds(
        "month",
        ref,
        start_date=date(2026, 10, 1),
        end_date=date(2026, 10, 15),
    )
    assert s == date(2026, 10, 1)
    assert e == date(2026, 10, 15)

    # end_date before start_date raises ValueError
    with pytest.raises(ValueError, match="end_date must be greater"):
        compute_calendar_bounds(
            "month",
            ref,
            start_date=date(2026, 10, 15),
            end_date=date(2026, 10, 1),
        )

    # Window > 93 days raises ValueError
    with pytest.raises(ValueError, match="cannot exceed 93 days"):
        compute_calendar_bounds(
            "month",
            ref,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 5, 1),
        )


def test_resolve_user_zoneinfo() -> None:
    """Valid timezone returned; unknown or invalid falls back to Europe/Zurich."""
    tz, name = resolve_user_zoneinfo("America/New_York")
    assert str(tz) == "America/New_York"
    assert name == "America/New_York"

    tz_fb, name_fb = resolve_user_zoneinfo("Invalid/NonExistent_TZ")
    assert str(tz_fb) == "Europe/Zurich"
    assert name_fb == "Europe/Zurich"

    tz_none, name_none = resolve_user_zoneinfo(None)
    assert str(tz_none) == "Europe/Zurich"
    assert name_none == "Europe/Zurich"


# ===========================================================================
# 3. DST Transitions (Europe/Zurich, March and October)
# ===========================================================================


def test_dst_transitions_europe_zurich_march_and_october() -> None:
    """Scheduled times remain 04:00/04:30/04:45 local time across March and October DST."""
    triggers = build_scheduled_triggers()
    tmdb_trigger = triggers[JobType.TMDB_REFRESH_LIBRARY]
    anilist_trigger = triggers[JobType.ANILIST_INGEST]

    # 1. March 2026 DST spring-forward in Europe/Zurich (Sunday 2026-03-29: CET UTC+1 -> CEST UTC+2)
    before_march_dst = datetime(2026, 3, 28, 0, 0, tzinfo=UTC)
    fire_march_28 = tmdb_trigger.get_next_fire_time(None, before_march_dst)
    assert fire_march_28 is not None
    assert fire_march_28.hour == 4 and fire_march_28.minute == 0
    assert fire_march_28.utcoffset() == timedelta(hours=1)

    after_march_28 = fire_march_28 + timedelta(seconds=1)
    fire_march_29 = tmdb_trigger.get_next_fire_time(fire_march_28, after_march_28)
    assert fire_march_29 is not None
    assert fire_march_29.hour == 4 and fire_march_29.minute == 0
    assert fire_march_29.utcoffset() == timedelta(hours=2)

    # 2. October 2026 DST fall-back in Europe/Zurich (Sunday 2026-10-25: CEST UTC+2 -> CET UTC+1)
    before_oct_dst = datetime(2026, 10, 24, 0, 0, tzinfo=UTC)
    fire_oct_24 = anilist_trigger.get_next_fire_time(None, before_oct_dst)
    assert fire_oct_24 is not None
    assert fire_oct_24.hour == 4 and fire_oct_24.minute == 30
    assert fire_oct_24.utcoffset() == timedelta(hours=2)

    after_oct_24 = fire_oct_24 + timedelta(seconds=1)
    fire_oct_25 = anilist_trigger.get_next_fire_time(fire_oct_24, after_oct_24)
    assert fire_oct_25 is not None
    assert fire_oct_25.hour == 4 and fire_oct_25.minute == 30
    assert fire_oct_25.utcoffset() == timedelta(hours=1)


# ===========================================================================
# 4. Worker Restart Idempotency Test Double
# ===========================================================================


class _InMemoryTestResult:
    def __init__(self, value: Any = None, rowcount: int = 1) -> None:
        self._value = value
        self.rowcount = rowcount

    def scalar_one_or_none(self) -> Any:
        return self._value

    def scalar_one(self) -> Any:
        return self._value

    def scalars(self) -> _InMemoryTestResult:
        return self

    def all(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []


class _InMemoryTestSession:
    def __init__(self, shared_jobs: dict[uuid.UUID, Job]) -> None:
        self.jobs = shared_jobs

    async def __aenter__(self) -> _InMemoryTestSession:
        return self

    async def __aexit__(self, *args: Any) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass

    async def flush(self) -> None:
        pass

    async def execute(self, stmt: Any) -> _InMemoryTestResult:
        s_str = str(stmt).lower()
        compiled = stmt.compile()
        params = compiled.params

        if "insert into jobs" in s_str:
            j_type = params.get("type") or params.get("type_1")
            has_active = any(
                j.type == j_type and j.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value)
                for j in self.jobs.values()
            )
            if has_active:
                return _InMemoryTestResult(None, rowcount=0)
            new_id = uuid.uuid4()
            effective_time = params.get("run_after") or datetime.now(UTC)
            job = Job(
                id=new_id,
                type=str(j_type),
                lane=params.get("lane") or params.get("lane_1") or "other",
                status=JobStatus.QUEUED.value,
                created_at=effective_time,
                run_after=effective_time,
                payload={},
            )
            self.jobs[new_id] = job
            return _InMemoryTestResult(job, rowcount=1)

        if "update jobs" in s_str:
            t_id = params.get("id_1") or params.get("id")
            t_lease = params.get("lease_token_1") or params.get("lease_token")
            for j in self.jobs.values():
                id_matches = t_id is None or j.id == t_id
                lease_matches = t_lease is None or str(j.lease_token) == str(t_lease)
                if id_matches and lease_matches:
                    if "status" in params or "status_1" in params:
                        j.status = params.get("status") or params.get("status_1")
                    return _InMemoryTestResult(1, rowcount=1)
            return _InMemoryTestResult(0, rowcount=0)

        if "count" in s_str:
            return _InMemoryTestResult(0)

        # Check for recent done query
        if params.get("status_1") == "done" or params.get("status") == "done":
            cutoff = params.get("created_at_1") or params.get("created_at")
            j_type = params.get("type_1") or params.get("type")
            for j in self.jobs.values():
                cutoff_ok = cutoff is None or j.created_at >= cutoff
                if j.type == j_type and j.status == JobStatus.DONE.value and cutoff_ok:
                    return _InMemoryTestResult(j.id)
            return _InMemoryTestResult(None)

        # Check for claim next job query
        lane_key = next((k for k in params if "lane" in k), None)
        if lane_key:
            target_lane = params[lane_key]
            for j in self.jobs.values():
                if j.lane == target_lane and j.status == JobStatus.QUEUED.value:
                    j.status = JobStatus.RUNNING.value
                    j.lease_token = uuid.uuid4()
                    return _InMemoryTestResult(j)
            return _InMemoryTestResult(None)

        return _InMemoryTestResult(None)


@pytest.fixture
def db_session_maker() -> Callable[[], _InMemoryTestSession]:
    """Fixture providing an async session factory sharing background jobs state."""
    shared_jobs: dict[uuid.UUID, Job] = {}

    def _maker() -> _InMemoryTestSession:
        return _InMemoryTestSession(shared_jobs)

    return _maker


@pytest.mark.asyncio
async def test_worker_restart_around_0400_runs_job_once(
    db_session_maker: Any,
) -> None:
    """Worker restart around 04:00 enqueues and runs tmdb_refresh_library only once."""
    slot_time = datetime(2026, 10, 20, 2, 0, tzinfo=UTC)  # 04:00 CEST

    # First trigger at 04:00 enqueues the job
    job1 = await enqueue_scheduled_job(
        db_session_maker,
        JobType.TMDB_REFRESH_LIBRARY,
        now=slot_time,
    )
    assert job1 is not None

    # Simulated restart while job1 is still queued -> returns None (no duplicate row)
    job2 = await enqueue_scheduled_job(
        db_session_maker,
        JobType.TMDB_REFRESH_LIBRARY,
        now=slot_time + timedelta(seconds=10),
    )
    assert job2 is None

    # Claim and complete job1
    async with db_session_maker() as session:
        claimed = await claim_next_job(session, "other", now=slot_time + timedelta(seconds=15))
        assert claimed is not None and claimed.id == job1.id
        await finish_job(
            session,
            claimed.id,
            claimed.lease_token,
            status=JobStatus.DONE,
            now=slot_time + timedelta(seconds=20),
        )
        await session.commit()

    # Simulated second worker restart at 04:00:30 after job1 finished -> still skipped
    job3 = await enqueue_scheduled_job(
        db_session_maker,
        JobType.TMDB_REFRESH_LIBRARY,
        now=slot_time + timedelta(seconds=30),
    )
    assert job3 is None


# ===========================================================================
# 5. Calendar Query Service & Followed Filter Tests (C-1, C-2, C-3)
# ===========================================================================


class _MockMappingRow(dict[str, Any]):
    """Dict subclass mimicking SQLAlchemy RowMapping."""
    pass


class _MockSqlAlchemyResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = [_MockMappingRow(r) for r in rows]

    def mappings(self) -> _MockSqlAlchemyResult:
        return self

    def all(self) -> list[dict[str, Any]]:
        return self._rows

    def first(self) -> Any:
        return self._rows[0] if self._rows else None


class _MockCalendarDbSession:
    """Test double simulating Postgres for get_user_calendar queries."""

    def __init__(
        self,
        *,
        user_timezone: str = "Europe/Zurich",
        movie_rows: list[dict[str, Any]] | None = None,
        tv_ep_rows: list[dict[str, Any]] | None = None,
        tv_next_rows: list[dict[str, Any]] | None = None,
        anime_rows: list[dict[str, Any]] | None = None,
        anibridge_rows: list[dict[str, Any]] | None = None,
        stored_ep_rows: list[dict[str, Any]] | None = None,
    ) -> None:
        self.user_timezone = user_timezone
        self.movie_rows = movie_rows or []
        self.tv_ep_rows = tv_ep_rows or []
        self.tv_next_rows = tv_next_rows or []
        self.anime_rows = anime_rows or []
        self.anibridge_rows = anibridge_rows or []
        self.stored_ep_rows = stored_ep_rows or []

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> Any:
        s_str = str(stmt).lower()
        if "select timezone from user_settings" in s_str:
            return _MockSqlAlchemyResult([{"timezone": self.user_timezone}])
        if "join movies m" in s_str:
            return _MockSqlAlchemyResult(self.movie_rows)
        if "s.tmdb_id = any(:tids)" in s_str:
            return _MockSqlAlchemyResult(self.stored_ep_rows)
        if "join episodes e" in s_str:
            return _MockSqlAlchemyResult(self.tv_ep_rows)
        if "s.next_episode_air_date is not null" in s_str:
            return _MockSqlAlchemyResult(self.tv_next_rows)
        if "from anibridge_mappings" in s_str:
            return _MockSqlAlchemyResult(self.anibridge_rows)
        if "join anime_view av" in s_str:
            return _MockSqlAlchemyResult(self.anime_rows)
        return _MockSqlAlchemyResult([])


@pytest.mark.asyncio
async def test_get_user_calendar_c1_c2_c3_integration() -> None:
    """Verify followed titles (C-1), movie/tv releases (C-2), TMDB anime via AniBridge (C-3)."""
    user_id = uuid.uuid4()
    now_utc = datetime(2026, 10, 20, 10, 0, tzinfo=UTC)

    movie_id = uuid.uuid4()
    tv_id = uuid.uuid4()
    anime_id = uuid.uuid4()

    mock_session = _MockCalendarDbSession(
        user_timezone="Europe/Zurich",
        movie_rows=[
            {
                "media_id": movie_id,
                "tmdb_id": 550,
                "title": "Fight Club",
                "poster_path": "/poster.jpg",
                "release_date": date(2026, 10, 23),
                "library_status": "plan_to_watch",
            }
        ],
        tv_ep_rows=[
            {
                "media_id": tv_id,
                "tmdb_id": 1399,
                "show_name": "Game of Thrones",
                "poster_path": "/got.jpg",
                "season_number": 1,
                "episode_number": 5,
                "episode_name": "The Wolf and the Lion",
                "air_date": date(2026, 10, 25),
                "library_status": "watching",
            }
        ],
        tv_next_rows=[],
        anime_rows=[
            {
                "media_id": anime_id,
                "anilist_id": 16498,
                "display_title": "Attack on Titan",
                "cover_image": "/aot.jpg",
                "episodes": 12,
                "library_status": "watching",
            }
        ],
        anibridge_rows=[
            {
                "source_provider": "anilist",
                "source_id": "16498",
                "source_scope": None,
                "target_provider": "tmdb_show",
                "target_id": "1429",
                "target_scope": "s1",
                "source_start": 1,
                "source_end": 12,
                "target_segments": [{"start": 1, "end": 12}],
                "ratio": None,
            }
        ],
        stored_ep_rows=[
            {
                "tmdb_id": 1429,
                "season_number": 1,
                "episode_number": 4,
                "name": "The Night of the Closing Ceremony",
                "air_date": date(2026, 10, 22),
            }
        ],
    )

    res = await get_user_calendar(
        mock_session,  # type: ignore[arg-type]
        user_id,
        view="week",
        reference_date=date(2026, 10, 20),
        now_utc=now_utc,
    )

    assert isinstance(res, CalendarResponse)
    assert res.view == "week"
    assert res.timezone == "Europe/Zurich"
    assert res.start_date == date(2026, 10, 19)
    assert res.end_date == date(2026, 10, 25)

    # 3 total releases in this week:
    # 1. Anime Episode 4 on 2026-10-22 (TMDB via AniBridge, is_estimated=False)
    # 2. Movie Fight Club on 2026-10-23 (is_estimated=False)
    # 3. TV Game of Thrones S1E5 on 2026-10-25 (is_estimated=False)
    assert len(res.items) == 3

    anime_item = next(it for it in res.items if it.kind == "anime")
    assert anime_item.title == "Attack on Titan"
    assert anime_item.season_number == 1
    assert anime_item.episode_number == 4
    assert anime_item.episode_title == "The Night of the Closing Ceremony"
    assert anime_item.release_date == date(2026, 10, 22)
    assert anime_item.is_estimated is False
    assert anime_item.anilist_id == 16498
    assert anime_item.tmdb_id == 1429

    movie_item = next(it for it in res.items if it.kind == "movie")
    assert movie_item.title == "Fight Club"
    assert movie_item.release_date == date(2026, 10, 23)
    assert movie_item.is_estimated is False

    tv_item = next(it for it in res.items if it.kind == "tv")
    assert tv_item.title == "Game of Thrones"
    assert tv_item.season_number == 1
    assert tv_item.episode_number == 5
    assert tv_item.release_date == date(2026, 10, 25)
    assert tv_item.is_estimated is False

    # Day buckets should span exactly 7 days
    assert len(res.days) == 7
    thursday = next(d for d in res.days if d.date == date(2026, 10, 22))
    assert len(thursday.items) == 1
    assert thursday.items[0].id == anime_item.id


@pytest.mark.asyncio
async def test_get_user_calendar_list_view_returns_only_release_days() -> None:
    """Verify view='list' spans the target month but returns only days with releases (C-4, R62)."""
    user_id = uuid.uuid4()
    now_utc = datetime(2026, 10, 20, 10, 0, tzinfo=UTC)

    movie_id = uuid.uuid4()
    tv_id = uuid.uuid4()
    anime_id = uuid.uuid4()

    mock_session = _MockCalendarDbSession(
        user_timezone="Europe/Zurich",
        movie_rows=[
            {
                "media_id": movie_id,
                "tmdb_id": 550,
                "title": "Fight Club",
                "poster_path": "/poster.jpg",
                "release_date": date(2026, 10, 23),
                "library_status": "plan_to_watch",
            }
        ],
        tv_ep_rows=[
            {
                "media_id": tv_id,
                "tmdb_id": 1399,
                "show_name": "Game of Thrones",
                "poster_path": "/got.jpg",
                "season_number": 1,
                "episode_number": 5,
                "episode_name": "The Wolf and the Lion",
                "air_date": date(2026, 10, 25),
                "library_status": "watching",
            }
        ],
        tv_next_rows=[],
        anime_rows=[
            {
                "media_id": anime_id,
                "anilist_id": 16498,
                "display_title": "Attack on Titan",
                "cover_image": "/aot.jpg",
                "episodes": 12,
                "library_status": "watching",
            }
        ],
        anibridge_rows=[
            {
                "source_provider": "anilist",
                "source_id": "16498",
                "source_scope": None,
                "target_provider": "tmdb_show",
                "target_id": "1429",
                "target_scope": "s1",
                "source_start": 1,
                "source_end": 12,
                "target_segments": [{"start": 1, "end": 12}],
                "ratio": None,
            }
        ],
        stored_ep_rows=[
            {
                "tmdb_id": 1429,
                "season_number": 1,
                "episode_number": 4,
                "name": "The Night of the Closing Ceremony",
                "air_date": date(2026, 10, 22),
            }
        ],
    )

    res = await get_user_calendar(
        mock_session,  # type: ignore[arg-type]
        user_id,
        view="list",
        reference_date=date(2026, 10, 20),
        now_utc=now_utc,
    )

    assert isinstance(res, CalendarResponse)
    assert res.view == "list"
    assert res.start_date == date(2026, 10, 1)
    assert res.end_date == date(2026, 10, 31)
    assert len(res.items) == 3

    # List view must only include days that have at least one release
    assert len(res.days) == 3
    day_dates = [d.date for d in res.days]
    assert day_dates == [date(2026, 10, 22), date(2026, 10, 23), date(2026, 10, 25)]
    for day in res.days:
        assert len(day.items) > 0


# ===========================================================================
# 6. HTTP API Endpoint (GET /api/v1/calendar)
# ===========================================================================


@pytest.mark.asyncio
async def test_calendar_api_router_endpoint() -> None:
    """Verify GET /api/v1/calendar returns 200 with CalendarResponse schema."""
    user = User(
        id=uuid.uuid4(),
        email="user@example.com",
        display_name="Test User",
    )
    user.settings = UserSettings(user_id=user.id, timezone="Europe/Zurich")

    app = FastAPI()
    app.include_router(calendar_router, prefix="/api/v1")

    mock_session = _MockCalendarDbSession(user_timezone="Europe/Zurich")

    async def _mock_get_current_user() -> User:
        return user

    async def _mock_get_db() -> AsyncGenerator[Any, None]:
        yield mock_session

    from app.core.db import get_db_session

    app.dependency_overrides[get_current_user] = _mock_get_current_user
    app.dependency_overrides[get_db_session] = _mock_get_db

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.get("/api/v1/calendar", params={"view": "month", "date": "2026-10-20"})
        assert resp.status_code == status.HTTP_200_OK
        data = resp.json()
        assert data["view"] == "month"
        assert data["timezone"] == "Europe/Zurich"
        assert data["reference_date"] == "2026-10-20"
        assert "days" in data

        resp_list = await client.get(
            "/api/v1/calendar",
            params={"view": "list", "date": "2026-10-20"},
        )
        assert resp_list.status_code == status.HTTP_200_OK
        data_list = resp_list.json()
        assert data_list["view"] == "list"
        assert data_list["start_date"] == "2026-10-01"
        assert data_list["end_date"] == "2026-10-31"

        # Invalid range returns 400 Bad Request
        bad_resp = await client.get(
            "/api/v1/calendar",
            params={"start_date": "2026-10-20", "end_date": "2026-10-10"},
        )
        assert bad_resp.status_code == status.HTTP_400_BAD_REQUEST


# ===========================================================================
# 7. tmdb_refresh_library Daily vs. > 7 Days Logic
# ===========================================================================


@pytest.mark.asyncio
async def test_tmdb_refresh_library_daily_and_stale_selection() -> None:
    """Verify followed/airing refreshed daily and others refreshed only when > 7 days old."""
    now = datetime(2026, 10, 20, 4, 0, tzinfo=UTC)
    stale_date = now - timedelta(days=8)
    fresh_date = now - timedelta(days=2)

    followed_movie_id = uuid.uuid4()
    future_movie_id = uuid.uuid4()
    stale_movie_id = uuid.uuid4()
    fresh_movie_id = uuid.uuid4()

    followed_show_id = uuid.uuid4()
    airing_show_id = uuid.uuid4()
    stale_show_id = uuid.uuid4()
    fresh_show_id = uuid.uuid4()

    class _MockRefreshSession:
        async def __aenter__(self) -> _MockRefreshSession:
            return self

        async def __aexit__(self, *args: Any) -> None:
            pass

        async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> Any:
            s_str = str(stmt).lower()
            if "select distinct media_id" in s_str:
                return _MockTestResult([(followed_movie_id,), (followed_show_id,)])
            if "from movies" in s_str:
                return _MockTestResult(
                    [
                        (followed_movie_id, 101, date(2020, 1, 1), fresh_date),
                        (future_movie_id, 102, date(2026, 11, 1), fresh_date),
                        (stale_movie_id, 103, date(2020, 1, 1), stale_date),
                        (fresh_movie_id, 104, date(2020, 1, 1), fresh_date),
                    ]
                )
            if "from shows" in s_str:
                return _MockTestResult(
                    [
                        (followed_show_id, 201, "Ended", fresh_date),
                        (airing_show_id, 202, "Returning Series", fresh_date),
                        (stale_show_id, 203, "Ended", stale_date),
                        (fresh_show_id, 204, "Canceled", fresh_date),
                    ]
                )
            return _MockTestResult([])

    class _MockTestResult:
        def __init__(self, rows: list[Any]) -> None:
            self._rows = rows

        def all(self) -> list[Any]:
            return self._rows

    def mock_session_factory() -> _MockRefreshSession:
        return _MockRefreshSession()

    refreshed_tmdb_calls: list[tuple[str, int]] = []

    async def fake_ensure_stored(session: Any, kind: str, tmdb_id: int, **kwargs: Any) -> uuid.UUID:
        refreshed_tmdb_calls.append((kind, tmdb_id))
        return uuid.uuid4()

    with patch("app.screen.service.ensure_stored", side_effect=fake_ensure_stored):
        result = await run_tmdb_refresh_library(
            session_factory=mock_session_factory,  # type: ignore[arg-type]
            now=now,
        )

    # Movies refreshed:
    # - 101: followed (daily)
    # - 102: future release_date 2026-11-01 >= 2026-10-20 (daily)
    # - 103: fetched_at > 7 days old (stale)
    # - 104 (fresh, past, not followed) is SKIPPED
    assert (
        result["movies_refreshed"] == 3
    ), f"Expected 3 movies refreshed, got {result['movies_refreshed']}"

    # Shows refreshed:
    # - 201: followed (daily)
    # - 202: status 'Returning Series' (daily)
    # - 203: fetched_at > 7 days old (stale)
    # - 204 (fresh, canceled, not followed) is SKIPPED
    assert (
        result["shows_refreshed"] == 3
    ), f"Expected 3 shows refreshed, got {result['shows_refreshed']}"

    assert result["errors"] == 0
    refreshed_movie_ids = {tmdb_id for kind, tmdb_id in refreshed_tmdb_calls if kind == "movie"}
    refreshed_show_ids = {tmdb_id for kind, tmdb_id in refreshed_tmdb_calls if kind == "tv"}
    assert refreshed_movie_ids == {101, 102, 103}
    assert refreshed_show_ids == {201, 202, 203}
