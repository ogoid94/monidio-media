"""Worker job handler for imdb_refresh (INGESTION §3)."""

from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import async_session_maker
from app.ingestion.imdb.parser import (
    ImdbEpisodeRow,
    ImdbTitleRow,
    iter_basics_batches,
    iter_episode_batches,
    parse_ratings_map,
)
from app.ingestion.runs import (
    complete_ingestion_run,
    describe_failure,
    fail_ingestion_run,
    start_ingestion_run,
)

logger = logging.getLogger(__name__)

IMDB_BASE_URL = "https://datasets.imdbws.com"
IMDB_FILES = (
    "title.ratings.tsv.gz",
    "title.basics.tsv.gz",
    "title.episode.tsv.gz",
)


def _next_batch_sync(iterator: Any) -> Any:
    """Advance batch iterator inside worker thread so event loop never blocks."""
    try:
        return next(iterator)
    except StopIteration:
        return None


def _clean_imdb_downloads(downloads_dir: Path) -> None:
    """Remove leftover IMDb download directory."""
    imdb_dir = downloads_dir / "imdb"
    if imdb_dir.exists():
        shutil.rmtree(imdb_dir, ignore_errors=True)


async def _download_imdb_files(
    downloads_dir: Path,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[Path, Path, Path]:
    """Stream-download the three IMDb TSV.gz files to downloads/imdb/."""
    imdb_dir = downloads_dir / "imdb"
    imdb_dir.mkdir(parents=True, exist_ok=True)
    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=30.0))

    paths: list[Path] = []
    try:
        for filename in IMDB_FILES:
            dest = imdb_dir / filename
            url = f"{IMDB_BASE_URL}/{filename}"
            async with client.stream("GET", url, follow_redirects=True) as resp:
                resp.raise_for_status()
                with dest.open("wb") as out_f:
                    async for chunk in resp.aiter_bytes(chunk_size=65536):
                        await asyncio.to_thread(out_f.write, chunk)
            paths.append(dest)
    finally:
        if owns_client:
            await client.aclose()

    return paths[0], paths[1], paths[2]


def compute_weighted_rating(
    rating: Decimal,
    votes: int,
    mean_c: Decimal,
    m: int,
) -> Decimal:
    """Compute Bayesian weighted rating WR = (v/(v+m))*R + (m/(v+m))*C rounded to 2 decimals."""
    v_dec = Decimal(votes)
    m_dec = Decimal(m)
    denom = v_dec + m_dec
    if denom <= 0:
        return rating.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    wr = (v_dec / denom) * rating + (m_dec / denom) * mean_c
    return wr.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


async def _drop_new_tables(session: AsyncSession) -> None:
    """Drop leftover staging tables from any interrupted previous run."""
    await session.execute(
        text("DROP TABLE IF EXISTS imdb_episodes_new, imdb_titles_new, imdb_ratings_new CASCADE")
    )
    await session.commit()


