"""What background jobs and slow or broken external APIs leave behind."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import worker
from app.boardgames import job as boardgame_job
from app.calendar import anime as calendar_anime
from app.catalog.models import Media
from app.core.jobs import LeaseLostError, finish_job, update_heartbeat
from app.core.jobs.models import Job
from app.games.service import MAX_EXCLUDED_IDS, list_games
from app.ingestion.anibridge import job as anibridge_job
from app.ingestion.anilist import job as anilist_job
from app.ingestion.mal import upload as mal_upload
from app.ingestion.models import IngestionRun
from app.screen.client import TmdbApiClient, TmdbApiError
from app.screen.models import Episode, ImdbTmdbMap, Show
from app.screen.posters import resolve_imdb_posters_with_status
from app.stats.aggregators import group_days
from app.tracking.models import LibraryEntry
from app.users.models import User

pytestmark = pytest.mark.docker

type Maker = async_sessionmaker[AsyncSession]


@pytest.mark.parametrize("name", ["anilist", "anibridge", "boardgames", "mal"])
async def test_cancelled_job_ends_its_run_and_keeps_the_file(
    session_factory: Maker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    path = tmp_path / "upload"
    path.write_text("x")
    started = asyncio.Event()

    async def hang(*_: Any, **__: Any) -> None:
        started.set()
        await asyncio.sleep(60)

    payload = {"stored_path": str(path)}
    runs: dict[str, tuple[Any, str, Callable[[], Awaitable[Any]]]] = {
        "anilist": (anilist_job, "_run_kaggle_seed", lambda: anilist_job.run_anilist_ingest(
            uuid.uuid4(), payload, session_factory=session_factory)),
        "anibridge": (anibridge_job, "_download_mappings_json",
                      lambda: anibridge_job.run_anibridge_sync(
                          uuid.uuid4(), {}, session_factory=session_factory)),
        "boardgames": (boardgame_job, "_write_games", lambda: boardgame_job.run_boardgame_import(
            uuid.uuid4(), payload, session_factory=session_factory)),
        "mal": (mal_upload, "upsert_mal_stats_batch", lambda: mal_upload.run_mal_upload(
            uuid.uuid4(), path, session_factory=session_factory)),
    }
    module, step, run = runs[name]
    monkeypatch.setattr(module, step, hang)
    monkeypatch.setattr(boardgame_job, "read_boardgame_csv", lambda *_: iter([[{"bgg_id": 1}]]))
    monkeypatch.setattr(mal_upload, "iter_mal_csv", lambda *_: iter([([{"mal_id": 1}], 0)]))

    task = asyncio.ensure_future(run())
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with session_factory() as session:
        stored = (await session.scalars(select(IngestionRun))).one()
    assert (stored.source, stored.status) == (name, "failed")
    assert stored.finished_at is not None and "Interrupted" in (stored.log_tail or "")
    assert path.exists()


async def test_finished_job_keeps_its_result(session_factory: Maker) -> None:
    token = uuid.uuid4()
    async with session_factory() as session:
        job = Job(type="mal_sync", lane="bulk", status="running", lease_token=token, attempts=1)
        session.add(job)
        await session.flush()
        await finish_job(session, job.id, token)
        with pytest.raises(LeaseLostError):
            await finish_job(session, job.id, token, status="failed")
        with pytest.raises(LeaseLostError):
            await update_heartbeat(session, job.id, token)


def test_late_scheduler_still_starts_the_daily_jobs() -> None:
    scheduler = worker.setup_scheduler()
    try:
        for job_type in worker.SCHEDULED_JOBS_SPEC:
            assert scheduler.get_job(f"job_{job_type.value}").misfire_grace_time == 600
    finally:
        scheduler.remove_all_jobs()


async def _get(
    monkeypatch: pytest.MonkeyPatch, *answers: httpx.Response
) -> tuple[Any, list[float]]:
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("app.screen.client.asyncio.sleep", sleep)
    queue = list(answers)
    transport = httpx.MockTransport(lambda _: queue.pop(0))
    async with httpx.AsyncClient(transport=transport, base_url="https://tmdb.test") as http:
        return await TmdbApiClient("k", http_client=http)._request("/x"), sleeps


async def test_tmdb_waits_a_limited_time_and_reports_unreadable_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    busy = httpx.Response(429, headers={"Retry-After": "3600"})
    assert await _get(monkeypatch, busy, httpx.Response(200, json={"id": 1})) == ({"id": 1}, [10.0])
    for answer in (httpx.Response(200, text="<html>"), httpx.Response(200, json=[1])):
        with pytest.raises(TmdbApiError, match="unreadable"):
            await _get(monkeypatch, answer)


async def test_posters_stop_at_the_deadline_and_ask_again(db_session: AsyncSession) -> None:
    """AN-SEG-1: without an answer about its keywords a title is not stored as "no anime"."""
    client = MagicMock()

    async def find(tconst: str, **_: Any) -> dict[str, Any]:
        if tconst == "tt0000002":
            await asyncio.sleep(30)
        return {"movie_results": [{"id": 1, "vote_average": 7.0, "genre_ids": [18]}]}

    async def details(*_: Any, **__: Any) -> dict[str, Any]:
        await asyncio.sleep(30)
        return {}

    client.find_by_external_id = find
    client.fetch_details = details
    start = time.monotonic()
    posters, failed = await resolve_imdb_posters_with_status(
        db_session, ["tt0000001", "tt0000002"], section="movie", tmdb_client=client,
        deadline=start + 0.2,
    )
    assert time.monotonic() - start < 5
    assert failed == {"tt0000001", "tt0000002"}
    assert all(poster.tmdb_id is None for poster in posters.values())
    assert (await db_session.scalars(select(ImdbTmdbMap))).all() == []


async def test_calendar_asks_tmdb_only_about_unknown_shows(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored show without an episode in the window is known; slow answers don't hold it up."""
    media = Media(kind="tv", title="Stored", tmdb_id=1)
    db_session.add(media)
    await db_session.flush()
    db_session.add(Show(media_id=media.id, tmdb_id=1, name="Stored"))
    await db_session.flush()
    window = (date(2026, 5, 1), date(2026, 5, 31))
    for number, day in ((1, date(2020, 1, 1)), (2, date(2026, 5, 31))):
        db_session.add(
            Episode(show_media_id=media.id, season_number=1, episode_number=number, air_date=day)
        )
    await db_session.flush()
    asked: list[int] = []

    async def fetch(_client: Any, tmdb_id: int, **_: Any) -> dict[Any, Any]:
        asked.append(tmdb_id)
        if tmdb_id == 3:
            await asyncio.sleep(30)
        return {(1, 1): ("2026-05-02", "New")}

    monkeypatch.setattr(calendar_anime, "fetch_tmdb_episode_dates", fetch)
    monkeypatch.setattr(calendar_anime, "TMDB_DEADLINE_SECONDS", 0.2)
    found = await calendar_anime._load_air_dates(db_session, {1, 2, 3}, window, MagicMock())
    assert set(found) == {(1, 1, 2), (2, 1, 1)}
    assert sorted(asked) == [2, 3]

    asked.clear()
    june = (date(2026, 6, 1), date(2026, 6, 30))
    assert await calendar_anime._load_air_dates(db_session, {1}, june, MagicMock()) == {}
    assert asked == []


