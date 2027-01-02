"""Background job that loads an uploaded board game CSV (INGESTION §6)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import Insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.boardgames.models import BoardGame
from app.boardgames.parser import COLUMNS, CsvReport, GameRow, read_boardgame_csv
from app.catalog.schemas import BoardGameUpsertItem
from app.catalog.service import bulk_upsert_boardgames
from app.core.db import async_session_maker
from app.core.uploads import delete_upload_file
from app.ingestion.runs import (
    complete_ingestion_run,
    describe_failure,
    fail_ingestion_run,
    start_ingestion_run,
)

logger = logging.getLogger(__name__)

BATCH_SIZE = 500
STORED_COLUMNS = (*COLUMNS, "subdomains", "subdomain_ranks")
_NAME_LISTS = ("designers", "categories", "mechanics", "subdomains")


def _upsert_statement() -> Insert:
    """Upsert one game; empty cells keep the stored value."""
    stmt = pg_insert(BoardGame)
    update: dict[str, Any] = {"updated_at": stmt.excluded.updated_at}
    for column in STORED_COLUMNS:
        if column == "bgg_id":
            continue
        new, old = stmt.excluded[column], getattr(BoardGame, column)
        if column in _NAME_LISTS:
            update[column] = case((func.cardinality(new) > 0, new), else_=old)
        else:
            update[column] = func.coalesce(new, old)
    return stmt.on_conflict_do_update(index_elements=[BoardGame.media_id], set_=update)


async def _write_games(session: AsyncSession, games: Sequence[GameRow]) -> None:
    media_ids = await bulk_upsert_boardgames(
        session,
        [
            BoardGameUpsertItem(
                bgg_id=g["bgg_id"], title=g["title"], release_year=g["release_year"]
            )
            for g in games
        ],
    )
    now = datetime.now(UTC)
    rows: list[dict[str, Any]] = []
    for game in games:
        row = {column: game.get(column) for column in STORED_COLUMNS}
        for column in _NAME_LISTS:
            row[column] = row[column] or []
        rows.append({**row, "media_id": media_ids[game["bgg_id"]], "updated_at": now})
    await session.execute(_upsert_statement(), rows)


def _report(report: CsvReport, added: int, updated: int) -> tuple[dict[str, int], str]:
    counts = {
        "added": added,
        "updated": updated,
        "expansions_skipped": report.expansions,
        "rejected": report.rejected,
    }
    lines = [f"{added} added, {updated} updated."]
    if report.rejected:
        lines.append(f"{report.rejected} rows rejected:")
        lines += report.rejections
    return counts, "\n".join(lines)


async def run_boardgame_import(
    job_id: uuid.UUID,
    payload: dict[str, Any],
    *,
    started_by: uuid.UUID | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> dict[str, int]:
    """Load the uploaded file in one transaction, then delete it.

    A lost lease cancels the job before the commit and keeps the file for the next attempt.
    """
    maker = session_factory or async_session_maker
    path = Path(str(payload["stored_path"]))

    async with maker() as session:
        run = await start_ingestion_run(session, "boardgames", started_by=started_by)
        run_id = run.id
        await session.commit()

    try:
        async with maker() as session:
            known_ids = set(await session.scalars(select(BoardGame.bgg_id)))
            report = CsvReport()
            batches = read_boardgame_csv(path, report, BATCH_SIZE)
            added = updated = 0
            while batch := await asyncio.to_thread(next, batches, None):
                await _write_games(session, batch)
                known = sum(game["bgg_id"] in known_ids for game in batch)
                updated += known
                added += len(batch) - known
            counts, log = _report(report, added, updated)
            await complete_ingestion_run(session, run_id, counts, log)
            await session.commit()
    except (Exception, asyncio.CancelledError) as exc:
        async with maker() as session:
            await fail_ingestion_run(session, run_id, {}, describe_failure(exc))
            await session.commit()
        if isinstance(exc, asyncio.CancelledError):
            logger.warning("Board game import %s cancelled; keeping the file.", job_id)
        else:
            await asyncio.to_thread(delete_upload_file, path)
        raise
    await asyncio.to_thread(delete_upload_file, path)
    return counts