async def _run_postgres_load_and_swap(
    session_factory: async_sessionmaker[AsyncSession],
    ratings_map: dict[str, tuple[Decimal, int]],
    basics_path: Path,
    episodes_path: Path,
    *,
    wr_m: int,
    fail_before_swap: bool = False,
) -> dict[str, int]:
    """Create *_new tables, batch-load rows, compute WR, build indexes, and atomically swap."""
    async with session_factory() as session:
        await _drop_new_tables(session)

        # 1. Create unindexed *_new tables
        await session.execute(
            text(
                """
                CREATE TABLE imdb_ratings_new (
                    tconst VARCHAR NOT NULL,
                    rating NUMERIC(3, 1) NOT NULL,
                    votes INTEGER NOT NULL
                )
                """
            )
        )
        await session.execute(
            text(
                """
                CREATE TABLE imdb_titles_new (
                    tconst VARCHAR NOT NULL,
                    section VARCHAR NOT NULL,
                    title_type VARCHAR NOT NULL,
                    primary_title VARCHAR NOT NULL,
                    original_title VARCHAR NULL,
                    start_year INTEGER NULL,
                    end_year INTEGER NULL,
                    runtime_min INTEGER NULL,
                    genres VARCHAR[] NOT NULL DEFAULT '{}'::varchar[],
                    is_adult BOOLEAN NOT NULL DEFAULT false,
                    rating NUMERIC(3, 1) NOT NULL,
                    votes INTEGER NOT NULL,
                    wr NUMERIC(4, 2) NULL
                )
                """
            )
        )
        await session.execute(
            text(
                """
                CREATE TABLE imdb_episodes_new (
                    tconst VARCHAR NOT NULL,
                    parent_tconst VARCHAR NOT NULL,
                    season INTEGER NOT NULL,
                    episode INTEGER NOT NULL
                )
                """
            )
        )
        await session.commit()

    # 2. Batch insert ratings using COPY
    batch_size = 5000

    def _ratings_batch_iter() -> Iterator[list[tuple[str, Decimal, int]]]:
        chunk: list[tuple[str, Decimal, int]] = []
        for tc, (r, v) in ratings_map.items():
            chunk.append((tc, r, v))
            if len(chunk) >= batch_size:
                yield chunk
                chunk = []
        if chunk:
            yield chunk

    ratings_iter = _ratings_batch_iter()
    async with session_factory() as session:
        conn = await session.connection()
        raw_conn = await conn.get_raw_connection()
        driver_conn: Any = getattr(raw_conn, "driver_connection", None)
        if driver_conn is None:
            raise RuntimeError("Underlying driver_connection not available for COPY")
        while True:
            r_batch = await asyncio.to_thread(_next_batch_sync, ratings_iter)
            if r_batch is None:
                break
            await driver_conn.copy_records_to_table(
                "imdb_ratings_new",
                records=r_batch,
                columns=["tconst", "rating", "votes"],
            )
        await session.commit()

    # 3. Stream & batch insert basics -> imdb_titles_new using COPY
    titles_count = 0
    basics_iter = iter_basics_batches(basics_path, ratings_map, batch_size=batch_size)
    async with session_factory() as session:
        conn = await session.connection()
        raw_conn = await conn.get_raw_connection()
        driver_conn = getattr(raw_conn, "driver_connection", None)
        if driver_conn is None:
            raise RuntimeError("Underlying driver_connection not available for COPY")
        while True:
            t_batch = await asyncio.to_thread(_next_batch_sync, basics_iter)
            if t_batch is None:
                break
            title_records = [
                (
                    row.tconst,
                    row.section,
                    row.title_type,
                    row.primary_title,
                    row.original_title,
                    row.start_year,
                    row.end_year,
                    row.runtime_min,
                    row.genres,
                    row.is_adult,
                    row.rating,
                    row.votes,
                )
                for row in t_batch
            ]
            await driver_conn.copy_records_to_table(
                "imdb_titles_new",
                records=title_records,
                columns=[
                    "tconst",
                    "section",
                    "title_type",
                    "primary_title",
                    "original_title",
                    "start_year",
                    "end_year",
                    "runtime_min",
                    "genres",
                    "is_adult",
                    "rating",
                    "votes",
                ],
            )
            titles_count += len(t_batch)
        await session.commit()

    # 4. Stream & batch insert episodes -> imdb_episodes_new using COPY
    episodes_count = 0
    ep_iter = iter_episode_batches(episodes_path, ratings_map, batch_size=batch_size)
    async with session_factory() as session:
        conn = await session.connection()
        raw_conn = await conn.get_raw_connection()
        driver_conn = getattr(raw_conn, "driver_connection", None)
        if driver_conn is None:
            raise RuntimeError("Underlying driver_connection not available for COPY")
        while True:
            e_batch = await asyncio.to_thread(_next_batch_sync, ep_iter)
            if e_batch is None:
                break
            ep_records = [
                (row.tconst, row.parent_tconst, row.season, row.episode)
                for row in e_batch
            ]
            await driver_conn.copy_records_to_table(
                "imdb_episodes_new",
                records=ep_records,
                columns=["tconst", "parent_tconst", "season", "episode"],
            )
            episodes_count += len(e_batch)
        await session.commit()

    # 5. Compute C per section and precompute weighted rating wr (INGESTION §3.6.3)
    async with session_factory() as session:
        await session.execute(
            text(
                """
                WITH section_means AS (
                    SELECT section, CAST(AVG(rating) AS numeric(6, 4)) AS c_mean
                    FROM imdb_titles_new
                    GROUP BY section
                )
                UPDATE imdb_titles_new AS t
                SET wr = ROUND(
                    ((CAST(t.votes AS numeric) / (t.votes + :m)) * t.rating) +
                    ((CAST(:m AS numeric) / (t.votes + :m)) * sm.c_mean),
                    2
                )
                FROM section_means AS sm
                WHERE t.section = sm.section
                """
            ),
            {"m": wr_m},
        )
        await session.commit()

    # 6. Build PKs, FK, check constraint, indexes and ANALYZE before swap (INGESTION §3.6.4)
    async with session_factory() as session:
        await session.execute(
            text(
                "ALTER TABLE imdb_ratings_new ADD CONSTRAINT pk_imdb_ratings_new "
                "PRIMARY KEY (tconst)"
            )
        )
        await session.execute(
            text(
                "ALTER TABLE imdb_titles_new ADD CONSTRAINT pk_imdb_titles_new "
                "PRIMARY KEY (tconst)"
            )
        )
        await session.execute(
            text(
                "ALTER TABLE imdb_titles_new ADD CONSTRAINT fk_imdb_titles_new_ratings "
                "FOREIGN KEY (tconst) REFERENCES imdb_ratings_new(tconst) ON DELETE CASCADE"
            )
        )
        await session.execute(
            text(
                "ALTER TABLE imdb_titles_new ADD CONSTRAINT ck_imdb_titles_section "
                "CHECK (section IN ('movie', 'tv'))"
            )
        )
        await session.execute(
            text(
                "ALTER TABLE imdb_episodes_new ADD CONSTRAINT pk_imdb_episodes_new "
                "PRIMARY KEY (tconst)"
            )
        )
        await session.execute(
            text(
                "CREATE INDEX ix_imdb_titles_new_sec_year "
                "ON imdb_titles_new (section, start_year, tconst)"
            )
        )
        await session.execute(
            text(
                "CREATE INDEX ix_imdb_titles_new_sec_wr "
                "ON imdb_titles_new (section, wr DESC NULLS LAST, tconst)"
            )
        )
        await session.execute(
            text(
                "CREATE INDEX ix_imdb_titles_new_sec_votes "
                "ON imdb_titles_new (section, votes DESC NULLS LAST, tconst)"
            )
        )
        await session.execute(
            text(
                "CREATE INDEX ix_imdb_titles_new_sec_rating "
                "ON imdb_titles_new (section, rating DESC NULLS LAST, tconst)"
            )
        )
        await session.execute(
            text(
                "CREATE INDEX ix_imdb_titles_new_genres_gin "
                "ON imdb_titles_new USING gin (genres)"
            )
        )
        await session.execute(
            text(
                "CREATE INDEX ix_imdb_titles_new_title_trgm "
                "ON imdb_titles_new USING gin (primary_title gin_trgm_ops)"
            )
        )
        await session.execute(
            text(
                "CREATE INDEX ix_imdb_titles_new_orig_title_trgm "
                "ON imdb_titles_new USING gin (original_title gin_trgm_ops)"
            )
        )
        await session.execute(
            text(
                "CREATE INDEX ix_imdb_episodes_new_parent "
                "ON imdb_episodes_new (parent_tconst, season, episode)"
            )
        )
        await session.execute(
            text(
                "CREATE INDEX ix_imdb_titles_new_sec_runtime "
                "ON imdb_titles_new (section, runtime_min DESC NULLS LAST, tconst)"
            )
        )
        await session.execute(
            text(
                "CREATE INDEX ix_imdb_titles_new_sec_title "
                "ON imdb_titles_new (section, primary_title, tconst)"
            )
        )
        await session.execute(text("ANALYZE imdb_ratings_new, imdb_titles_new, imdb_episodes_new"))
        await session.commit()

    if fail_before_swap:
        raise RuntimeError("Simulated crash before atomic table swap")

    # 7. Atomic short transaction: drop old tables and rename *_new -> live names (INGESTION §3.6.5)
    async with session_factory() as session:
        await session.execute(
            text("DROP TABLE IF EXISTS imdb_episodes, imdb_titles, imdb_ratings CASCADE")
        )
        await session.execute(text("ALTER TABLE imdb_ratings_new RENAME TO imdb_ratings"))
        await session.execute(text("ALTER TABLE imdb_titles_new RENAME TO imdb_titles"))
        await session.execute(text("ALTER TABLE imdb_episodes_new RENAME TO imdb_episodes"))

        await session.execute(
            text("ALTER INDEX pk_imdb_ratings_new RENAME TO imdb_ratings_pkey")
        )
        await session.execute(
            text("ALTER INDEX pk_imdb_titles_new RENAME TO imdb_titles_pkey")
        )
        await session.execute(
            text("ALTER INDEX pk_imdb_episodes_new RENAME TO imdb_episodes_pkey")
        )
        await session.execute(
            text(
                "ALTER TABLE imdb_titles "
                "RENAME CONSTRAINT fk_imdb_titles_new_ratings TO imdb_titles_tconst_fkey"
            )
        )
        await session.execute(
            text(
                "ALTER INDEX ix_imdb_titles_new_sec_year "
                "RENAME TO ix_imdb_titles_section_start_year"
            )
        )
        await session.execute(
            text(
                "ALTER INDEX ix_imdb_titles_new_sec_wr "
                "RENAME TO ix_imdb_titles_section_wr_desc"
            )
        )
        await session.execute(
            text(
                "ALTER INDEX ix_imdb_titles_new_sec_votes "
                "RENAME TO ix_imdb_titles_section_votes_desc"
            )
        )
        await session.execute(
            text(
                "ALTER INDEX ix_imdb_titles_new_sec_rating "
                "RENAME TO ix_imdb_titles_section_rating_desc"
            )
        )
        await session.execute(
            text(
                "ALTER INDEX ix_imdb_titles_new_sec_runtime "
                "RENAME TO ix_imdb_titles_section_runtime_desc"
            )
        )
        await session.execute(
            text(
                "ALTER INDEX ix_imdb_titles_new_sec_title "
                "RENAME TO ix_imdb_titles_section_title_asc"
            )
        )
        await session.execute(
            text(
                "ALTER INDEX ix_imdb_titles_new_genres_gin "
                "RENAME TO ix_imdb_titles_genres_gin"
            )
        )
        await session.execute(
            text(
                "ALTER INDEX ix_imdb_titles_new_title_trgm "
                "RENAME TO ix_imdb_titles_primary_title_trgm"
            )
        )
        await session.execute(
            text(
                "ALTER INDEX ix_imdb_titles_new_orig_title_trgm "
                "RENAME TO ix_imdb_titles_original_title_trgm"
            )
        )
        await session.execute(
            text(
                "ALTER INDEX ix_imdb_episodes_new_parent "
                "RENAME TO ix_imdb_episodes_parent_season_ep"
            )
        )
        await session.commit()

    return {
        "ratings": len(ratings_map),
        "titles": titles_count,
        "episodes": episodes_count,
    }


