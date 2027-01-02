"""Stremio and Nuvio sync (PRD §14)."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.anime.models import AnimeEntry
from app.catalog.anibridge import AniBridgeDatasetMeta, AniBridgeMapping
from app.catalog.models import Media
from app.core.cache import cinemeta_videos_cache
from app.core.jobs import Job, JobType
from app.imports.titles import TitleRef, _prewarm_details, resolve_titles
from app.main import app
from app.screen.client import TmdbApiError
from app.sync import job as sync_job
from app.sync.cinemeta import CinemetaClient
from app.sync.engine import open_account, sync_connection
from app.sync.ledger import ConnectionChangedError, Ledger
from app.sync.models import SyncConnection, SyncItem
from app.sync.nuvio import NuvioClient, Tokens
from app.sync.router import get_http
from app.sync.stremio import read_watched, write_watched
from app.tracking.models import LibraryEntry, WatchEvent
from app.users.models import User

from .sync_fakes import FakeServices, FakeTmdb, iso, millis
from .test_trakt_anime_import import _mapping

pytestmark = pytest.mark.docker

API = "/api/v1/connections"
NOW = datetime.now(UTC).replace(microsecond=0)
MOVIE, SHOW, RUNNING = "tt0000001", "tt0000002", "tt0000003"
ANIME, ANIME_FILM = "tt0000004", "tt0000005"
Row = tuple[str, int | None, int | None, str | None, str]


class App:
    """The app as a user and the worker see it."""

    def __init__(
        self,
        client: httpx.AsyncClient,
        factory: async_sessionmaker[AsyncSession],
        headers: dict[str, str],
        services: FakeServices,
        tmdb: FakeTmdb,
    ) -> None:
        self.client, self.factory, self.headers = client, factory, headers
        self.services, self.tmdb = services, tmdb

    async def call(self, method: str, path: str = "", status: int = 200, **json: Any) -> Any:
        response = await self.client.request(
            method, f"{API}{path}", headers=self.headers, json=json or None
        )
        assert response.status_code == status, response.text
        return response.json() if response.content else None

    async def connect_stremio(self, email: str = "me@example.com") -> dict[str, Any]:
        self.services.link_key = f"key-of-{email}"
        self.services.sessions[self.services.link_key] = {"_id": f"id-{email}", "email": email}
        answer = await self.call("POST", "/stremio", code="AB12")
        connection: dict[str, Any] = answer["connection"]
        return connection

    async def connect_nuvio(self) -> dict[str, Any]:
        password = self.services.password
        connection: dict[str, Any] = await self.call(
            "POST", "/nuvio", email="me@example.com", password=password
        )
        return connection

    async def work(self) -> None:
        """Run the queued job like the worker does."""
        await sync_job.run_remote_sync(
            uuid.uuid4(), {}, session_factory=self.factory, tmdb_client=self.tmdb  # type: ignore[arg-type]
        )
        async with self.factory() as session:
            await session.execute(delete(Job))
            await session.commit()

    async def sync(self, service: str = "stremio") -> dict[str, Any]:
        await self.call("POST", f"/{service}/sync")
        return await self.finish(service)

    async def auto_sync(self, service: str = "stremio") -> dict[str, Any]:
        """Let the next automatic sync happen now."""
        async with self.factory() as session:
            await session.execute(update(SyncConnection).values(next_sync_at=NOW))
            await session.commit()
        return await self.finish(service)

    async def finish(self, service: str = "stremio") -> dict[str, Any]:
        await self.work()
        items = (await self.call("GET"))["items"]
        found: dict[str, Any] = next(item for item in items if item["service"] == service)
        return found

    async def watches(self) -> list[Row]:
        """Return (title, season, episode, date, source) of every stored watch."""
        async with self.factory() as session:
            rows = await session.execute(
                select(
                    Media.title, WatchEvent.season_number, WatchEvent.episode_number,
                    WatchEvent.watched_at, WatchEvent.source,
                )
                .join(Media, Media.id == WatchEvent.media_id)
                .order_by(
                    Media.title, WatchEvent.season_number, WatchEvent.episode_number,
                    WatchEvent.watched_at,
                )
            )
            return [
                (title, season, episode, iso(date.astimezone(UTC)) if date else None, source)
                for title, season, episode, date, source in rows
            ]

    async def positions(self) -> list[tuple[str, int | None, int | None]]:
        return [row[:3] for row in await self.watches()]

    async def library(self) -> dict[str, tuple[str, bool]]:
        async with self.factory() as session:
            rows = await session.execute(
                select(Media.title, LibraryEntry.status, LibraryEntry.is_followed).join(
                    Media, Media.id == LibraryEntry.media_id
                )
            )
            return {title: (status, followed) for title, status, followed in rows}

    async def media_id(self, title: str) -> uuid.UUID:
        async with self.factory() as session:
            found = await session.scalar(select(Media.id).where(Media.title == title))
            assert found is not None
            return found

    async def log(
        self, media_id: uuid.UUID, season: int | None = None, episode: int | None = None,
        at: datetime = NOW,
    ) -> None:
        """Log a watch in the app itself."""
        response = await self.client.post(
            "/api/v1/watch-events",
            headers=self.headers,
            json={
                "media_id": str(media_id), "season_number": season, "episode_number": episode,
                "watched_at": iso(at),
            },
        )
        assert response.status_code in (200, 201), response.text


@pytest_asyncio.fixture
async def catalogue(db_session: AsyncSession) -> None:
    """Anime: a show whose second TMDB season is seasons 2 and 3 on TVDB, and a film."""
    for anilist_id, title, episodes in [
        (101, "Walls", 12), (102, "Walls 2", 6), (103, "Walls 3", 6), (150, "Walls Film", 1),
    ]:
        media = Media(kind="anime", anilist_id=anilist_id, title=title)
        db_session.add(media)
        await db_session.flush()
        db_session.add(
            AnimeEntry(
                media_id=media.id, anilist_id=anilist_id, anilist_url="x", title_english=title,
                episodes=episodes, status="FINISHED", genres=[], studios=[], synonyms=[],
                is_adult=False,
            )
        )
    for mapping in [
        ("anilist:101", "1-12", "tmdb_show:5001:s1", "1-12"),
        ("anilist:102", "1-6", "tmdb_show:5001:s2", "1-6"),
        ("anilist:103", "1-6", "tmdb_show:5001:s2", "7-12"),
        ("anilist:101", "1-12", "tvdb_show:81:s1", "1-12"),
        ("anilist:102", "1-6", "tvdb_show:81:s2", "1-6"),
        ("anilist:103", "1-6", "tvdb_show:81:s3", "1-6"),
        ("anilist:150", "1", "tmdb_movie:6001", "1"),
        ("tvdb_show:81:s1", "1-12", "anilist:101", "1-12"),
    ]:
        db_session.add(_mapping(*mapping))
    db_session.add(
        AniBridgeDatasetMeta(
            id=1, schema_version="3", dataset_version="1", source_url="x", entry_count=8,
            updated_at=NOW - timedelta(days=2),
        )
    )
    await db_session.commit()


@pytest_asyncio.fixture
async def me(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    sample_user: User,
    user_headers: dict[str, str],
    catalogue: None,
    clean_provider_caches: None,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[App, None]:
    services, tmdb = FakeServices(), FakeTmdb()
    tmdb.add("movie", 1, "Movie", MOVIE)
    tmdb.add("tv", 2, "Show", SHOW, seasons={0: 2, 1: 3, 2: 3})
    tmdb.add("tv", 3, "Running", RUNNING, seasons={1: 4}, status="Returning Series")
    tmdb.add("tv", 5001, "Walls", ANIME, seasons={1: 12, 2: 12}, is_anime=True)
    tmdb.add("movie", 6001, "Walls Film", ANIME_FILM, is_anime=True)
    services.add_series(SHOW, "Show", {0: 2, 1: 3, 2: 3})
    services.add_series(RUNNING, "Running", {1: 4})
    services.add_series(ANIME, "Walls", {1: 12, 2: 6, 3: 6})

    async def get_fake_http() -> AsyncGenerator[httpx.AsyncClient, None]:
        async with services.client() as http:
            yield http

    async def no_wait(self: Any) -> None:
        return None

    monkeypatch.setattr(sync_job, "open_http", services.client)
    monkeypatch.setattr("app.core.upstream.RequestSpacer.wait", no_wait)
    app.dependency_overrides[get_http] = get_fake_http
    yield App(async_client, session_factory, user_headers, services, tmdb)
    app.dependency_overrides.pop(get_http, None)


# ---------------------------------------------------------------------------
# Connecting and status (SY-1, SY-8)
# ---------------------------------------------------------------------------
async def test_connect_stremio_by_link(me: App) -> None:
    assert await me.call("GET") == {"items": []}
    link = await me.call("POST", "/stremio/link")
    assert link == {"code": "AB12", "link": "https://link.stremio.com/AB12"}
    assert await me.call("POST", "/stremio", code="AB12") == {"connection": None}
    assert await me.call("GET") == {"items": []}

    connection = await me.connect_stremio()
    assert (connection["account_name"], connection["status"]) == ("me@example.com", "waiting")
    assert connection["send_changes"] is False
    async with me.factory() as session:
        assert await session.scalar(select(Job.type)) == JobType.REMOTE_SYNC.value
    connection = await me.finish()
    assert connection["status"] == "ok" and connection["last_synced_at"]
    assert "key-of" not in str(await me.call("GET"))


async def test_connect_nuvio_with_password(me: App) -> None:
    answer = await me.call("POST", "/nuvio", 422, email="me@example.com", password="wrong")
    assert "doesn't accept" in str(answer)
    assert "wrong" not in str(answer)
    connection = await me.connect_nuvio()
    assert (connection["service"], connection["profile_id"]) == ("nuvio", 1)
    assert (await me.finish("nuvio"))["status"] == "ok"
    async with me.factory() as session:
        saved = await session.scalar(select(SyncConnection.credentials))
    assert me.services.password not in str(saved)
    assert "refresh-" not in str(await me.call("GET"))


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/stremio", {"code": "../../x"}),
        ("/stremio", {}),
        ("/nuvio", {"email": "no address", "password": "x"}),
        ("/nuvio", {"email": "me@example.com", "password": ""}),
    ],
)
async def test_bad_input_is_refused(me: App, path: str, body: dict[str, Any]) -> None:
    await me.call("POST", path, 422, **body)
    assert me.services.calls == []


async def test_service_down_while_connecting(me: App) -> None:
    me.services.down = {"link.stremio.com", "api.nuvio.tv"}
    await me.call("POST", "/stremio/link", 502)
    await me.call("POST", "/nuvio", 502, email="me@example.com", password="x")
    assert await me.call("GET") == {"items": []}


async def test_unknown_connection(me: App) -> None:
    await me.call("POST", "/stremio/sync", 404)
    await me.call("PATCH", "/nuvio", 404, send_changes=True)
    await me.call("DELETE", "/nuvio", 404)
    await me.call("POST", "/plex/sync", 422)


async def test_users_never_see_each_others_accounts(
    me: App, second_user: User, second_user_headers: dict[str, str]
) -> None:
    await me.connect_stremio()
    me.services.add_item(MOVIE, "movie", "Movie", changed=NOW, timesWatched=1)
    await me.finish()
    other = App(me.client, me.factory, second_user_headers, me.services, me.tmdb)
    assert await other.call("GET") == {"items": []}
    for method, path in [("POST", "/stremio/sync"), ("PATCH", "/stremio"), ("DELETE", "/stremio")]:
        await other.call(method, path, 404, **({"send_changes": True} if method == "PATCH" else {}))
    async with me.factory() as session:
        owners = set(await session.scalars(select(WatchEvent.user_id)))
    assert second_user.id not in owners and len(owners) == 1


# ---------------------------------------------------------------------------
# Stremio -> app
# ---------------------------------------------------------------------------
async def test_stremio_history_and_library(me: App) -> None:
    played = NOW - timedelta(days=2)
    fake = me.services
    fake.add_item(MOVIE, "movie", "Movie", changed=played, timesWatched=1, lastWatched=iso(played))
    fake.watch_in_stremio(SHOW, "Show", [(1, 1), (1, 2), (1, 3)], played)
    fake.add_item(RUNNING, "series", "Running", changed=played)
    await me.connect_stremio()
    connection = await me.finish()

    assert connection["last_result"] == {"watches": 4, "titles": 3, "sent": 0}
    assert (connection["title_count"], connection["problem_count"]) == (3, 0)
    assert await me.watches() == [
        ("Movie", None, None, iso(played), "stremio"),
        ("Show", 1, 1, None, "stremio"),
        ("Show", 1, 2, None, "stremio"),
        ("Show", 1, 3, iso(played), "stremio"),
    ]
    assert await me.library() == {
        "Movie": ("completed", True),
        "Show": ("watching", True),
        "Running": ("plan_to_watch", False),
    }


async def test_second_sync_adds_nothing(me: App) -> None:
    played = NOW - timedelta(days=2)
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1), (1, 2)], played)
    await me.connect_stremio()
    await me.finish()
    before = await me.watches()
    for sync in (me.auto_sync, me.sync):
        connection = await sync()
        assert connection["last_result"] == {"watches": 0, "titles": 0, "sent": 0}
        assert await me.watches() == before


async def test_next_episodes_arrive_with_their_date(me: App) -> None:
    await me.connect_stremio()
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=2))
    await me.finish()
    later = datetime.now(UTC).replace(microsecond=0) + timedelta(seconds=1)
    every = [(1, 1), (1, 2), (1, 3), (2, 1), (2, 2), (2, 3)]
    me.services.watch_in_stremio(SHOW, "Show", every, later)
    await asyncio.sleep(1)
    await me.auto_sync()
    dates = {row[1:3]: row[3] for row in await me.watches()}
    assert dates[(1, 2)] == dates[(2, 3)] == iso(later)
    assert await me.library() == {"Show": ("completed", True)}


async def test_movie_watched_again(me: App) -> None:
    first, second = NOW - timedelta(days=9), NOW - timedelta(days=1)
    await me.connect_stremio()
    add = me.services.add_item
    add(MOVIE, "movie", "Movie", changed=first, timesWatched=1, lastWatched=iso(first))
    await me.finish()
    add(MOVIE, "movie", "Movie", changed=second, timesWatched=2, lastWatched=iso(second))
    await me.auto_sync()
    await me.sync()
    assert [row[3] for row in await me.watches()] == [iso(first), iso(second)]


async def test_what_the_app_knows_already_is_not_added(me: App) -> None:
    """A watch without a date can't be told from the one that is there."""
    await me.connect_stremio()
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=5))
    await me.finish()
    show = await me.media_id("Show")
    await me.log(show, 1, 2, NOW - timedelta(days=4))
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1), (1, 2), (1, 3)], NOW - timedelta(days=1))
    await me.sync()
    assert await me.positions() == [("Show", 1, 1), ("Show", 1, 2), ("Show", 1, 3)]


