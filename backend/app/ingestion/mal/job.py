"""MAL seasonal stats sync job handler (INGESTION §2)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.db import async_session_maker
from app.ingestion.mal.client import SEASONS, MalApiClient
from app.ingestion.models import mal_stats_table
from app.ingestion.runs import (
    complete_ingestion_run,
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
    month = current.month
    if month in (1, 2, 3):
        current_season_idx = 0  # winter
    elif month in (4, 5, 6):
        current_season_idx = 1  # spring
    elif month in (7, 8, 9):
        current_season_idx = 2  # summer
    else:
        current_season_idx = 3  # fall

    start_year = 1965 if full_history else (current.year - 1)
    pairs: list[tuple[int, str]] = []

    for year in range(start_year, current.year):
        for s in SEASONS:
            pairs.append((year, s))

    # Current year up to current season + 1 (next season)
    for idx in range(0, min(current_season_idx + 2, 4)):
        pairs.append((current.year, SEASONS[idx]))

    if current_season_idx == 3:
        pairs.append((current.year + 1, SEASONS[0]))

    return pairs


async def upsert_mal_stats_batch(
    session: AsyncSession,
    rows: list[dict[str, Any]],
) -> int:
    """Upsert a batch of MAL stats into mal_stats table."""
    if not rows:
        return 0
    now = datetime.now(UTC)
    values = [{**r, "refreshed_at": now} for r in rows]
    for i in range(0, len(values), 1000):
        chunk = values[i : i + 1000]
        insert_stmt = pg_insert(mal_stats_table).values(chunk)
        upsert_stmt = insert_stmt.on_conflict_do_update(
            index_elements=["mal_id"],
            set_={
                "score": insert_stmt.excluded.score,
                "members": insert_stmt.excluded.members,
                "mal_url": insert_stmt.excluded.mal_url,
                "refreshed_at": insert_stmt.excluded.refreshed_at,
            },
        )
        await session.execute(upsert_stmt)
    return len(values)


async def run_mal_sync(
    job_id: uuid.UUID,
    payload: dict[str, Any],
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    mal_client: MalApiClient | None = None,
) -> dict[str, Any]:
    """Execute the MAL API v2 seasonal sync job."""
    maker = session_factory or async_session_maker
    settings = get_settings()

    async with maker() as session:
        run = await start_ingestion_run(session, source="mal")
        run_id = run.id
        await session.commit()

    seasons_fetched = 0
    upserted_total = 0

    try:
        client = mal_client or MalApiClient(client_id=settings.mal_client_id)
        if not client.client_id:
            raise ValueError("MAL_CLIENT_ID is required to run mal_sync.")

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
                    f"Completed MAL sync across {seasons_fetched} "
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
            await fail_ingestion_run(session, run_id, counts=counts, error_log=str(exc))
            await session.commit()
        raise
