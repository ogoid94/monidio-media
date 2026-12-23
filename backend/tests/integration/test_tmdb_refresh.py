"""TMDB refresh on real Postgres: restored databases and failed season requests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.models import Media
from app.screen.client import TmdbApiError
from app.screen.models import Episode, Movie, Season, Show
from app.screen.service import ensure_stored, run_tmdb_refresh_library

pytestmark = pytest.mark.docker


class FakeTmdb:
    def __init__(self, failing_season: int | None = None) -> None:
        self.failing_season = failing_season

    async def fetch_details(self, kind: str, tmdb_id: int, **_: Any) -> dict[str, Any]:
        if kind == "movie":
            return {"title": "Inception", "release_date": "2010-07-16"}
        return {
            "name": "Severance",
            "status": "Ended",
            "seasons": [{"season_number": 1}, {"season_number": 2}],
        }

    async def fetch_season_details(self, tmdb_id: int, number: int, **_: Any) -> dict[str, Any]:
        if number == self.failing_season:
            raise TmdbApiError("TMDB HTTP 503")
        return {"episodes": [{"episode_number": n} for n in (1, 2, 3)]}


async def test_refresh_restores_details_missing_after_backup_restore(
    session_factory: async_sessionmaker[AsyncSession], sample_catalog_media: dict[str, Media]
) -> None:
    async with session_factory() as session:
        for model in (Episode, Season, Movie, Show):  # not included in backups
            await session.execute(delete(model))
        await session.commit()

    result = await run_tmdb_refresh_library(
        session_factory=session_factory,
        tmdb_client=FakeTmdb(),  # type: ignore[arg-type]
    )

    assert result == {"movies_refreshed": 1, "shows_refreshed": 1, "errors": 0}
    async with session_factory() as session:
        assert await session.get(Movie, sample_catalog_media["movie"].id) is not None
        assert await session.get(Show, sample_catalog_media["tv"].id) is not None


async def test_failed_season_keeps_episodes_and_marks_show_stale(
    session_factory: async_sessionmaker[AsyncSession], sample_catalog_media: dict[str, Media]
) -> None:
    show = sample_catalog_media["tv"]
    assert show.tmdb_id is not None
    now = datetime.now(UTC)
    for client in (FakeTmdb(), FakeTmdb(failing_season=2)):
        async with session_factory() as session:
            await ensure_stored(
                session,
                "tv",
                show.tmdb_id,
                tmdb_client=client,  # type: ignore[arg-type]
                force_refresh=True,
                now=now,
            )
            await session.commit()

    async with session_factory() as session:
        counts = await session.execute(
            select(Episode.season_number, func.count()).group_by(Episode.season_number)
        )
        assert {season: count for season, count in counts} == {1: 3, 2: 3}
        stored = await session.get(Show, show.id)
        assert stored is not None
        assert stored.fetched_at <= now - timedelta(days=7)