async def test_removed_in_the_app_stays_removed(me: App) -> None:
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1), (1, 2)], NOW - timedelta(days=5))
    await me.connect_stremio()
    await me.finish()
    async with me.factory() as session:
        await session.execute(delete(WatchEvent).where(WatchEvent.episode_number == 2))
        await session.commit()
    me.services.library[SHOW]["_mtime"] = iso(NOW)
    await me.sync()
    assert await me.positions() == [("Show", 1, 1)]


async def test_removed_in_stremio_stays_in_the_app(me: App) -> None:
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=5))
    await me.connect_stremio()
    await me.finish()
    item = me.services.library[SHOW]
    item["removed"], item["_mtime"], item["state"]["watched"] = True, iso(NOW), None
    await me.sync()
    assert await me.positions() == [("Show", 1, 1)]
    assert "Show" in await me.library()


@pytest.mark.parametrize(("days_ago", "expected"), [(1, "watching"), (9, "dropped")])
async def test_only_a_newer_play_changes_dropped(me: App, days_ago: int, expected: str) -> None:
    await me.connect_stremio()
    me.services.add_item(RUNNING, "series", "Running", changed=NOW - timedelta(days=20))
    await me.finish()
    async with me.factory() as session:
        await session.execute(
            update(LibraryEntry).values(
                status="dropped", status_updated_at=NOW - timedelta(days=5)
            )
        )
        await session.commit()
    me.services.watch_in_stremio(RUNNING, "Running", [(1, 1)], NOW - timedelta(days=days_ago))
    await me.sync()
    assert (await me.library())["Running"][0] == expected