async def _run_portable_load_and_swap(
    session: Any,
    ratings_map: dict[str, tuple[Decimal, int]],
    basics_path: Path,
    episodes_path: Path,
    *,
    wr_m: int,
    fail_before_swap: bool = False,
) -> dict[str, int]:
    """In-memory / SQLite staging and atomic swap implementation for unit tests."""
    session.imdb_ratings_new = {}
    session.imdb_titles_new = {}
    session.imdb_episodes_new = {}

    for tconst, (rating, votes) in ratings_map.items():
        session.imdb_ratings_new[tconst] = {
            "tconst": tconst,
            "rating": rating,
            "votes": votes,
        }

    titles_list: list[ImdbTitleRow] = []
    for batch in await asyncio.to_thread(
        lambda: list(iter_basics_batches(basics_path, ratings_map))
    ):
        titles_list.extend(batch)

    sec_sums: dict[str, list[Decimal]] = {"movie": [], "tv": []}
    for row in titles_list:
        sec_sums[row.section].append(row.rating)

    sec_means: dict[str, Decimal] = {}
    for sec, vals in sec_sums.items():
        sec_means[sec] = (sum(vals) / Decimal(len(vals))) if vals else Decimal("0.0")

    for row in titles_list:
        wr = compute_weighted_rating(row.rating, row.votes, sec_means[row.section], wr_m)
        session.imdb_titles_new[row.tconst] = {
            "tconst": row.tconst,
            "section": row.section,
            "title_type": row.title_type,
            "primary_title": row.primary_title,
            "original_title": row.original_title,
            "start_year": row.start_year,
            "end_year": row.end_year,
            "runtime_min": row.runtime_min,
            "genres": row.genres,
            "is_adult": row.is_adult,
            "rating": row.rating,
            "votes": row.votes,
            "wr": wr,
        }

    episodes_list: list[ImdbEpisodeRow] = []
    for ep_batch in await asyncio.to_thread(
        lambda: list(iter_episode_batches(episodes_path, ratings_map))
    ):
        episodes_list.extend(ep_batch)

    for ep in episodes_list:
        session.imdb_episodes_new[ep.tconst] = {
            "tconst": ep.tconst,
            "parent_tconst": ep.parent_tconst,
            "season": ep.season,
            "episode": ep.episode,
        }

    if fail_before_swap:
        raise RuntimeError("Simulated crash before atomic table swap")

    session.imdb_ratings = dict(session.imdb_ratings_new)
    session.imdb_titles = dict(session.imdb_titles_new)
    session.imdb_episodes = dict(session.imdb_episodes_new)
    session.imdb_ratings_new.clear()
    session.imdb_titles_new.clear()
    session.imdb_episodes_new.clear()

    return {
        "ratings": len(session.imdb_ratings),
        "titles": len(session.imdb_titles),
        "episodes": len(session.imdb_episodes),
    }


