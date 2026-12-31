"""Tracking of books, board games and video games on real Postgres (PRD §13)."""

from __future__ import annotations

import asyncio
import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.models import Media
from app.games.models import Game
from app.tracking.models import WatchEvent

pytestmark = pytest.mark.docker

SessionMaker = async_sessionmaker[AsyncSession]
Titles = dict[str, Media]


class Api:
    """Short calls to the tracking endpoints for one user."""

    def __init__(self, client: httpx.AsyncClient, headers: dict[str, str]) -> None:
        self.client = client
        self.headers = headers

    async def call(self, method: str, path: str, **json: Any) -> httpx.Response:
        body = json or None
        return await self.client.request(
            method, f"/api/v1{path}", headers=self.headers, json=body
        )

    async def save(self, media: Media, **fields: Any) -> httpx.Response:
        return await self.call("PUT", "/library", media_id=str(media.id), **fields)

    async def log(self, media: Media, **fields: Any) -> httpx.Response:
        return await self.call("POST", "/watch-events", media_id=str(media.id), **fields)

    async def state(self, media: Media) -> dict[str, Any]:
        response = await self.call("GET", f"/tracking/{media.id}")
        assert response.status_code == 200
        result: dict[str, Any] = response.json()
        return result

    async def status(self, media: Media) -> str | None:
        entry = (await self.state(media))["library_entry"]
        return entry and entry["status"]


@pytest.fixture
def api(async_client: httpx.AsyncClient, user_headers: dict[str, str]) -> Api:
    return Api(async_client, user_headers)


@pytest.mark.parametrize(
    "values",
    [
        {"kind": "book", "bgg_id": 1},
        {"kind": "book", "openlibrary_id": "OL1W", "igdb_id": 1},
        {"kind": "boardgame", "igdb_id": 1},
        {"kind": "game", "tmdb_id": 1},
        {"kind": "game"},
        {"kind": "movie", "tmdb_id": 1, "igdb_id": 1},
        {"kind": "comic"},
    ],
)
async def test_media_with_wrong_provider_id_is_rejected(
    db_session: AsyncSession, values: dict[str, Any]
) -> None:
    db_session.add(Media(title="X", **values))
    with pytest.raises(IntegrityError):
        await db_session.flush()


@pytest.mark.parametrize("name", ["book", "game"])
async def test_marking_finished_logs_today_once(
    api: Api, sample_titles: Titles, name: str
) -> None:
    media = sample_titles[name]
    assert (await api.save(media, status="completed")).status_code == 200
    events = (await api.state(media))["watch_events"]
    assert len(events) == 1
    logged = datetime.fromisoformat(events[0]["watched_at"])
    assert datetime.now(UTC) - logged < timedelta(minutes=1)

    # Same status again, and correcting a slip on the same day: no second finish
    await api.save(media, status="completed")
    await api.save(media, status="watching")
    await api.save(media, status="completed")
    state = await api.state(media)
    assert len(state["watch_events"]) == 1
    assert state["library_entry"]["play_count"] == 1


async def test_finishing_a_reread_logs_again(
    api: Api, sample_titles: Titles, session_factory: SessionMaker
) -> None:
    book = sample_titles["book"]
    await api.save(book, status="completed")
    async with session_factory() as session:
        last_week = datetime.now(UTC) - timedelta(days=7)
        await session.execute(
            update(WatchEvent).values(created_at=last_week, watched_at=last_week)
        )
        await session.commit()

    await api.save(book, status="dropped")
    await api.save(book, status="completed")
    assert (await api.state(book))["library_entry"]["play_count"] == 1
    await api.save(book, status="watching")
    await api.save(book, status="completed")
    assert (await api.state(book))["library_entry"]["play_count"] == 2


@pytest.mark.parametrize("name", ["book", "boardgame", "game"])
async def test_double_tap_saves_once(api: Api, sample_titles: Titles, name: str) -> None:
    media = sample_titles[name]
    responses = await asyncio.gather(*(api.save(media, status="completed") for _ in range(5)))
    assert [r.status_code for r in responses] == [200] * 5
    assert len((await api.state(media))["watch_events"]) == (0 if name == "boardgame" else 1)