async def test_unmatched_titles_are_listed_and_tried_again(me: App) -> None:
    played = NOW - timedelta(days=1)
    fake = me.services
    fake.add_item("kitsu:7442", "series", "Add-on Show", changed=played)
    fake.add_item("tt0000099", "movie", "Unknown", changed=played, timesWatched=1)
    fake.add_series(SHOW, "Show", {0: 1, 1: 4})
    fake.watch_in_stremio(SHOW, "Show", [(0, 1), (1, 1), (1, 4)], played)
    fake.add_item("ch1", "channel", "Channel", changed=played)
    await me.connect_stremio()
    connection = await me.finish()
    assert {p["title"]: p["reason"] for p in connection["problems"]} == {
        "Add-on Show": 'Comes from an add-on with its own IDs ("kitsu")',
        "Show": "S1E4: not on TMDB",
        "Unknown": "Not found on TMDB",
    }
    assert connection["problem_count"] == 3
    assert await me.positions() == [("Show", 1, 1)]

    me.tmdb.add("movie", 99, "Unknown", "tt0000099")
    connection = await me.sync()
    assert connection["problem_count"] == 2
    assert ("Unknown", None, None) in await me.positions()


# ---------------------------------------------------------------------------
# Anime (SY-6)
# ---------------------------------------------------------------------------
async def test_anime_from_stremio_uses_tvdb_numbers(me: App) -> None:
    fake = me.services
    fake.watch_in_stremio(ANIME, "Walls", [(1, 12), (2, 1), (3, 6)], NOW - timedelta(days=1))
    fake.add_item(ANIME_FILM, "movie", "Walls Film", changed=NOW, timesWatched=1)
    await me.connect_stremio()
    connection = await me.finish()
    assert connection["problems"] == []
    assert await me.positions() == [
        ("Walls", None, 12), ("Walls 2", None, 1), ("Walls 3", None, 6), ("Walls Film", None, 1),
    ]
    assert (await me.library())["Walls Film"][0] == "completed"
    async with me.factory() as session:
        assert not await session.scalar(select(func.count()).where(Media.kind != "anime"))


