"""Integration tests for Alembic migrations, upgrade/downgrade cycles, and CASCADE behavior."""

import asyncio
import io
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import command


def get_alembic_config(db_url: str | None = None) -> Config:
    """Generate Alembic configuration targeting the repository's alembic.ini."""
    backend_root = Path(__file__).resolve().parent.parent.parent
    ini_path = backend_root / "alembic.ini"
    cfg = Config(str(ini_path))
    cfg.set_main_option("script_location", str(backend_root / "alembic"))
    if db_url:
        cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_offline_sql_generation() -> None:
    """Verify that Alembic can compile the upgrade migration to offline SQL without a database."""
    cfg = get_alembic_config("postgresql://mock:mock@localhost:5432/mock")
    buf = io.StringIO()
    cfg.stdout = buf
    cfg.output_buffer = buf

    command.upgrade(cfg, "head", sql=True)
    sql_output = buf.getvalue()

    assert "CREATE EXTENSION IF NOT EXISTS pg_trgm" in sql_output
    assert "CREATE TABLE users" in sql_output
    assert "CREATE TABLE user_settings" in sql_output
    assert "CREATE TABLE jobs" in sql_output
    assert "CREATE TABLE backup_runs" in sql_output
    assert "CREATE TABLE media" in sql_output
    assert "CREATE TABLE lists" in sql_output
    assert "CREATE TABLE library_entries" in sql_output
    assert "CREATE TABLE watch_events" in sql_output
    assert "CREATE TABLE ingestion_runs" in sql_output
    assert "CREATE TABLE anime_entries" in sql_output
    assert "CREATE TABLE anime_tags" in sql_output
    assert "CREATE TABLE anime_relations" in sql_output
    assert "CREATE TABLE anime_recommendations" in sql_output
    assert "CREATE TABLE anime_airing_state" in sql_output
    assert "CREATE TABLE mal_stats" in sql_output
    assert "CREATE TABLE movies" in sql_output
    assert "CREATE TABLE shows" in sql_output
    assert "CREATE TABLE seasons" in sql_output
    assert "CREATE TABLE episodes" in sql_output
    assert "CREATE TABLE tmdb_overrides" in sql_output
    assert "CREATE TABLE tmdb_external" in sql_output
    assert "CREATE TABLE imdb_ratings" in sql_output
    assert "CREATE TABLE imdb_titles" in sql_output
    assert "CREATE TABLE imdb_episodes" in sql_output
    assert "CREATE TABLE imdb_tmdb_map" in sql_output
    assert "CREATE TABLE import_runs" in sql_output
    assert "CREATE TABLE user_source_sync" in sql_output
    assert "CREATE TABLE rec_dismissals" in sql_output
    assert "CREATE OR REPLACE VIEW anime_view" in sql_output
    assert "DROP TABLE anime_airing_state" in sql_output
    assert "CREATE TABLE anibridge_dataset_meta" in sql_output
    assert "CREATE TABLE anibridge_mappings" in sql_output
    assert "DROP TABLE rec_dismissals" in sql_output
    assert "ON DELETE CASCADE" in sql_output


@pytest.mark.docker
@pytest.mark.asyncio
async def test_alembic_upgrade_downgrade_cycle() -> None:
    """Test clean upgrade, downgrade, and re-upgrade on live PostgreSQL 16 testcontainer."""
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:16") as postgres:
        async_url = postgres.get_connection_url(driver="asyncpg")
        cfg = get_alembic_config(async_url)

        # 1. Upgrade to head
        await asyncio.to_thread(command.upgrade, cfg, "head")

        engine = create_async_engine(async_url)
        async with engine.connect() as conn:
            res = await conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                )
            )
            tables = {row[0] for row in res.fetchall()}
            expected = {
                "alembic_version",
                "users",
                "user_settings",
                "jobs",
                "backup_runs",
                "media",
                "lists",
                "library_entries",
                "watch_events",
                "ingestion_runs",
                "anime_entries",
                "anime_tags",
                "anime_relations",
                "anime_recommendations",
                "mal_stats",
                "movies",
                "shows",
                "seasons",
                "episodes",
                "tmdb_overrides",
                "tmdb_external",
                "imdb_ratings",
                "imdb_titles",
                "imdb_episodes",
                "imdb_tmdb_map",
                "anibridge_dataset_meta",
                "anibridge_mappings",
            }
            assert expected.issubset(tables)

            ext_res = await conn.execute(
                text("SELECT extname FROM pg_extension WHERE extname = 'pg_trgm'")
            )
            assert ext_res.scalar_one_or_none() == "pg_trgm"

        # 2. Downgrade to base
        await asyncio.to_thread(command.downgrade, cfg, "base")

        async with engine.connect() as conn:
            res = await conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                )
            )
            tables = {row[0] for row in res.fetchall()}
            app_tables = expected - {"alembic_version"}
            assert not (tables & app_tables)

        # 3. Clean re-upgrade
        await asyncio.to_thread(command.upgrade, cfg, "head")
        await engine.dispose()
