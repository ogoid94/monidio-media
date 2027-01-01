"""Time left and forgotten shows on real Postgres (T-15, T-16)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.models import Media
from app.screen.models import Episode
from app.tracking.models import LibraryEntry

pytestmark = pytest.mark.docker


async def test_time_left_and_forgotten_filter(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    second_user_headers: dict[str, str],
    session_factory: async_sessionmaker[AsyncSession],
    sample_catalog_media: dict[str, Media],
) -> None:
    show, anime = sample_catalog_media["tv"], sample_catalog_media["anime"]
    async with session_factory() as session:
        for season, number, days in ((1, 3, 7), (0, 1, -100)):  # future episode, old special
            session.add(
                Episode(
                    show_media_id=show.id,
                    season_number=season,
                    episode_number=number,
                    air_date=(datetime.now(UTC) + timedelta(days=days)).date(),
                    runtime=50,
                )
            )
        await session.commit()

    old = (datetime.now(UTC) - timedelta(days=90)).isoformat()
    for body in (
        {"media_id": str(show.id), "season_number": 1, "episode_number": 1, "watched_at": old},
        {"media_id": str(anime.id), "episode_number": 1},
    ):
        res = await async_client.post("/api/v1/watch-events", headers=user_headers, json=body)
        assert res.status_code == 201
    await async_client.put(
        "/api/v1/library",
        headers=user_headers,
        json={"media_id": str(sample_catalog_media["movie"].id), "status": "plan_to_watch"},
    )
    async with session_factory() as session:
        await session.execute(
            update(LibraryEntry).values(status_updated_at=datetime.fromisoformat(old))
        )
        await session.commit()

    data = (await async_client.get("/api/v1/library/time-left", headers=user_headers)).json()
    items = {i.pop("media_id"): i for i in data["items"]}
    assert items == {
        str(show.id): {"kind": "tv", "episodes": 1, "minutes": 47, "is_forgotten": True},
        str(anime.id): {
            "kind": "anime",
            "episodes": 27,
            "minutes": 27 * 24,
            "is_forgotten": False,
        },
    }
    assert data["watching"] == {"titles": 2, "episodes": 28, "minutes": 47 + 27 * 24}
    assert data["plan_to_watch"] == {"titles": 1, "episodes": 0, "minutes": 148}

    params = {"status": "watching", "forgotten": True}
    page = await async_client.get("/api/v1/library", headers=user_headers, params=params)
    assert [i["media_id"] for i in page.json()["items"]] == [str(show.id)]

    other = await async_client.get("/api/v1/library/time-left", headers=second_user_headers)
    assert other.json()["items"] == []