async def test_anime_from_nuvio_by_tmdb_id_uses_tmdb_numbers(me: App) -> None:
    for number in (6, 7):
        me.services.watch_in_nuvio(
            "tmdb:5001", "series", "Walls", NOW - timedelta(days=1), season=2, episode=number
        )
    await me.connect_nuvio()
    await me.finish("nuvio")
    assert await me.positions() == [("Walls 2", None, 6), ("Walls 3", None, 1)]


async def test_planned_anime_is_its_first_entry(me: App) -> None:
    me.services.add_item(ANIME, "series", "Walls", changed=NOW)
    await me.connect_stremio()
    await me.finish()
    assert await me.library() == {"Walls": ("plan_to_watch", False)}


async def test_anime_waits_for_its_mappings(me: App) -> None:
    async with me.factory() as session:
        rows = [row.__dict__ for row in await session.scalars(select(AniBridgeMapping))]
        await session.execute(delete(AniBridgeMapping))
        await session.commit()
    me.services.watch_in_stremio(ANIME, "Walls", [(1, 1)], NOW - timedelta(days=1))
    await me.connect_stremio()
    async with me.factory() as session:
        jobs = set(await session.scalars(select(Job.type)))
    assert jobs == {"remote_sync", "anibridge_sync"}
    connection = await me.finish()
    assert connection["problem_count"] == 1 and await me.positions() == []
    soon = datetime.fromisoformat(connection["next_sync_at"]) - datetime.now(UTC)
    assert soon < timedelta(minutes=6)
    async with me.factory() as session:
        for row in rows:
            row.pop("_sa_instance_state")
            session.add(AniBridgeMapping(**row))
        await session.execute(
            update(AniBridgeDatasetMeta).values(updated_at=datetime.now(UTC) + timedelta(seconds=1))
        )
        await session.commit()
    connection = await me.auto_sync()
    assert connection["problem_count"] == 0 and await me.positions() == [("Walls", None, 1)]


# ---------------------------------------------------------------------------
# Nuvio -> app
# ---------------------------------------------------------------------------
async def test_nuvio_history_library_and_replay(me: App) -> None:
    first = NOW - timedelta(days=3)
    fake = me.services
    fake.watch_in_nuvio("tmdb:1", "movie", "Movie", first)
    fake.watch_in_nuvio(SHOW, "series", "Show", first, season=1, episode=1)
    fake.nuvio_library[1] = [{"content_id": RUNNING, "content_type": "series", "name": "Running"}]
    await me.connect_nuvio()
    connection = await me.finish("nuvio")
    assert connection["last_result"] == {"watches": 2, "titles": 3, "sent": 0}
    assert (await me.library())["Running"] == ("plan_to_watch", False)

    fake.watch_in_nuvio("tmdb:1", "movie", "Movie", NOW)
    await me.auto_sync("nuvio")
    await me.sync("nuvio")
    assert [row[3] for row in await me.watches() if row[0] == "Movie"] == [iso(first), iso(NOW)]