async def test_half_typed_years_are_rejected(api: Api, sample_titles: Titles) -> None:
    book = sample_titles["book"]
    for value in ("0001-01-01T00:00:00Z", "0002-12-24T10:00:00Z", "9999-12-31T23:59:59Z"):
        assert (await api.log(book, watched_at=value)).status_code == 422
    event = (await api.log(book, watched_at="1999-12-31T12:00:00Z")).json()
    path = f"/watch-events/{event['id']}"
    edited = await api.call("PATCH", path, watched_at="0001-01-01T00:00:00Z")
    assert edited.status_code == 422
    assert (await api.call("GET", "/stats")).status_code == 200


async def test_board_game_played_logs_nothing(api: Api, sample_titles: Titles) -> None:
    game = sample_titles["boardgame"]
    await api.save(game, status="completed")
    state = await api.state(game)
    assert state["library_entry"]["status"] == "completed"
    assert state["watch_events"] == []


@pytest.mark.parametrize(
    ("name", "before", "after"),
    [
        ("book", None, "completed"),
        ("book", "watching", "completed"),
        ("game", "dropped", "completed"),
        ("boardgame", None, "completed"),
        ("boardgame", "plan_to_watch", "completed"),
        ("boardgame", "watching", "watching"),
    ],
)
async def test_logging_a_finish_sets_the_status(
    api: Api, sample_titles: Titles, name: str, before: str | None, after: str
) -> None:
    media = sample_titles[name]
    if before:
        await api.save(media, status=before)
    assert (await api.log(media)).status_code == 201
    assert await api.status(media) == after


@pytest.mark.parametrize("name", ["book", "boardgame", "game"])
async def test_removing_the_last_event_keeps_the_entry(
    api: Api, sample_titles: Titles, name: str
) -> None:
    media = sample_titles[name]
    event = (await api.log(media)).json()
    assert (await api.call("DELETE", f"/watch-events/{event['id']}")).status_code == 204
    assert await api.status(media) == "completed"

    await api.log(media, unknown_date=True)
    await api.log(media, unknown_date=True)
    removed = await api.call("POST", "/watch-events/unwatch", media_id=str(media.id))
    assert removed.status_code == 200
    state = await api.state(media)
    assert state["library_entry"]["status"] == "completed"
    assert state["watch_events"] == []


@pytest.mark.parametrize("name", ["book", "boardgame", "game"])
async def test_positions_are_rejected(api: Api, sample_titles: Titles, name: str) -> None:
    media = sample_titles[name]
    body = {"season_number": 1, "episode_number": 1}
    assert (await api.log(media, **body)).status_code == 422
    rating = await api.call("PUT", "/ratings", media_id=str(media.id), rating=8, **body)
    assert rating.status_code == 422
    bulk = await api.call(
        "POST", "/watch-events/bulk", items=[{"media_id": str(media.id), "episode_number": 1}]
    )
    assert bulk.status_code == 422
    assert await api.status(media) is None


async def test_first_rating_adds_the_title(api: Api, sample_titles: Titles) -> None:
    book = sample_titles["book"]
    rated = await api.call("PUT", "/ratings", media_id=str(book.id), rating=9)
    assert rated.status_code == 200
    state = await api.state(book)
    assert state["title_rating"] == 9
    assert state["library_entry"]["status"] == "completed"
    assert state["library_entry"]["is_followed"] is False


async def test_hours_and_platform_only_for_video_games(
    api: Api, sample_titles: Titles
) -> None:
    game = sample_titles["game"]
    saved = (await api.save(game, status="watching", hours_played=12.5, platform=" PC ")).json()
    assert (saved["hours_played"], saved["platform"]) == (12.5, "PC")
    # Other changes keep them, empty values clear them
    assert (await api.save(game, notes="Co-op")).json()["hours_played"] == 12.5
    cleared = (await api.save(game, hours_played=None, platform="")).json()
    assert (cleared["hours_played"], cleared["platform"]) == (None, None)
    assert (await api.save(game, hours_played=-1)).status_code == 422

    assert (await api.save(sample_titles["book"], hours_played=3)).status_code == 422
    assert (await api.save(sample_titles["boardgame"], platform="PC")).status_code == 422