async def run_imdb_refresh(
    job_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    http_client: httpx.AsyncClient | None = None,
    started_by: uuid.UUID | None = None,
) -> dict[str, int]:
    """Execute the imdb_refresh bulk job safely and idempotently."""
    settings = get_settings()
    payload = payload or {}
    factory = session_factory or async_session_maker
    if not started_by and payload.get("started_by"):
        started_by = uuid.UUID(str(payload["started_by"]))

    raw_downloads = (
        payload.get("downloads_dir")
        or getattr(settings, "downloads_dir", "/app/downloads")
    )
    downloads_dir = Path(str(raw_downloads))
    raw_min_votes = payload.get("min_votes")
    if raw_min_votes is None:
        raw_min_votes = getattr(settings, "imdb_min_votes", 100)
    min_votes = int(raw_min_votes) if raw_min_votes is not None else 100
    raw_wr_m = payload.get("wr_m")
    if raw_wr_m is None:
        raw_wr_m = getattr(settings, "imdb_wr_m", 1000)
    wr_m = int(raw_wr_m) if raw_wr_m is not None else 1000
    fail_before_swap = bool(payload.get("fail_before_swap", False))

    # 1. Clean file leftovers before starting
    await asyncio.to_thread(_clean_imdb_downloads, downloads_dir)

    async with factory() as session:
        run_record = await start_ingestion_run(
            session, source="imdb", started_by=started_by
        )
        run_id = run_record.id
        await session.commit()

    counts: dict[str, int] = {}
    try:
        if (
            "ratings_path" in payload
            and "basics_path" in payload
            and "episodes_path" in payload
        ):
            ratings_path = Path(payload["ratings_path"])
            basics_path = Path(payload["basics_path"])
            episodes_path = Path(payload["episodes_path"])
        else:
            ratings_path, basics_path, episodes_path = await _download_imdb_files(
                downloads_dir, http_client=http_client
            )

        # 2. Stream ratings in background thread
        ratings_map = await asyncio.to_thread(
            parse_ratings_map, ratings_path, min_votes=min_votes
        )
        if not ratings_map:
            raise ValueError("IMDb refresh found 0 ratings meeting minimum vote threshold.")

        # 3. Check dialect and execute staging + atomic swap
        async with factory() as session:
            dialect = session.get_bind().dialect.name
        if dialect == "postgresql":  # opens its own sessions; none is kept idle meanwhile
            counts = await _run_postgres_load_and_swap(
                factory,
                ratings_map,
                basics_path,
                episodes_path,
                wr_m=wr_m,
                fail_before_swap=fail_before_swap,
            )
        else:
            async with factory() as session:
                counts = await _run_portable_load_and_swap(
                    session,
                    ratings_map,
                    basics_path,
                    episodes_path,
                    wr_m=wr_m,
                    fail_before_swap=fail_before_swap,
                )

        async with factory() as session:
            await complete_ingestion_run(
                session,
                run_id,
                counts=counts,
                log_tail=(
                    f"IMDb refresh complete: {counts['ratings']} ratings, "
                    f"{counts['titles']} titles, {counts['episodes']} episodes."
                ),
            )
            await session.commit()

        return counts

    except (Exception, asyncio.CancelledError) as exc:
        logger.exception("IMDb refresh failed for job %s", job_id)
        async with factory() as session:
            await fail_ingestion_run(
                session,
                run_id,
                counts=counts,
                error_log=f"Failed: {describe_failure(exc)}",
            )
            await session.commit()
        raise
    finally:
        await asyncio.to_thread(_clean_imdb_downloads, downloads_dir)
