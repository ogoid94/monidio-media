"""Shared pytest fixtures: PostgreSQL 16 testcontainer, isolated AsyncSession, and httpx client."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncGenerator, Generator
from datetime import date
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from alembic import command
from app.anime.models import AnimeEntry
from app.boardgames.models import BoardGame
from app.books.models import Book
from app.catalog.models import Media
from app.core import cache
from app.core.config import get_settings
from app.core.db import get_db_session
from app.games.models import Game
from app.main import create_app
from app.screen.models import Episode, Movie, Season, Show
from app.users.models import User
from app.users.service import get_or_create_user


def _alembic_config(db_url: str) -> Config:
    backend_root = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture(scope="session")
def postgres_url() -> Generator[str, None, None]:
    """Start a PostgreSQL 16 container and migrate schema to head."""
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16") as postgres:
        async_url = postgres.get_connection_url(driver="asyncpg")
        os.environ["DATABASE_URL"] = async_url
        os.environ["ENV"] = "test"
        os.environ["ADMIN_EMAILS"] = "admin@example.com"
        get_settings.cache_clear()

        cfg = _alembic_config(async_url)
        command.upgrade(cfg, "head")
        yield async_url


@pytest_asyncio.fixture(scope="session")
async def db_engine(postgres_url: str) -> AsyncGenerator[AsyncEngine, None]:
    """Session-scoped AsyncEngine bound to the migrated PostgreSQL 16 testcontainer."""
    engine = create_async_engine(postgres_url, pool_pre_ping=True)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(
    db_engine: AsyncEngine,
) -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    """Yield an async_sessionmaker and truncate mutable tables after each test."""
    maker = async_sessionmaker(bind=db_engine, class_=AsyncSession, expire_on_commit=False)
    yield maker
    async with db_engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE TABLE users, media, jobs, app_settings, "
                "backup_runs, ingestion_runs, "
                "tmdb_overrides, tmdb_external, imdb_ratings, imdb_episodes, imdb_tmdb_map, "
                "mal_stats, anibridge_dataset_meta, anibridge_mappings RESTART IDENTITY CASCADE"
            )
        )


@pytest_asyncio.fixture
async def db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncSession, None]:
    """Yield an isolated database session for service and repository tests."""
    async with session_factory() as session:
        yield session


@pytest_asyncio.fixture
async def async_client(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[httpx.AsyncClient, None]:
    """Yield an httpx.AsyncClient wired to create_app() with overridden get_db_session."""
    fastapi_app = create_app()

    async def _override_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    fastapi_app.dependency_overrides[get_db_session] = _override_db
    transport = httpx.ASGITransport(app=fastapi_app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    fastapi_app.dependency_overrides.pop(get_db_session, None)


@pytest_asyncio.fixture
async def sample_user(db_session: AsyncSession) -> User:
    """Provision a standard authenticated user with settings and Favourites list."""
    user = await get_or_create_user(
        db_session,
        email="user@example.com",
        cf_sub="sub-user-001",
    )
    await db_session.commit()
    return user


@pytest_asyncio.fixture
async def second_user(db_session: AsyncSession) -> User:
    """Provision a second user for cross-user data isolation tests (T-1..T-9)."""
    user = await get_or_create_user(
        db_session,
        email="other@example.com",
        cf_sub="sub-user-002",
    )
    await db_session.commit()
    return user


@pytest_asyncio.fixture
async def admin_user(db_session: AsyncSession) -> User:
    """Provision an admin user matching ADMIN_EMAILS."""
    admin = await get_or_create_user(
        db_session,
        email="admin@example.com",
        cf_sub="sub-admin-001",
    )
    await db_session.commit()
    return admin


@pytest.fixture
def user_headers() -> dict[str, str]:
    """Development auth headers for the primary test user."""
    return {"X-Dev-Auth-Email": "user@example.com"}


@pytest.fixture
def second_user_headers() -> dict[str, str]:
    """Development auth headers for the secondary test user."""
    return {"X-Dev-Auth-Email": "other@example.com"}


@pytest.fixture
def admin_headers() -> dict[str, str]:
    """Development auth headers for the admin test user."""
    return {"X-Dev-Auth-Email": "admin@example.com"}


@pytest_asyncio.fixture
async def sample_catalog_media(db_session: AsyncSession) -> dict[str, Media]:
    """Seed canonical Movie, TV Show (+ 2 aired episodes), and Anime entries in Postgres."""
    movie_media = Media(
        id=uuid.uuid4(),
        kind="movie",
        title="Inception",
        release_year=2010,
        tmdb_id=27205,
        imdb_id="tt1375666",
    )
    tv_media = Media(
        id=uuid.uuid4(),
        kind="tv",
        title="Severance",
        release_year=2022,
        tmdb_id=95396,
        imdb_id="tt11280740",
    )
    anime_media = Media(
        id=uuid.uuid4(),
        kind="anime",
        title="Frieren: Beyond Journey's End",
        release_year=2023,
        anilist_id=154587,
        mal_id=52991,
    )
    db_session.add_all([movie_media, tv_media, anime_media])
    await db_session.flush()

    db_session.add(
        Movie(
            media_id=movie_media.id,
            tmdb_id=27205,
            imdb_id="tt1375666",
            title="Inception",
            release_date=date(2010, 7, 15),
            runtime=148,
            genres=["Science Fiction", "Action"],
            countries=["US"],
            credits={
                "cast": [{"id": 6193, "name": "Leonardo DiCaprio", "profile_path": "/leo.jpg"}],
                "crew": [{"id": 525, "name": "Christopher Nolan", "job": "Director"}],
            },
        )
    )
    db_session.add(
        Show(
            media_id=tv_media.id,
            tmdb_id=95396,
            imdb_id="tt11280740",
            name="Severance",
            first_air_date=date(2022, 2, 17),
            status="Returning Series",
            networks=["Apple TV+"],
            genres=["Drama", "Sci-Fi & Fantasy"],
            origin_country=["US"],
        )
    )
    await db_session.flush()

    db_session.add(
        Season(
            show_media_id=tv_media.id,
            season_number=1,
            name="Season 1",
            air_date=date(2022, 2, 17),
            episode_count=2,
        )
    )
    db_session.add_all(
        [
            Episode(
                show_media_id=tv_media.id,
                season_number=1,
                episode_number=1,
                name="Good News About Hell",
                air_date=date(2022, 2, 17),
                runtime=57,
            ),
            Episode(
                show_media_id=tv_media.id,
                season_number=1,
                episode_number=2,
                name="Half Loop",
                air_date=date(2022, 2, 18),
                runtime=47,
            ),
        ]
    )
    db_session.add(
        AnimeEntry(
            media_id=anime_media.id,
            anilist_id=154587,
            mal_id=52991,
            anilist_url="https://anilist.co/anime/154587",
            title_english="Frieren: Beyond Journey's End",
            title_romaji="Sousou no Frieren",
            format="TV",
            status="FINISHED",
            season="FALL",
            season_year=2023,
            start_date="2023-09-29",
            episodes=28,
            duration_min=24,
            genres=["Adventure", "Drama", "Fantasy"],
            studios=["Madhouse"],
            country_of_origin="JP",
            anilist_average_score=91,
            anilist_popularity=300000,
        )
    )
    await db_session.commit()
    return {"movie": movie_media, "tv": tv_media, "anime": anime_media}


@pytest_asyncio.fixture
async def sample_titles(db_session: AsyncSession) -> dict[str, Media]:
    """Seed a book, a board game, a released and an unreleased video game."""
    titles = {
        "book": Media(kind="book", title="Dune", release_year=1965, openlibrary_id="OL893415W"),
        "boardgame": Media(kind="boardgame", title="Catan", release_year=1995, bgg_id=13),
        "game": Media(kind="game", title="Portal 2", release_year=2011, igdb_id=72),
        "future_game": Media(kind="game", title="Next Game", release_year=2099, igdb_id=999),
    }
    db_session.add_all(titles.values())
    await db_session.flush()
    book, boardgame, game, future_game = titles.values()
    db_session.add_all(
        [
            Book(
                media_id=book.id,
                openlibrary_id="OL893415W",
                title="Dune",
                authors=["Frank Herbert"],
                first_publish_year=1965,
                cover_id=11481354,
            ),
            BoardGame(
                media_id=boardgame.id,
                bgg_id=13,
                title="Catan",
                release_year=1995,
                min_players=3,
                max_players=4,
                geek_rating=6.9,
            ),
            Game(
                media_id=game.id,
                igdb_id=72,
                title="Portal 2",
                first_release_date=date(2011, 4, 18),
                cover_image_id="co1rs4",
            ),
            Game(
                media_id=future_game.id,
                igdb_id=999,
                title="Next Game",
                first_release_date=date(2099, 6, 1),
            ),
        ]
    )
    await db_session.commit()
    return titles


@pytest.fixture
def clean_provider_caches() -> Generator[None, None, None]:
    """Empty the caches of Open Library, IGDB and Cinemeta before and after a test."""
    caches = (
        cache.openlibrary_search_cache,
        cache.openlibrary_details_cache,
        cache.igdb_lists_cache,
        cache.igdb_trending_cache,
        cache.igdb_details_cache,
        cache.cinemeta_videos_cache,
    )
    for item in caches:
        item.clear()
    yield
    for item in caches:
        item.clear()
