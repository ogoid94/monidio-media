"""Library, History and Calendar behaviour on real Postgres (T-5, T-6, C-1)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.models import Media
from app.screen.models import Episode
from app.tracking.models import WatchEvent

pytestmark = pytest.mark.docker


async def _watch(client: httpx.AsyncClient, headers: dict[str, str], **body: object) -> None:
    res = await client.post("/api/v1/watch-events", headers=headers, json=body)
    assert res.status_code == 201, res.text


async def test_bulk_remove_also_deletes_only_own_history(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    second_user_headers: dict[str, str],
    session_factory: async_sessionmaker[AsyncSession],
    sample_catalog_media: dict[str, Media],
) -> None:
    movie, show = str(sample_catalog_media["movie"].id), str(sample_catalog_media["tv"].id)
    for headers in (user_headers, second_user_headers):
        await _watch(async_client, headers, media_id=movie)
    await _watch(async_client, user_headers, media_id=show, season_number=1, episode_number=1)

    res = await async_client.post(
        "/api/v1/library/bulk",
        headers=user_headers,
        json={"media_ids": [movie], "action": "delete"},
    )
    assert res.json()["updated"] == 1
    async with session_factory() as session:
        left = (await session.execute(select(WatchEvent.user_id, WatchEvent.media_id))).all()
    assert sorted(str(mid) for _, mid in left) == sorted([movie, show])
    assert len({uid for uid, _ in left}) == 2


async def test_history_and_library_filters(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_catalog_media: dict[str, Media],
) -> None:
    movie, show = str(sample_catalog_media["movie"].id), str(sample_catalog_media["tv"].id)
    await _watch(async_client, user_headers, media_id=movie)
    await _watch(async_client, user_headers, media_id=show, season_number=1, episode_number=1)

    async def ids(path: str, **params: object) -> list[str]:
        res = await async_client.get(f"/api/v1/{path}", headers=user_headers, params=params)
        assert res.status_code == 200, res.text
        return [i["media_id"] for i in res.json()["items"]]

    title = (await async_client.get("/api/v1/watch-events", headers=user_headers)).json()
    movie_title = next(i["title"] for i in title["items"] if i["media_id"] == movie)
    assert await ids("watch-events", kind="tv") == [show]
    assert await ids("watch-events", q=movie_title[1:].upper()) == [movie]
    assert await ids("watch-events", kind="tv", q=movie_title) == []
    assert await ids("library", q=movie_title, sort_by="title") == [movie]

    await async_client.put(
        "/api/v1/ratings", headers=user_headers, json={"media_id": movie, "rating": 8}
    )
    assert await ids("library", unrated=True) == [show]


async def test_calendar_flags_watched_episodes(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    session_factory: async_sessionmaker[AsyncSession],
    sample_catalog_media: dict[str, Media],
) -> None:
    show = sample_catalog_media["tv"]
    today = datetime.now(UTC).date()
    async with session_factory() as session:
        for number in (11, 12):
            session.add(
                Episode(
                    show_media_id=show.id,
                    season_number=1,
                    episode_number=number,
                    air_date=today - timedelta(days=1),
                )
            )
        await session.commit()
    await _watch(async_client, user_headers, media_id=str(show.id), season_number=1,
                 episode_number=11)

    res = await async_client.get(
        "/api/v1/calendar",
        headers=user_headers,
        params={"start_date": str(today - timedelta(days=2)), "end_date": str(today)},
    )
    flags = {
        i["episode_number"]: i["is_watched"]
        for i in res.json()["items"]
        if i["media_id"] == str(show.id)
    }
    assert flags[11] is True
    assert flags[12] is False