async def test_ownership_is_separate_from_the_status(
    api: Api, sample_titles: Titles, sample_catalog_media: Titles
) -> None:
    boardgame, book, game = (sample_titles[name] for name in ("boardgame", "book", "game"))
    # A new title is not owned; owning one doesn't say that it was played
    owned = (await api.save(boardgame, ownership="owned")).json()
    assert (owned["ownership"], owned["status"]) == ("owned", "plan_to_watch")
    assert (await api.save(book, status="watching")).json()["ownership"] == "none"
    await api.save(game, status="completed", ownership="wishlist")
    await api.save(sample_catalog_media["movie"], status="completed")

    # Other changes keep it
    assert (await api.save(boardgame, status="completed")).json()["ownership"] == "owned"
    await api.log(boardgame)
    entry = (await api.state(boardgame))["library_entry"]
    assert (entry["ownership"], entry["status"]) == ("owned", "completed")

    for value, titles in {"owned": {"Catan"}, "wishlist": {"Portal 2"}, "none": {"Dune"}}.items():
        found = (await api.call("GET", f"/library?ownership={value}")).json()["items"]
        assert {i["title"] for i in found} == titles
    assert (await api.call("GET", "/library?kind=book&ownership=owned")).json()["items"] == []

    exported = await api.call("GET", "/me/export?format=csv")
    rows = {row["title"]: row["ownership"] for row in csv.DictReader(io.StringIO(exported.text))}
    assert (rows["Catan"], rows["Dune"]) == ("owned", "none")

    assert (await api.save(boardgame, ownership="none")).json()["ownership"] == "none"
    assert (await api.save(boardgame, ownership="lent")).status_code == 422
    for name in ("movie", "tv", "anime"):
        response = await api.save(sample_catalog_media[name], ownership="owned")
        assert response.status_code == 422, name


async def test_unreleased_game_is_planned_and_followed(
    api: Api, sample_titles: Titles
) -> None:
    game = sample_titles["future_game"]
    assert (await api.save(game, status="completed")).status_code == 422
    assert (await api.log(game)).status_code == 422
    assert (await api.save(game, status="plan_to_watch")).json()["is_followed"] is True
    # A manual unfollow is kept
    await api.save(game, is_followed=False)
    assert (await api.save(game, status="plan_to_watch")).json()["is_followed"] is False

    released = await api.save(sample_titles["game"], status="plan_to_watch")
    assert released.json()["is_followed"] is False
    for name in ("book", "boardgame"):
        assert (await api.save(sample_titles[name], is_followed=True)).status_code == 422


async def test_followed_game_is_in_the_calendar(
    api: Api, sample_titles: Titles, session_factory: SessionMaker
) -> None:
    game = sample_titles["future_game"]
    await api.save(game, status="plan_to_watch")
    release = date(2026, 5, 20)
    path = "/calendar?view=list&date=2026-05-01"
    assert (await api.call("GET", path)).json()["items"] == []
    async with session_factory() as session:
        await session.execute(
            update(Game).where(Game.igdb_id == 999).values(first_release_date=release)
        )
        await session.commit()
    items = (await api.call("GET", path)).json()["items"]
    assert [(i["kind"], i["external_id"], i["release_date"]) for i in items] == [
        ("game", "999", "2026-05-20")
    ]
    assert items[0]["can_mark_watched"] is False
    # A followed game can still be unfollowed after its release
    assert (await api.save(game, is_followed=False)).json()["is_followed"] is False
    assert (await api.call("GET", path)).json()["items"] == []


