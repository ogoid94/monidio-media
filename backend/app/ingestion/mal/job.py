"""MAL seasonal stats sync job handler (INGESTION §2)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.datetime_utils import current_anime_season
from app.core.db import async_session_maker
from app.ingestion.mal.client import SEASONS, MalScraperClient
from app.ingestion.mal.stats import upsert_mal_stats_batch
from app.ingestion.mal.upload import run_mal_upload
from app.ingestion.runs import (
    complete_ingestion_run,
    describe_failure,
    fail_ingestion_run,
    start_ingestion_run,
)


def compute_target_seasons(
    now: datetime | None = None,
    *,
    full_history: bool = False,
) -> list[tuple[int, str]]:
    """Compute list of (year, season) pairs from current_year - 1 (or 1965) to next season."""
    current = now or datetime.now(UTC)
    current_season_str, current_year = current_anime_season(current)
    current_season_idx = SEASONS.index(current_season_str.lower())

    start_year = 1965 if full_history else (current_year - 1)
    pairs: list[tuple[int, str]] = []

    for year in range(start_year, current_year):
        for s in SEASONS:
            pairs.append((year, s))

    # Current year up to current season + 1 (next season)
    for idx in range(0, min(current_season_idx + 2, 4)):
        pairs.append((current_year, SEASONS[idx]))

    if current_season_idx == 3:
        pairs.append((current_year + 1, SEASONS[0]))

    return pairs


async def run_mal_sync(
    job_id: uuid.UUID,
    payload: dict[str, Any],
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    mal_client: MalScraperClient | None = None,
    started_by: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Execute the MAL seasonal HTML scraper sync job, or load an uploaded file (`stored_path`)."""
    maker = session_factory or async_session_maker
    if not started_by and payload and payload.get("started_by"):
        started_by = uuid.UUID(str(payload["started_by"]))
    if payload and payload.get("stored_path"):
        return await run_mal_upload(
            job_id, Path(str(payload["stored_path"])), session_factory=maker, started_by=started_by
        )

    async with maker() as session:
        run = await start_ingestion_run(session, source="mal", started_by=started_by)
        run_id = run.id
        await session.commit()

    seasons_fetched = 0
    upserted_total = 0

    try:
        client = mal_client or MalScraperClient()

        custom_seasons = payload.get("seasons")
        if isinstance(custom_seasons, list) and custom_seasons:
            target_seasons = [(int(item[0]), str(item[1])) for item in custom_seasons]
        else:
            full_history = bool(payload.get("full_history", False))
            target_seasons = compute_target_seasons(full_history=full_history)

        for year, season in target_seasons:
            season_rows = await client.fetch_season(year, season)
            seasons_fetched += 1
            if season_rows:
                async with maker() as session:
                    upserted_total += await upsert_mal_stats_batch(session, season_rows)
                    await session.commit()

        counts = {
            "seasons_fetched": seasons_fetched,
            "upserted": upserted_total,
        }
        async with maker() as session:
            await complete_ingestion_run(
                session,
                run_id,
                counts=counts,
                log_tail=(
                    f"Completed MAL seasonal scrape across {seasons_fetched} "
                    f"seasons ({upserted_total} rows)."
                ),
            )
            await session.commit()
        return counts

    except (Exception, asyncio.CancelledError) as exc:
        counts = {
            "seasons_fetched": seasons_fetched,
            "upserted": upserted_total,
        }
        async with maker() as session:
            await fail_ingestion_run(session, run_id, counts, describe_failure(exc))
            await session.commit()
        raise
