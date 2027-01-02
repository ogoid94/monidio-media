"""Regression: storing a *new* TV show with episodes must not violate episodes_show_media_id_fkey.

Show/Season/Episode have no ORM relationship(), so the unit of work cannot order the parent
INSERT before the children. ``ensure_stored()`` must flush the show row first (T-2, R1).
Runs on a real PostgreSQL 16 testcontainer because the in-memory fakes cannot reproduce
flush ordering or FK enforcement.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from alembic import command
from app.screen.client import TmdbApiClient
from app.screen.models import Episode, Season, Show
from app.screen.service import ensure_stored

SHOW_TMDB_ID = 4242
EPISODE_COUNT = 2868  # same size as the production failure (one long daily season)


def _alembic_cfg(db_url: str) -> Config:
    backend_root = Path(__file__).resolve().parent.parent.parent
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _tmdb_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith(f"/tv/{SHOW_TMDB_ID}/season/1"):
        return httpx.Response(
            200,
            json={
                "episodes": [
                    {
                        "episode_number": n,
                        "name": f"Episode {n}",
                        "air_date": "2017-02-20",
                        "runtime": 23,
                        "vote_average": 0.0,
                    }
                    for n in range(1, EPISODE_COUNT + 1)
                ]
            },
        )
    if path.endswith(f"/tv/{SHOW_TMDB_ID}"):
        body: dict[str, Any] = {
            "id": SHOW_TMDB_ID,
            "name": "Long Daily Show",
            "original_language": "en",
            "origin_country": ["US"],
            "first_air_date": "2017-02-20",
            "genres": [{"id": 35, "name": "Comedy"}],
            "vote_average": 7.1,
            "vote_count": 120,
            "seasons": [
                {"season_number": 0, "name": "Specials", "episode_count": 0},
                {"season_number": 1, "name": "Season 1", "episode_count": EPISODE_COUNT},
            ],
            "credits": {"cast": []},
            "keywords": {"results": []},
            "external_ids": {"imdb_id": "tt9999999"},
        }
        return httpx.Response(200, json=body)
    return httpx.Response(404, json={})


@pytest.mark.docker
@pytest.mark.asyncio
async def test_ensure_stored_new_show_with_many_episodes_respects_fk() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16") as postgres:
        async_url = postgres.get_connection_url(driver="asyncpg")
        await asyncio.to_thread(command.upgrade, _alembic_cfg(async_url), "head")

        engine = create_async_engine(async_url)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        http_client = httpx.AsyncClient(transport=httpx.MockTransport(_tmdb_handler))
        tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)
        try:
            async with session_factory() as session:
                media_id = await ensure_stored(
                    session, "tv", SHOW_TMDB_ID, tmdb_client=tmdb_client
                )
                await session.commit()

            async with session_factory() as session:
                assert (
                    await session.execute(select(Show).where(Show.media_id == media_id))
                ).scalar_one().name == "Long Daily Show"
                ep_count = (
                    await session.execute(
                        select(func.count()).select_from(Episode).where(
                            Episode.show_media_id == media_id
                        )
                    )
                ).scalar_one()
                season_count = (
                    await session.execute(
                        select(func.count()).select_from(Season).where(
                            Season.show_media_id == media_id
                        )
                    )
                ).scalar_one()
                assert ep_count == EPISODE_COUNT
                assert season_count == 2

            # Second call (existing show) replaces children idempotently.
            async with session_factory() as session:
                again = await ensure_stored(
                    session, "tv", SHOW_TMDB_ID, tmdb_client=tmdb_client
                )
                await session.commit()
            assert again == media_id
        finally:
            await http_client.aclose()
            await engine.dispose()
