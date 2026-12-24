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
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.boardgames.models import BoardGame
from app.boardgames.parser import COLUMNS, GameRow, ParsedCsv, parse_boardgame_csv
from app.catalog.schemas import BoardGameUpsertItem
from app.catalog.service import bulk_upsert_boardgames
from app.core.db import async_session_maker
from app.core.uploads import delete_upload_file
from app.ingestion.runs import complete_ingestion_run, fail_ingestion_run, start_ingestion_run

logger = logging.getLogger(__name__)

DEFAULT_PER_YEAR = 50
CHUNK_SIZE = 500
_NAME_LISTS = ("designers", "categories", "mechanics")


async def _write_games(session: AsyncSession, games: Sequence[GameRow]) -> None:
    """Upsert games; empty cells keep the stored value."""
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
    for start in range(0, len(games), CHUNK_SIZE):
        rows: list[dict[str, Any]] = []
        for game in games[start : start + CHUNK_SIZE]:
            row = {column: game.get(column) for column in COLUMNS}
            for column in _NAME_LISTS:
                row[column] = row[column] or []
            rows.append({**row, "media_id": media_ids[game["bgg_id"]], "updated_at": now})
        stmt = pg_insert(BoardGame).values(rows)
        update: dict[str, Any] = {"updated_at": now}
        for column in COLUMNS:
            if column == "bgg_id":
                continue
            new, old = stmt.excluded[column], getattr(BoardGame, column)
            if column in _NAME_LISTS:
                update[column] = case((func.cardinality(new) > 0, new), else_=old)
            else:
                update[column] = func.coalesce(new, old)
        await session.execute(
            stmt.on_conflict_do_update(index_elements=[BoardGame.media_id], set_=update)
        )


def _report(parsed: ParsedCsv, added: int, updated: int) -> tuple[dict[str, int], str]:
    counts = {
        "added": added,
        "updated": updated,
        "left_out": parsed.left_out,
        "expansions_skipped": parsed.expansions,
        "rejected": parsed.rejected,
    }
    lines = [f"{added} added, {updated} updated, {parsed.left_out} left out."]
    if parsed.rejected:
        lines.append(f"{parsed.rejected} rows rejected:")
        lines += parsed.rejections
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
    per_year = int(payload.get("per_year") or DEFAULT_PER_YEAR)

    async with maker() as session:
        run = await start_ingestion_run(session, "boardgames", started_by=started_by)
        run_id = run.id
        await session.commit()

    try:
        async with maker() as session:
            known_ids = set(await session.scalars(select(BoardGame.bgg_id)))
            parsed = await asyncio.to_thread(parse_boardgame_csv, path, known_ids, per_year)
            await _write_games(session, parsed.games)
            updated = sum(game["bgg_id"] in known_ids for game in parsed.games)
            counts, log = _report(parsed, len(parsed.games) - updated, updated)
            await complete_ingestion_run(session, run_id, counts, log)
            await session.commit()
    except asyncio.CancelledError:
        logger.warning("Board game import %s cancelled; keeping the file.", job_id)
        raise
    except Exception as exc:
        async with maker() as session:
            await fail_ingestion_run(session, run_id, {}, str(exc))
            await session.commit()
        await asyncio.to_thread(delete_upload_file, path)
        raise
    await asyncio.to_thread(delete_upload_file, path)
    return counts