async def test_nuvio_problems_name_the_show(me: App) -> None:
    me.services.watch_in_nuvio("kitsu:1", "series", "Some Anime S01E02", NOW, season=1, episode=2)
    await me.connect_nuvio()
    connection = await me.finish("nuvio")
    assert [problem["title"] for problem in connection["problems"]] == ["Some Anime"]


async def test_nuvio_without_changes_is_not_downloaded_again(me: App) -> None:
    me.services.watch_in_nuvio("tmdb:1", "movie", "Movie", NOW)
    await me.connect_nuvio()
    await me.finish("nuvio")
    me.services.calls.clear()
    await me.auto_sync("nuvio")
    assert not [call for call in me.services.calls if "sync_pull" in call]


async def test_nuvio_large_history_is_read_in_pages(me: App) -> None:
    me.tmdb.add("tv", 9, "Long", "tt0000009", seasons={1: 1200})
    me.services.nuvio_watched[1] = [
        {
            "content_id": "tt0000009", "content_type": "series", "title": "Long",
            "season": 1, "episode": number, "watched_at": millis(NOW),
        }
        for number in range(1, 1201)
    ]
    await me.connect_nuvio()
    connection = await me.finish("nuvio")
    assert connection["last_result"]["watches"] == 1200


async def test_nuvio_profiles(me: App) -> None:
    fake = me.services
    fake.profiles = [{"profile_index": 2, "name": "Kids"}, {"profile_index": 1, "name": "Main"}]
    fake.watch_in_nuvio("tmdb:1", "movie", "Movie", NOW, profile=1)
    fake.watch_in_nuvio(SHOW, "series", "Show", NOW, season=1, episode=1, profile=2)
    connection = await me.connect_nuvio()
    assert connection["status"] == "choose_profile"
    assert [profile["name"] for profile in connection["profiles"]] == ["Main", "Kids"]
    await me.work()
    assert await me.positions() == []
    await me.call("POST", "/nuvio/sync", 409)
    await me.call("PATCH", "/nuvio", 400, profile_id=7)

    await me.call("PATCH", "/nuvio", profile_id=2)
    assert (await me.finish("nuvio"))["title_count"] == 1
    assert await me.positions() == [("Show", 1, 1)]
    await me.call("PATCH", "/nuvio", profile_id=1)
    await me.finish("nuvio")
    assert await me.positions() == [("Movie", None, None), ("Show", 1, 1)]


async def test_nuvio_tokens_are_renewed_and_saved(me: App) -> None:
    await me.connect_nuvio()
    await me.finish("nuvio")
    for _ in range(2):  # the second time only works with the saved new token
        me.services.is_token_expired = True
        assert (await me.sync("nuvio"))["status"] == "ok"
    async with me.factory() as session:
        saved = await session.scalar(select(SyncConnection.credentials))
    assert saved["refresh"] == me.services.refresh


# ---------------------------------------------------------------------------
# App -> service (SY-7)
# ---------------------------------------------------------------------------
async def test_nothing_is_sent_unless_asked(me: App) -> None:
    await me.connect_stremio()
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=5))
    await me.finish()
    await me.log(await me.media_id("Show"), 1, 2)
    before = dict(me.services.library)
    await me.sync()
    assert me.services.library == before
    assert not [call for call in me.services.calls if "datastorePut" in call]


async def test_send_to_stremio(me: App) -> None:
    fake = me.services
    await me.connect_stremio()
    fake.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=5))
    fake.library[SHOW]["state"] |= {"timeOffset": 9000, "video_id": f"{SHOW}:1:2"}
    fake.add_item(MOVIE, "movie", "Movie", changed=NOW - timedelta(days=5))
    await me.finish()
    await me.log(await me.media_id("Show"), 1, 2, NOW - timedelta(hours=2))
    await me.log(await me.media_id("Movie"), at=NOW - timedelta(hours=3))
    await me.call("PATCH", "/stremio", send_changes=True)
    connection = await me.finish()
    assert connection["send_changes"] and connection["last_result"]["sent"] == 2

    item, videos = fake.library[SHOW], fake.series[SHOW][1]
    found = read_watched(item["state"]["watched"], videos) or ()
    assert {(videos[i].season, videos[i].episode) for i in found} == {(1, 1), (1, 2)}
    assert item["unknownField"] == "kept" and item["state"]["timeOffset"] == 0
    assert datetime.fromisoformat(item["state"]["lastWatched"]) == NOW - timedelta(hours=2)
    assert fake.library[MOVIE]["state"]["timesWatched"] == 1

    before = await me.watches()  # what was sent doesn't come back
    for sync in (me.auto_sync, me.sync):
        assert (await sync())["last_result"] == {"watches": 0, "titles": 0, "sent": 0}
    assert await me.watches() == before


async def test_new_titles_are_sent(me: App, monkeypatch: pytest.MonkeyPatch) -> None:
    """Watching and planned titles join the library; finished ones only count as watched."""
    monkeypatch.setattr("app.screen.storage.get_tmdb_client", lambda: me.tmdb)
    fake = me.services
    await me.connect_stremio()
    await me.connect_nuvio()
    await me.work()
    for kind, tmdb_id, status in [("tv", 3, "plan_to_watch"), ("movie", 1, "completed")]:
        response = await me.client.post(
            "/api/v1/library/quick", headers=me.headers,
            json={"kind": kind, "tmdb_id": tmdb_id, "status": status},
        )
        assert response.status_code in (200, 201), response.text
    for service in ("stremio", "nuvio"):
        await me.call("PATCH", f"/{service}", send_changes=True)
    await me.work()
    assert not fake.library[RUNNING]["removed"] and fake.library[MOVIE]["removed"]
    assert fake.library[MOVIE]["state"]["timesWatched"] == 1
    assert [row["content_id"] for row in fake.nuvio_library[1]] == [RUNNING]
    assert [row["content_id"] for row in fake.nuvio_watched[1]] == [MOVIE]


