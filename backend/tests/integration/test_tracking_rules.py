"""Tracking rules through the API on real Postgres (T-6, T-9)."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.anime.models import AnimeEntry
from app.catalog.models import Media
from app.core.pagination import encode_cursor
from app.screen.client import TmdbApiClient
from app.screen.models import Show
from app.tracking.models import LibraryEntry

pytestmark = pytest.mark.docker

DATE = "2024-01-01T10:00:00Z"


async def _watch(
    client: httpx.AsyncClient, headers: dict[str, str], media: Media, episode: int, **extra: object
) -> httpx.Response:
    body = {"media_id": str(media.id), "season_number": 1, "episode_number": episode, **extra}
    return await client.post("/api/v1/watch-events", headers=headers, json=body)


async def test_first_watch_follows_but_manual_unfollow_sticks(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    session_factory: async_sessionmaker[AsyncSession],
    sample_catalog_media: dict[str, Media],
) -> None:
    show = sample_catalog_media["tv"]
    await _watch(async_client, user_headers, show, 1)
    async with session_factory() as session:
        assert (await session.scalars(select(LibraryEntry.is_followed))).one() is True
        await session.execute(update(LibraryEntry).values(is_followed=False))
        await session.commit()

    await _watch(async_client, user_headers, show, 2)
    async with session_factory() as session:
        assert (await session.scalars(select(LibraryEntry.is_followed))).one() is False


async def test_same_date_twice_is_409_and_unknown_date_edit_works(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_catalog_media: dict[str, Media],
) -> None:
    show = sample_catalog_media["tv"]
    dated = await _watch(async_client, user_headers, show, 1, watched_at=DATE)
    assert dated.status_code == 201
    again = await _watch(async_client, user_headers, show, 1, watched_at=DATE)
    assert again.status_code == 409

    await _watch(async_client, user_headers, show, 1, unknown_date=True)
    edited = await async_client.patch(
        f"/api/v1/watch-events/{dated.json()['id']}",
        headers=user_headers,
        json={"watched_at": None},
    )
    assert edited.status_code == 200
    assert edited.json()["play_index"] == 2


@pytest.mark.parametrize(("kind", "episodes"), [("movie", 1), ("tv", 2), ("anime", 28)])
async def test_double_tap_saves_once(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_catalog_media: dict[str, Media],
    kind: str,
    episodes: int,
) -> None:
    media_id = str(sample_catalog_media[kind].id)

    async def five_times(method: str, path: str, **body: object) -> None:
        json = {"media_id": media_id, **body}
        requests = [
            async_client.request(method, f"/api/v1{path}", headers=user_headers, json=json)
            for _ in range(5)
        ]
        statuses = {response.status_code for response in await asyncio.gather(*requests)}
        assert statuses <= {200, 201}, (method, path, statuses)

    await five_times("PUT", "/library", status="watching")
    await five_times("PUT", "/library", status="completed")
    await five_times("PUT", "/ratings", rating=8)
    lists = (await async_client.get("/api/v1/lists", headers=user_headers)).json()
    await five_times("POST", f"/lists/{lists[0]['id']}/items")

    state = await async_client.get(f"/api/v1/tracking/{media_id}", headers=user_headers)
    assert len(state.json()["watch_events"]) == episodes


async def test_double_tap_on_an_override(
    async_client: httpx.AsyncClient, admin_headers: dict[str, str]
) -> None:
    path = "/api/v1/admin/overrides"
    body = {"kind": "movie", "tmdb_id": 5, "action": "force_hide"}
    saved = await asyncio.gather(
        *(async_client.post(path, headers=admin_headers, json=body) for _ in range(5))
    )
    assert {response.status_code for response in saved} == {201}
    changed = {**body, "action": "force_show", "note": "ok"}
    assert (await async_client.post(path, headers=admin_headers, json=changed)).status_code == 201
    items = (await async_client.get(path, headers=admin_headers)).json()["items"]
    assert [(item["action"], item["note"]) for item in items] == [("force_show", "ok")]


async def test_malformed_cursors_are_rejected(
    async_client: httpx.AsyncClient, user_headers: dict[str, str]
) -> None:
    lists = (await async_client.get("/api/v1/lists", headers=user_headers)).json()
    no_position = encode_cursor({"v": None, "id": None})
    beyond_tmdb = encode_cursor({"p": 501, "i": 0})
    for path in (
        f"/lists/{lists[0]['id']}/items?cursor={no_position}",
        f"/movies?cursor={beyond_tmdb}",
        f"/tv?mode=trending&cursor={beyond_tmdb}",
    ):
        response = await async_client.get(f"/api/v1{path}", headers=user_headers)
        assert response.status_code == 400, path


@pytest.mark.parametrize(
    ("upstream", "expected", "message"),
    [(503, 502, "TMDB is not available right now"), (404, 404, "ot found")],
)
async def test_tmdb_problems_have_a_clear_answer(
    async_client: httpx.AsyncClient, user_headers: dict[str, str],
    upstream: int, expected: int, message: str,
) -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(upstream)))
    client = TmdbApiClient(api_key="x", http_client=http, base_backoff_seconds=0)
    quick = {"kind": "movie", "tmdb_id": 4242, "status": "watching"}
    with (
        patch("app.screen.details.get_tmdb_client", return_value=client),
        patch("app.screen.person.get_tmdb_client", return_value=client),
        patch("app.screen.storage.get_tmdb_client", return_value=client),
    ):
        responses = [
            await async_client.get(f"/api/v1{path}", headers=user_headers)
            for path in ("/movies/4242", "/tv/4242", "/tv/4242/season/1", "/actors/4242")
        ]
        responses.append(
            await async_client.post("/api/v1/library/quick", headers=user_headers, json=quick)
        )
    for response in responses:
        assert response.status_code == expected, response.url
        assert message in response.json()["detail"]


@pytest.mark.parametrize("kind", ["movie", "tv", "anime"])
async def test_undo_can_put_the_entry_back(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_catalog_media: dict[str, Media],
    kind: str,
) -> None:
    """Removing the last watch removes the title; the app's Undo restores status and follow."""
    media_id = str(sample_catalog_media[kind].id)
    before = {"media_id": media_id, "status": "plan_to_watch", "is_followed": True}
    event: dict[str, object] = {"media_id": media_id}
    if kind != "movie":
        event |= {"season_number": 1 if kind == "tv" else None, "episode_number": 1}

    async def send(method: str, path: str, body: object = None) -> httpx.Response:
        res = await async_client.request(
            method, f"/api/v1{path}", headers=user_headers, json=body
        )
        assert res.is_success, res.text
        return res

    await send("PUT", "/library", before)
    logged = (await send("POST", "/watch-events", event)).json()
    await send("DELETE", f"/watch-events/{logged['id']}")
    assert (await send("GET", f"/tracking/{media_id}")).json()["library_entry"] is None

    await send("PUT", "/library", before)
    entry = (await send("GET", f"/tracking/{media_id}")).json()["library_entry"]
    assert (entry["status"], entry["is_followed"]) == ("plan_to_watch", True)


