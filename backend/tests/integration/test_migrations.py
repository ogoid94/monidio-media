"""Integration tests for Alembic migrations, upgrade/downgrade cycles, and CASCADE behavior."""

import asyncio
import gzip
import io
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from alembic import command
from app.ingestion.imdb.job import _run_postgres_load_and_swap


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
    assert "ALTER TABLE users DROP COLUMN data_version" in sql_output
    assert "CREATE INDEX ix_imdb_titles_original_title_trgm" in sql_output
    assert "ON DELETE CASCADE" in sql_output


@pytest.mark.docker
@pytest.mark.asyncio
async def test_alembic_upgrade_downgrade_cycle(tmp_path: Path) -> None:
    """Test clean upgrade, downgrade, re-upgrade, zero ORM drift, and post-IMDb-swap parity."""
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16") as postgres:
        async_url = postgres.get_connection_url(driver="asyncpg")
        cfg = get_alembic_config(async_url)

        # 1. Upgrade to head and assert zero ORM metadata drift
        await asyncio.to_thread(command.upgrade, cfg, "head")
        await asyncio.to_thread(command.check, cfg)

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
                "app_settings",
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

        # Undoing the HowLongToBeat migration keeps what was imported
        async with engine.begin() as conn:
            for statement in (
                "INSERT INTO users (email) VALUES ('player@example.com')",
                "INSERT INTO media (kind, title, igdb_id) VALUES ('game', 'Hades', 1)",
                "INSERT INTO watch_events (user_id, media_id, watched_at, source) "
                "SELECT u.id, m.id, v.day::timestamptz, v.source FROM users u, media m, "
                "(VALUES (NULL, 'app'), (NULL, 'hltb'), ('2024-05-01', 'hltb')) v(day, source)",
                "INSERT INTO ratings (user_id, media_id, rating, source) "
                "SELECT u.id, m.id, 9, 'hltb' FROM users u, media m",
                "INSERT INTO import_runs (user_id, source, file_name) "
                "SELECT id, 'hltb', 'x.csv' FROM users",
            ):
                await conn.execute(text(statement))
        await asyncio.to_thread(command.downgrade, cfg, "0012_books_boardgames_games")
        async with engine.connect() as conn:
            for table, expected_sources in (
                ("watch_events", ["app", "app"]), ("ratings", ["app"]), ("import_runs", []),
            ):
                sources = await conn.scalars(text(f"SELECT source FROM {table}"))
                assert list(sources) == expected_sources, table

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

        # 3. Clean re-upgrade and verify zero drift both before and after IMDb swap
        await asyncio.to_thread(command.upgrade, cfg, "head")
        await asyncio.to_thread(command.check, cfg)

        basics_gz = tmp_path / "title.basics.tsv.gz"
        episodes_gz = tmp_path / "title.episode.tsv.gz"
        with gzip.open(basics_gz, "wt", encoding="utf-8") as bf:
            bf.write(
                "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\t"
                "startYear\tendYear\truntimeMinutes\tgenres\n"
                "tt0111161\tmovie\tThe Shawshank Redemption\tThe Shawshank Redemption\t0\t"
                "1994\t\\N\t142\tDrama\n"
            )
        with gzip.open(episodes_gz, "wt", encoding="utf-8") as ef:
            ef.write("tconst\tparentTconst\tseasonNumber\tepisodeNumber\n")

        session_maker = async_sessionmaker(engine, expire_on_commit=False)
        await _run_postgres_load_and_swap(
            session_maker,
            {"tt0111161": (Decimal("9.3"), 2900000)},
            basics_gz,
            episodes_gz,
            wr_m=1000,
        )
        await asyncio.to_thread(command.check, cfg)
        await engine.dispose()