async def test_anime_is_sent_as_its_show(me: App) -> None:
    fake = me.services
    await me.connect_stremio()
    await me.finish()
    async with me.factory() as session:
        ids = dict((await session.execute(select(Media.title, Media.id))).all())
    await me.log(ids["Walls 3"], None, 2, NOW - timedelta(hours=1))
    await me.log(ids["Walls Film"], None, 1, NOW - timedelta(hours=1))
    await me.call("PATCH", "/stremio", send_changes=True)
    connection = await me.finish()
    assert connection["status"] == "ok", connection["error"]
    videos = fake.series[ANIME][1]
    found = read_watched(fake.library[ANIME]["state"]["watched"], videos)
    assert {(videos[i].season, videos[i].episode) for i in found or ()} == {(3, 2)}
    assert fake.library[ANIME_FILM]["state"]["timesWatched"] == 1
    before = await me.watches()
    await me.sync()
    assert await me.watches() == before


async def test_two_services_pass_changes_on(me: App) -> None:
    fake = me.services
    await me.connect_stremio()
    await me.connect_nuvio()
    await me.work()
    for service in ("stremio", "nuvio"):
        await me.call("PATCH", f"/{service}", send_changes=True)
    await me.work()
    fake.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(minutes=5))
    await me.auto_sync()
    await me.auto_sync()
    assert [(row["season"], row["episode"]) for row in fake.nuvio_watched[1]] == [(1, 1)]
    for _ in range(3):
        await me.auto_sync()
    assert await me.positions() == [("Show", 1, 1)]
    assert len(fake.nuvio_watched[1]) == 1


async def test_unreadable_history_is_never_overwritten(me: App) -> None:
    fake = me.services
    await me.connect_stremio()
    fake.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=5))
    await me.finish()
    show = await me.media_id("Show")
    other = write_watched([0], [v for v in fake.add_series("tt0000077", "Other", {1: 3})])
    fake.library[SHOW]["state"]["watched"] = other
    fake.library[SHOW]["_mtime"] = iso(NOW)
    await me.log(show, 1, 2)
    await me.call("PATCH", "/stremio", send_changes=True)
    connection = await me.finish()
    assert fake.library[SHOW]["state"]["watched"] == other
    assert connection["problem_count"] == 1


# ---------------------------------------------------------------------------
# Failures
# ---------------------------------------------------------------------------
async def test_signed_out(me: App) -> None:
    await me.connect_stremio()
    await me.finish()
    me.services.sessions.clear()
    connection = await me.auto_sync()
    assert connection["status"] == "signed_out" and "Connect again" in connection["error"]
    await me.call("POST", "/stremio/sync", 409)
    me.services.calls.clear()
    await me.work()
    assert me.services.calls == []
    assert (await me.connect_stremio())["status"] == "waiting"
    assert (await me.finish())["status"] == "ok"


async def test_nuvio_signed_out(me: App) -> None:
    await me.connect_nuvio()
    await me.finish("nuvio")
    me.services.access = me.services.refresh = "revoked"
    assert (await me.sync("nuvio"))["status"] == "signed_out"


async def test_one_broken_service_does_not_stop_the_other(me: App) -> None:
    me.services.watch_in_nuvio("tmdb:1", "movie", "Movie", NOW)
    await me.connect_stremio()
    await me.connect_nuvio()
    me.services.down = {"api.strem.io"}
    stremio = await me.finish("stremio")
    assert stremio["status"] == "error" and "not available" in stremio["error"]
    assert stremio["next_sync_at"] and stremio["progress"] is None
    assert await me.positions() == [("Movie", None, None)]


@pytest.mark.parametrize("cause", ["tmdb", "cinemeta"])
async def test_nothing_is_lost_while_a_catalogue_is_down(me: App, cause: str) -> None:
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=1))
    me.tmdb.is_down = cause == "tmdb"
    me.services.down = {"v3-cinemeta.strem.io"} if cause == "cinemeta" else set()
    await me.connect_stremio()
    connection = await me.finish()
    assert connection["status"] == "error" and "tries them again" in connection["error"]
    assert await me.positions() == []
    me.tmdb.is_down, me.services.down = False, set()
    assert (await me.auto_sync())["status"] == "ok"
    assert await me.positions() == [("Show", 1, 1)]


async def test_killed_job_goes_on(me: App) -> None:
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=1))
    await me.connect_stremio()
    async with me.factory() as session:
        await session.execute(update(SyncConnection).values(status="running", next_sync_at=None))
        await session.commit()
    assert (await me.finish())["status"] == "ok"
    assert await me.positions() == [("Show", 1, 1)]


async def test_disconnect_while_running(me: App, monkeypatch: pytest.MonkeyPatch) -> None:
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=1))
    await me.connect_stremio()
    find = me.tmdb.find_by_external_id

    async def disconnect_first(*args: Any, **kwargs: Any) -> Any:
        await me.call("DELETE", "/stremio", 204)
        me.tmdb.find_by_external_id = find  # type: ignore[method-assign]
        return await find(*args, **kwargs)

    me.tmdb.find_by_external_id = disconnect_first  # type: ignore[method-assign]
    await me.work()
    assert await me.call("GET") == {"items": []}
    assert await me.positions() == []
    assert me.services.sessions == {}