async def test_library_and_history_bring_wide_pictures(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    session_factory: async_sessionmaker[AsyncSession],
    sample_catalog_media: dict[str, Media],
) -> None:
    """Home, the carousel and History show the backdrop (R111); without one it is null."""
    show, anime, movie = (sample_catalog_media[kind] for kind in ("tv", "anime", "movie"))
    async with session_factory() as session:
        await session.execute(
            update(Show).where(Show.media_id == show.id).values(backdrop_path="/wide.jpg")
        )
        await session.execute(
            update(AnimeEntry)
            .where(AnimeEntry.media_id == anime.id)
            .values(banner_image="https://img.example/banner.jpg")
        )
        await session.commit()
    for media, place in (
        (show, {"season_number": 1, "episode_number": 1}),
        (anime, {"episode_number": 1}),
        (movie, {}),
    ):
        saved = await async_client.post(
            "/api/v1/watch-events",
            headers=user_headers,
            json={"media_id": str(media.id), "watched_at": DATE, **place},
        )
        assert saved.status_code == 201, saved.text

    expected = {"tv": "/wide.jpg", "anime": "https://img.example/banner.jpg", "movie": None}
    for path in ("library", "watch-events"):
        items = (await async_client.get(f"/api/v1/{path}", headers=user_headers)).json()["items"]
        assert {item["kind"]: item["backdrop_path"] for item in items} == expected
