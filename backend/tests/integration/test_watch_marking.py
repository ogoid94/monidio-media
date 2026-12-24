"""Marking episodes watched on real Postgres (T-2, T-14)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.anime.models import AnimeEntry
from app.catalog.models import Media
from app.screen.models import Episode, Show
from app.tracking import episodes as episodes_mod
from app.tracking.models import WatchEvent

pytestmark = pytest.mark.docker

Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
def post(
    async_client: httpx.AsyncClient, user_headers: dict[str, str]
) -> Callable[..., Any]:
    async def _post(path: str, **body: object) -> httpx.Response:
        return await async_client.post(f"/api/v1/{path}", headers=user_headers, json=body)

    return _post


async def _status(client: httpx.AsyncClient, headers: dict[str, str], media: Media) -> str | None:
    state = (await client.get(f"/api/v1/tracking/{media.id}", headers=headers)).json()
    entry = state["library_entry"]
    return entry["status"] if entry else None


async def test_mark_all_works_on_a_show_not_stored_yet(
    post: Callable[..., Any],
    session_factory: Sessions,
    sample_catalog_media: dict[str, Media],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    show = sample_catalog_media["tv"]
    async with session_factory() as session:
        await session.execute(delete(Show).where(Show.media_id == show.id))
        await session.commit()

    async def store(session: AsyncSession, kind: str, tmdb_id: int) -> None:
        aired = date(2020, 1, 1)
        session.add(Show(media_id=show.id, tmdb_id=tmdb_id, name="S", first_air_date=aired))
        await session.flush()
        session.add(
            Episode(show_media_id=show.id, season_number=1, episode_number=1, air_date=aired)
        )
        await session.flush()

    monkeypatch.setattr(episodes_mod, "ensure_stored", store)
    res = await post("watch-events/pass", media_id=str(show.id))
    assert (res.status_code, res.json()) == (200, {"created": 1})


async def test_watching_only_a_special_adds_the_show(
    post: Callable[..., Any],
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_catalog_media: dict[str, Media],
) -> None:
    show = sample_catalog_media["tv"]
    body = {"media_id": str(show.id), "season_number": 0, "episode_number": 1}
    assert (await post("watch-events", **body)).status_code == 201
    assert await _status(async_client, user_headers, show) == "watching"
    await post("watch-events/unwatch", **body)
    assert await _status(async_client, user_headers, show) is None


async def test_anime_episode_counts_as_aired_once_its_airing_time_passed(
    post: Callable[..., Any],
    session_factory: Sessions,
    sample_catalog_media: dict[str, Media],
) -> None:
    anime = sample_catalog_media["anime"]
    now = datetime.now(UTC)

    async def airing(next_episode: int, at: datetime, status: str = "RELEASING") -> None:
        async with session_factory() as session:
            await session.execute(
                update(AnimeEntry)
                .where(AnimeEntry.media_id == anime.id)
                .values(status=status, next_airing_episode=next_episode, next_airing_at=at)
            )
            await session.commit()

    async def watch(episode: int) -> int:
        res = await post("watch-events", media_id=str(anime.id), episode_number=episode)
        return int(res.status_code)

    await airing(1, now + timedelta(hours=1), "NOT_YET_RELEASED")
    assert await watch(1) == 422
    await airing(1, now - timedelta(hours=1), "NOT_YET_RELEASED")
    assert [await watch(1), await watch(2)] == [201, 422]
    await airing(5, now + timedelta(hours=1))
    assert [await watch(4), await watch(5)] == [201, 422]
    await airing(5, now - timedelta(hours=1))
    assert [await watch(5), await watch(6)] == [201, 422]


async def test_bulk_skips_unaired_episodes_and_takes_long_seasons(
    post: Callable[..., Any],
    session_factory: Sessions,
    sample_catalog_media: dict[str, Media],
) -> None:
    show = sample_catalog_media["tv"]
    async with session_factory() as session:
        session.add(
            Episode(
                show_media_id=show.id,
                season_number=7,
                episode_number=601,
                air_date=(datetime.now(UTC) + timedelta(days=2)).date(),
            )
        )
        await session.commit()

    def items(first: int, last: int) -> list[dict[str, object]]:
        return [
            {"media_id": str(show.id), "season_number": 7, "episode_number": n}
            for n in range(first, last + 1)
        ]

    assert (await post("watch-events/bulk", items=items(601, 601))).status_code == 422
    assert (await post("watch-events/bulk", items=items(1, 601))).status_code == 201
    async with session_factory() as session:
        assert await session.scalar(select(func.max(WatchEvent.episode_number))) == 600


async def test_airing_anime_with_unknown_length_is_not_treated_as_a_movie(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    session_factory: Sessions,
    sample_catalog_media: dict[str, Media],
) -> None:
    anime = sample_catalog_media["anime"]
    for status, single in (("RELEASING", False), ("FINISHED", True)):
        async with session_factory() as session:
            await session.execute(
                update(AnimeEntry)
                .where(AnimeEntry.media_id == anime.id)
                .values(format="ONA", episodes=None, status=status)
            )
            await session.commit()
        res = await async_client.get(
            f"/api/v1/anime/{anime.anilist_id}/tmdb-comparison", headers=user_headers
        )
        assert res.json()["is_standalone_movie"] is single