async def test_request_during_a_sync_is_not_forgotten(me: App) -> None:
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=1))
    await me.connect_stremio()
    find = me.tmdb.find_by_external_id

    async def switch_on_first(*args: Any, **kwargs: Any) -> Any:
        me.tmdb.find_by_external_id = find  # type: ignore[method-assign]
        await me.call("PATCH", "/stremio", send_changes=True)
        return await find(*args, **kwargs)

    me.tmdb.find_by_external_id = switch_on_first  # type: ignore[method-assign]
    me.services.calls.clear()
    assert (await me.finish())["status"] == "ok"
    assert len([call for call in me.services.calls if "datastoreMeta" in call]) == 2


async def test_two_syncs_at_once_add_everything_once(me: App) -> None:
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1), (1, 2)], NOW - timedelta(minutes=30))
    me.services.watch_in_nuvio(
        SHOW, "series", "Show", NOW - timedelta(minutes=30), season=1, episode=2
    )
    await me.connect_stremio()
    await me.connect_nuvio()
    await asyncio.gather(me.work(), me.work())
    assert await me.positions() == [("Show", 1, 1), ("Show", 1, 2)]


async def test_disconnect_and_other_account(me: App) -> None:
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=1))
    await me.connect_stremio()
    await me.finish()
    await me.connect_stremio()  # the same account again keeps what is known about it
    async with me.factory() as session:
        assert await session.scalar(select(func.count()).select_from(SyncItem)) == 1
    connection = await me.connect_stremio("other@example.com")
    assert connection["account_name"] == "other@example.com" and connection["title_count"] == 0
    await me.finish()
    assert await me.positions() == [("Show", 1, 1)]
    await me.call("DELETE", "/stremio", 204)
    assert "key-of-other@example.com" not in me.services.sessions
    assert await me.positions() == [("Show", 1, 1)] and "Show" in await me.library()


async def test_disconnect_works_while_the_service_is_down(me: App) -> None:
    await me.connect_nuvio()
    me.services.down = {"api.nuvio.tv"}
    await me.call("DELETE", "/nuvio", 204)
    assert await me.call("GET") == {"items": []}


async def test_scheduler_only_queues_when_something_is_due(me: App) -> None:
    async def queued() -> int:
        await sync_job.enqueue_due_sync(me.factory)
        async with me.factory() as session:
            return await session.scalar(select(func.count()).select_from(Job)) or 0

    assert await queued() == 0
    await me.connect_stremio()
    await me.finish()
    assert await queued() == 0
    async with me.factory() as session:
        await session.execute(update(SyncConnection).values(next_sync_at=NOW))
        await session.commit()
    assert await queued() == await queued() == 1
    async with me.factory() as session:
        await session.execute(delete(Job))
        await session.execute(update(User).values(is_disabled=True))
        await session.commit()
    assert await queued() == 0


async def test_titles_are_looked_up_ahead_at_the_same_time(me: App) -> None:
    refs = [TitleRef("movie", "Movie", imdb_id=MOVIE), TitleRef("tv", "Show", tmdb_id=2)]
    active, most = 0, 0

    class SlowTmdb:
        async def _answer(self, answer: Any) -> Any:
            nonlocal active, most
            active, most = active + 1, max(most, active + 1)
            await asyncio.sleep(0.05)
            active -= 1
            return await answer

        async def fetch_details(self, *args: Any, **kwargs: Any) -> Any:
            return await self._answer(me.tmdb.fetch_details(*args, **kwargs))

        async def find_by_external_id(self, *args: Any, **kwargs: Any) -> Any:
            return await self._answer(me.tmdb.find_by_external_id(*args, **kwargs))

    async with me.factory() as session:
        await _prewarm_details(session, refs, SlowTmdb())  # type: ignore[arg-type]
        assert most == 2
        await resolve_titles(session, refs, tmdb_client=me.tmdb)  # type: ignore[arg-type]
        await session.commit()
        most = 0
        await _prewarm_details(session, refs, SlowTmdb())  # type: ignore[arg-type]
        assert most == 0


@pytest.mark.parametrize("bad", [ANIME, SHOW])
async def test_one_bad_show_does_not_stop_the_others(
    me: App, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    """Shows the catalogue doesn't answer for are sent later, everything else now (SY-9)."""
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=2))
    me.services.add_item(MOVIE, "movie", "Movie", changed=NOW - timedelta(days=2))
    await me.connect_stremio()
    await me.finish()
    await me.log(await me.media_id("Walls"), None, 1)
    await me.log(await me.media_id("Show"), 1, 2)
    await me.log(await me.media_id("Movie"))
    cinemeta = me.services._cinemeta
    monkeypatch.setattr(
        me.services, "_cinemeta",
        lambda imdb_id: httpx.Response(403) if imdb_id == bad else cinemeta(imdb_id),
    )
    cinemeta_videos_cache.clear()

    def sent() -> dict[str, bool]:
        library = me.services.library
        episodes = read_watched(
            library[SHOW]["state"]["watched"], me.services.series[SHOW][1]
        )
        return {
            MOVIE: bool(library[MOVIE]["state"]["timesWatched"]),
            ANIME: ANIME in library,
            SHOW: episodes is not None and len(episodes) == 2,
        }

    await me.call("PATCH", "/stremio", send_changes=True)
    connection = await me.finish()
    assert sent() == {MOVIE: True, ANIME: True, SHOW: True, bad: False}
    assert connection["status"] == "error" and "tries them again" in connection["error"]
    assert connection["last_synced_at"] and connection["last_result"]["sent"] == 2

    monkeypatch.setattr(me.services, "_cinemeta", cinemeta)
    connection = await me.auto_sync()
    assert (connection["status"], connection["last_result"]["sent"]) == ("ok", 1)
    assert all(sent().values())


