"""Video games: IGDB client, lists, detail and refresh (S-11 to S-13, S-17)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.models import Media
from app.core.pagination import encode_cursor
from app.games import service as games
from app.games.client import IgdbClient, parse_game
from app.games.models import Game
from app.tracking.models import LibraryEntry
from app.users.models import User

pytestmark = [pytest.mark.docker, pytest.mark.usefixtures("clean_provider_caches")]

SessionMaker = async_sessionmaker[AsyncSession]


def raw_game(igdb_id: int, **extra: Any) -> dict[str, Any]:
    return {"id": igdb_id, "name": f"Game {igdb_id}", "first_release_date": 1303084800, **extra}


PORTAL = raw_game(
    72,
    name="Portal 2",
    summary="Puzzles",
    genres=[{"id": 9, "name": "Puzzle"}],
    platforms=[{"id": 6, "name": "PC (Microsoft Windows)"}],
    cover={"id": 1, "image_id": "co1rs4"},
    involved_companies=[
        {"developer": True, "company": {"name": "Valve"}},
        {"developer": False, "company": {"name": "EA"}},
    ],
    total_rating=91.64,
    total_rating_count=3000,
    url="https://www.igdb.com/games/portal-2",
)
EROTIC = raw_game(500, themes=[42])


class Igdb:
    """Fake Twitch login and IGDB API that records query bodies."""

    def __init__(self) -> None:
        self.bodies: list[str] = []
        self.games: list[dict[str, Any]] = [PORTAL]
        self.popular: list[int] = []
        self.times: list[dict[str, Any]] = []
        self.logins = 0
        self.valid_token = "token-1"
        self.login_status = 200
        self.failures: list[int] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "id.twitch.tv":
            assert "secret" not in str(request.url)
            self.logins += 1
            if self.login_status != 200:
                return httpx.Response(self.login_status, json={"message": "invalid client"})
            return httpx.Response(
                200, json={"access_token": self.valid_token, "expires_in": 5_000_000}
            )
        if self.failures:
            return httpx.Response(self.failures.pop(0))
        if request.headers["Authorization"] != f"Bearer {self.valid_token}":
            return httpx.Response(401)
        body = request.content.decode()
        self.bodies.append(body)
        if request.url.path.endswith("/popularity_primitives"):
            return httpx.Response(200, json=[{"game_id": i, "value": 1} for i in self.popular])
        if request.url.path.endswith("/game_time_to_beats"):
            return httpx.Response(200, json=self.times)
        if request.url.path.endswith(("/genres", "/platforms")):
            return httpx.Response(200, json=[{"id": 6, "name": "PC"}, {"id": 167, "name": "PS5"}])
        found = self.games
        if match := re.search(r"id = \(([\d,]+)\)", body):
            wanted = {int(i) for i in match[1].split(",")}
            found = [g for g in found if g["id"] in wanted]
        limit = int(re.search(r"limit (\d+)", body)[1])  # type: ignore[index]
        offset = int(re.search(r"offset (\d+)", body)[1])  # type: ignore[index]
        return httpx.Response(200, json=found[offset : offset + limit])


def make_client(fake: Igdb, client_id: str = "id", secret: str = "secret") -> IgdbClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return IgdbClient(
        client_id=client_id, client_secret=secret, http_client=http, interval=0, backoff_seconds=0
    )


@pytest.fixture
def igdb(monkeypatch: pytest.MonkeyPatch) -> Igdb:
    fake = Igdb()
    client = make_client(fake)
    monkeypatch.setattr(games, "get_igdb_client", lambda: client)
    return fake


async def get(
    client: httpx.AsyncClient, headers: dict[str, str], path: str = "", **params: Any
) -> dict[str, Any]:
    response = await client.get(f"/api/v1/games{path}", headers=headers, params=params)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


def ids(page: dict[str, Any]) -> list[str]:
    return [item["external_id"] for item in page["items"]]


async def test_discover_filters_are_sent_to_igdb(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], igdb: Igdb
) -> None:
    page = await get(
        async_client, user_headers, genre=[9, 12], platform=[6], year_from=2010, year_to=2012,
        min_rating=7.5, hide_unreleased=True, sort_by="rating",
    )
    card = page["items"][0]
    assert (card["title"], card["subtitle"], card["score"]) == ("Portal 2", "Valve", 9.2)
    body = igdb.bodies[0]
    for part in (
        "version_parent = null", "themes != (42)", "genres = (9,12)", "platforms = (6)",
        "first_release_date >= 1262304000", "first_release_date < 1356998400",
        "total_rating >= 75", "sort total_rating desc;",
    ):
        assert part in body
    invalid = await async_client.get(
        "/api/v1/games", headers=user_headers, params={"genre": "1); fields *"}
    )
    assert invalid.status_code == 422


async def test_search_text_cannot_change_the_query(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], igdb: Igdb
) -> None:
    await get(async_client, user_headers, mode="search", q='zelda"; where id = 1; \\ limit 9;')
    assert 'search "zelda where id = 1  limit 9";' in igdb.bodies[0]
    assert igdb.bodies[0].count("where ") == 2  # one of them inside the quoted text
    assert (await get(async_client, user_headers, mode="search", q="  "))["items"] == []


async def test_search_without_searchable_text_asks_nothing(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], igdb: Igdb
) -> None:
    for text in ('"', '\\";', " ", "\u202e"):
        assert (await get(async_client, user_headers, mode="search", q=text))["items"] == []
    assert igdb.bodies == []


async def test_malformed_cursors_are_rejected(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], igdb: Igdb
) -> None:
    for value in ("x", None, [1], -5, 10**40, float("nan")):
        for mode in ("discover", "trending"):
            response = await async_client.get(
                "/api/v1/games",
                headers=user_headers,
                params={"mode": mode, "cursor": encode_cursor({"offset": value})},
            )
            assert response.status_code == 400, value


async def test_adult_games_are_hidden_unless_enabled(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], igdb: Igdb
) -> None:
    igdb.games = [EROTIC, PORTAL]
    igdb.popular = [500, 72]
    for mode in ("discover", "trending", "search"):
        assert ids(await get(async_client, user_headers, mode=mode, q="game")) == ["72"]
    await async_client.patch(
        "/api/v1/me/settings", headers=user_headers, json={"show_adult": True}
    )
    igdb.bodies.clear()
    for mode in ("discover", "trending", "search"):
        assert ids(await get(async_client, user_headers, mode=mode, q="game")) == ["500", "72"]
    assert not any("themes" in b.split("where")[1] for b in igdb.bodies)


async def test_tracked_adult_game_stays_visible(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], igdb: Igdb
) -> None:
    igdb.games = [EROTIC]
    added = await async_client.post(
        "/api/v1/library/quick",
        headers=user_headers,
        json={"kind": "game", "external_id": "500", "status": "watching"},
    )
    assert added.json()["is_adult"] is True
    library = await async_client.get("/api/v1/library", headers=user_headers)
    assert len(library.json()["items"]) == 1


async def test_trending_keeps_the_order_and_pages(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], igdb: Igdb
) -> None:
    igdb.games = [raw_game(i) for i in range(1, 31)]
    igdb.popular = list(range(30, 0, -1))
    first = await get(async_client, user_headers, mode="trending")
    second = await get(async_client, user_headers, mode="trending", cursor=first["next_cursor"])
    assert ids(first) + ids(second) == [str(i) for i in range(30, 0, -1)]
    assert second["next_cursor"] is None
    assert len(igdb.bodies) == 2


async def test_hidden_statuses_are_excluded_in_the_query(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    igdb: Igdb,
    sample_titles: dict[str, Media],
) -> None:
    igdb.popular = [72]
    await async_client.put(
        "/api/v1/library",
        headers=user_headers,
        json={"media_id": str(sample_titles["game"].id), "status": "completed"},
    )
    shown = await get(async_client, user_headers)
    assert shown["items"][0]["library_status"] == "completed"
    await get(async_client, user_headers, exclude_status=["completed"])
    assert "id != (72)" in igdb.bodies[-1]
    trending = await get(async_client, user_headers, mode="trending", exclude_status=["completed"])
    assert trending["items"] == []


async def test_detail_and_filters(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    igdb: Igdb,
    session_factory: SessionMaker,
) -> None:
    detail = await get(async_client, user_headers, "/72")
    assert (detail["release_date"], detail["developers"]) == ("2011-04-18", ["Valve"])
    assert (detail["score"], detail["is_unreleased"]) == (9.2, False)
    assert detail["poster_path"].endswith("/t_cover_big/co1rs4.jpg")
    async with session_factory() as session:
        assert (await session.scalars(select(Game))).all() == []
    missing = await async_client.get("/api/v1/games/73", headers=user_headers)
    assert missing.status_code == 404
    assert (await async_client.get("/api/v1/games/abc", headers=user_headers)).status_code == 422
    options = await get(async_client, user_headers, "/filters")
    assert options["platforms"][0] == {"id": 6, "name": "PC"}


async def test_time_to_beat(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], igdb: Igdb
) -> None:
    igdb.times = [{"id": 1, "hastily": 30600, "completely": 79200, "count": 41}]
    expected = {"hastily": 510, "normally": None, "completely": 1320, "count": 41}
    assert await get(async_client, user_headers, "/72/time-to-beat") == expected
    assert "where game_id = 72;" in igdb.bodies[-1]
    asked = len(igdb.bodies)
    assert await get(async_client, user_headers, "/72/time-to-beat") == expected
    assert len(igdb.bodies) == asked

    igdb.times = []
    nothing = {"hastily": None, "normally": None, "completely": None, "count": 0}
    assert await get(async_client, user_headers, "/73/time-to-beat") == nothing
    invalid = await async_client.get("/api/v1/games/abc/time-to-beat", headers=user_headers)
    assert invalid.status_code == 422
    igdb.failures = [503, 503, 503]
    down = await async_client.get("/api/v1/games/74/time-to-beat", headers=user_headers)
    assert down.status_code == 502


async def test_missing_keys_only_break_the_lists(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    sample_titles: dict[str, Media],
) -> None:
    fake = Igdb()
    client = make_client(fake, client_id="", secret="")
    monkeypatch.setattr(games, "get_igdb_client", lambda: client)
    response = await async_client.get("/api/v1/games", headers=user_headers)
    assert response.status_code == 503
    assert "IGDB_CLIENT_ID" in response.json()["detail"]
    assert (await get(async_client, user_headers, "/72"))["title"] == "Portal 2"
    saved = await async_client.put(
        "/api/v1/library",
        headers=user_headers,
        json={"media_id": str(sample_titles["game"].id), "status": "completed"},
    )
    assert saved.status_code == 200
    assert fake.logins == 0


async def test_rejected_token_is_renewed_once() -> None:
    fake = Igdb()
    client = make_client(fake)
    await client.fetch_game(72)
    assert fake.logins == 1
    fake.valid_token = "token-2"
    assert 72 in await client.fetch_games_by_id([72])
    assert fake.logins == 2


async def test_wrong_keys_give_a_clear_error(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], igdb: Igdb
) -> None:
    igdb.login_status = 403
    response = await async_client.get("/api/v1/games", headers=user_headers)
    assert response.status_code == 503
    assert "secret" not in response.text.replace("IGDB_CLIENT_SECRET", "")


async def test_backoff_then_502(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], igdb: Igdb
) -> None:
    igdb.failures = [429, 500]
    assert ids(await get(async_client, user_headers)) == ["72"]
    igdb.failures = [503, 503, 503]
    response = await async_client.get("/api/v1/games?sort_by=newest", headers=user_headers)
    assert response.status_code == 502


async def test_refresh_updates_due_games_and_restores_missing_ones(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    session_factory: SessionMaker,
    sample_titles: dict[str, Media],
) -> None:
    fake = Igdb()
    fake.games = [
        PORTAL,
        raw_game(999, name="Next Game", first_release_date=4_000_000_000),
        raw_game(5),
    ]
    client = make_client(fake)

    async def refresh() -> dict[str, int]:
        return await games.run_game_refresh(session_factory=session_factory, client=client)

    async with session_factory() as session:
        user = User(email="player@example.com")
        # Opening the page of a game leaves a media row; that alone doesn't store the game
        session.add_all([user, Media(kind="game", title="Only viewed", igdb_id=5)])
        await session.flush()
        for name in ("game", "future_game"):
            session.add(
                LibraryEntry(
                    user_id=user.id, media_id=sample_titles[name].id, status="plan_to_watch"
                )
            )
        await session.commit()

    # Only the unreleased game is due
    assert await refresh() == {"refreshed": 1, "failed": 0}
    async with session_factory() as session:
        rows = {g.igdb_id: g for g in await session.scalars(select(Game))}
        assert rows[999].first_release_date == date(2096, 10, 2)
        assert rows[72].summary is None
        await session.execute(
            update(Game)
            .where(Game.igdb_id == 72)
            .values(fetched_at=datetime.now(UTC) - timedelta(days=8))
        )
        await session.commit()
    assert (await refresh())["refreshed"] == 2

    # After a restore only the media rows exist
    async with session_factory() as session:
        await session.execute(delete(Game))
        await session.commit()
    fake.failures = [500, 500, 500]
    assert await refresh() == {"refreshed": 0, "failed": 2}
    assert await refresh() == {"refreshed": 2, "failed": 0}
    async with session_factory() as session:
        titles = await session.scalars(select(Game.title).order_by(Game.title))
        assert list(titles) == ["Next Game", "Portal 2"]


def test_parse_game_handles_missing_and_old_values() -> None:
    assert parse_game({"id": 1}) is None
    old = parse_game({"id": 1, "name": "Tennis for Two", "first_release_date": -353376000})
    assert old is not None
    assert old.first_release_date == date(1958, 10, 21)
    assert (old.rating, old.genres, old.is_adult) == (None, (), False)