async def test_lists_library_history_and_export(api: Api, sample_titles: Titles) -> None:
    for name in ("book", "boardgame", "game"):
        await api.log(sample_titles[name])
    lists = (await api.call("GET", "/lists")).json()
    favourites = next(item["id"] for item in lists if item["kind"] == "favourites")
    book = sample_titles["book"]
    added = await api.call("POST", f"/lists/{favourites}/items", media_id=str(book.id))
    assert added.json()["external_id"] == "OL893415W"

    library = (await api.call("GET", "/library?sort_by=title&sort_dir=asc")).json()["items"]
    assert [(i["kind"], i["external_id"], i["title"]) for i in library] == [
        ("boardgame", "13", "Catan"),
        ("book", "OL893415W", "Dune"),
        ("game", "72", "Portal 2"),
    ]
    assert library[2]["poster_path"].endswith("/co1rs4.jpg")
    only_books = (await api.call("GET", "/library?kind=book&q=dun")).json()["items"]
    assert [i["title"] for i in only_books] == ["Dune"]
    two_kinds = (await api.call("GET", "/library?kind=book&kind=game")).json()["items"]
    assert {i["title"] for i in two_kinds} == {"Dune", "Portal 2"}
    assert (await api.call("GET", "/library?kind=comic")).status_code == 422
    history = (await api.call("GET", "/watch-events?kind=boardgame")).json()["items"]
    assert [(i["title"], i["external_id"]) for i in history] == [("Catan", "13")]

    exported = await api.call("GET", "/me/export?format=csv")
    rows = {row["title"]: row for row in csv.DictReader(io.StringIO(exported.text))}
    assert rows["Dune"]["external_id"] == "OL893415W"
    assert rows["Dune"]["play_count"] == "1"

    left = (await api.call("GET", "/library/time-left")).json()
    assert left["items"] == []


async def test_stats_keep_the_sections_apart(
    api: Api, sample_titles: Titles, sample_catalog_media: Titles
) -> None:
    await api.log(sample_catalog_media["movie"], watched_at="2024-01-02T20:00:00Z")
    before = (await api.call("GET", "/stats")).json()

    await api.log(sample_titles["book"], watched_at="2023-12-31T23:30:00Z")  # 2024 in Zurich
    await api.log(sample_titles["book"], unknown_date=True)
    await api.log(sample_titles["game"])
    await api.save(sample_titles["game"], hours_played=8.5)
    await api.call("PUT", "/ratings", media_id=str(sample_titles["book"].id), rating=9)
    after = (await api.call("GET", "/stats")).json()

    sections = {s["section"]: s for s in after.pop("title_sections")}
    before.pop("title_sections")
    assert after == before

    assert sections["book"]["by_year"] == [{"year": 2024, "count": 1}]
    assert sections["book"]["events"] == 2
    assert sections["book"]["average_rating"] == 9.0
    assert sections["game"]["hours_played"] == 8.5
    assert sections["game"]["events_this_year"] == 1
    assert sections["boardgame"]["titles"] == 0


async def test_other_user_sees_nothing(
    api: Api,
    async_client: httpx.AsyncClient,
    second_user_headers: dict[str, str],
    sample_titles: Titles,
) -> None:
    game = sample_titles["game"]
    await api.save(game, status="completed", hours_played=5, notes="mine", ownership="owned")
    event = (await api.state(game))["watch_events"][0]["id"]

    other = Api(async_client, second_user_headers)
    state = await other.state(game)
    assert state["library_entry"] is None
    assert state["watch_events"] == []
    assert (await other.call("GET", "/library")).json()["items"] == []
    assert (await other.call("DELETE", f"/watch-events/{event}")).status_code == 404
    sections = (await other.call("GET", "/stats")).json()["title_sections"]
    assert all(s["titles"] == 0 and s["hours_played"] is None for s in sections)


async def test_quick_add_needs_a_known_id(api: Api, sample_titles: Titles) -> None:
    async def quick(**body: Any) -> httpx.Response:
        return await api.call("POST", "/library/quick", status="plan_to_watch", **body)

    added = await quick(kind="boardgame", external_id="13")
    assert added.json()["title"] == "Catan"
    assert (await quick(kind="boardgame", external_id="14")).status_code == 404
    assert (await quick(kind="boardgame")).status_code == 400
    for bad in ("OL1M", "../x", "0", "99999999999", "1;x"):
        assert (await quick(kind="book", external_id=bad)).status_code in (400, 422)
        assert (await quick(kind="game", external_id=bad)).status_code in (400, 422)
    assert (await api.call("GET", f"/tracking/{uuid.uuid4()}")).status_code == 404