async def test_delete_all_data_also_disconnects(me: App) -> None:
    me.services.watch_in_stremio(SHOW, "Show", [(1, 1)], NOW - timedelta(days=1))
    await me.connect_stremio()
    await me.finish()
    response = await me.client.delete("/api/v1/me/data", headers=me.headers)
    assert response.status_code == 204
    assert await me.call("GET") == {"items": []} and await me.watches() == []
    await me.connect_stremio()  # brings the history back
    await me.finish()
    assert await me.positions() == [("Show", 1, 1)]


@pytest.mark.parametrize("bad", [("movie", 6001), ("tv", 5001)])
async def test_one_title_tmdb_does_not_answer_for(
    me: App, monkeypatch: pytest.MonkeyPatch, bad: tuple[str, int]
) -> None:
    """TMDB knows the IMDb IDs of anime; without one the title is sent later (SY-9)."""
    await me.connect_stremio()
    await me.finish()
    await me.log(await me.media_id("Walls"), None, 1)
    await me.log(await me.media_id("Walls Film"), None, 1)
    fetch = me.tmdb.fetch_details

    async def fetch_others(kind: str, tmdb_id: int, **extra: Any) -> dict[str, Any]:
        if (kind, tmdb_id) == bad:
            raise TmdbApiError("HTTP 500")
        return await fetch(kind, tmdb_id, **extra)

    monkeypatch.setattr(me.tmdb, "fetch_details", fetch_others)
    await me.call("PATCH", "/stremio", send_changes=True)
    connection = await me.finish()
    assert set(me.services.library) == {ANIME if bad[0] == "movie" else ANIME_FILM}
    assert connection["status"] == "error" and "tries them again" in connection["error"]

    monkeypatch.setattr(me.tmdb, "fetch_details", fetch)
    connection = await me.auto_sync()
    assert connection["status"] == "ok", connection["error"]
    assert set(me.services.library) == {ANIME, ANIME_FILM}


# ---------------------------------------------------------------------------
# Two workers, or the user, at the same connection
# ---------------------------------------------------------------------------
async def _connection(me: App) -> SyncConnection:
    async with me.factory() as session:
        connection = await session.scalar(select(SyncConnection))
    assert connection is not None
    return connection


async def _store(me: App, **values: Any) -> None:
    async with me.factory() as session:
        await session.execute(update(SyncConnection).values(**values))
        await session.commit()


async def test_new_tokens_never_replace_a_newer_sign_in(me: App) -> None:
    await me.connect_nuvio()
    used = await _connection(me)
    newer = {**used.credentials, "refresh": "from a newer sign-in"}
    await _store(me, credentials=newer)
    async with me.services.client() as http:
        account = open_account(me.factory, used, http, CinemetaClient(http))
        me.services.is_token_expired = True
        with pytest.raises(ConnectionChangedError):
            await account.read(
                await Ledger.load(me.factory, used), is_full=True, cursor={}, synced_at=None,
                now=NOW,
            )
    assert (await _connection(me)).credentials == newer


async def test_token_renewed_by_another_worker_is_not_a_sign_out(
    me: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    await me.connect_nuvio()
    await me.finish("nuvio")
    refresh = NuvioClient._refresh

    async def other_worker_first(client: NuvioClient) -> None:
        monkeypatch.setattr(NuvioClient, "_refresh", refresh)
        answer = me.services._token_answer().json()
        await _store(me, credentials=Tokens.from_answer(answer).to_json())
        await refresh(client)

    monkeypatch.setattr(NuvioClient, "_refresh", other_worker_first)
    me.services.is_token_expired = True
    assert (await me.auto_sync("nuvio"))["status"] == "ok"


async def test_sync_leaves_a_connection_that_waits_for_the_user(me: App) -> None:
    await me.connect_nuvio()
    connection = await _connection(me)
    await _store(me, status="choose_profile")
    me.services.calls.clear()
    async with me.services.client() as http:
        await sync_connection(me.factory, connection.id, http=http)
    assert me.services.calls == []
    assert (await _connection(me)).status == "choose_profile"


async def test_sync_job_stops_when_its_lease_is_lost(
    me: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    await me.connect_stremio()
    await me.connect_nuvio()
    async with me.factory() as session:
        job = await session.scalar(select(Job).where(Job.type == JobType.REMOTE_SYNC.value))
        assert job is not None
        job.status, job.lease_token = "running", uuid.uuid4()
        await session.commit()
    synced: list[uuid.UUID] = []

    async def take_over(_maker: Any, connection_id: uuid.UUID, **_: Any) -> None:
        synced.append(connection_id)
        async with me.factory() as session:
            await session.execute(update(Job).values(lease_token=uuid.uuid4()))
            await session.commit()

    monkeypatch.setattr(sync_job, "sync_connection", take_over)
    result = await sync_job.run_remote_sync(job.id, {}, session_factory=me.factory)
    assert result == {"synced": 1} and len(synced) == 1