async def test_large_game_library_stays_out_of_discover(
    db_session: AsyncSession, sample_user: User
) -> None:
    count = MAX_EXCLUDED_IDS + 1
    games = [Media(kind="game", title=f"G{i}", igdb_id=i) for i in range(1, count + 1)]
    db_session.add_all(games)
    await db_session.flush()
    db_session.add_all(
        LibraryEntry(user_id=sample_user.id, media_id=game.id, status="completed")
        for game in games
    )
    await db_session.flush()
    oldest = MagicMock(igdb_id=1, is_adult=False)
    client = MagicMock(fetch_games=AsyncMock(return_value=[oldest]))
    page = await list_games(
        db_session, sample_user.id, exclude_statuses=["completed"], client=client
    )
    assert page.items == []
    (excluded,) = [c for c in client.fetch_games.await_args.args[0] if c.startswith("id != ")]
    assert excluded.count(",") == MAX_EXCLUDED_IDS - 1
    assert "(1," not in excluded


def test_impossible_watch_date_does_not_stall_the_stats() -> None:
    day = datetime.now(UTC).date()
    values = {"movie": 1, "tv": 0, "anime": 0, "events": 1}
    years = group_days({date(1, 1, 1): values, day: values}, lambda d: str(d.year), day)
    assert years["1"]["movie"] == years[str(day.year)]["movie"] == 1
    assert "1500" not in years and years[str(day.year - 1)]["events"] == 0
    assert list(group_days({day - timedelta(days=1): values}, str, day)) == [
        str(day - timedelta(days=1)), str(day)
    ]
