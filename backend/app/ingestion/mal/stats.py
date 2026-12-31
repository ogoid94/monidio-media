"""Writing to `mal_stats`."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.models import mal_stats_table


async def upsert_mal_stats_batch(
    session: AsyncSession,
    rows: list[dict[str, Any]],
    *,
    keep_known: bool = False,
) -> int:
    """Upsert a batch of MAL stats into mal_stats table.

    With `keep_known`, a missing score or member count never replaces a stored one.
    """
    if not rows:
        return 0
    now = datetime.now(UTC)
    values = [{**r, "refreshed_at": now} for r in rows]
    for i in range(0, len(values), 1000):
        chunk = values[i : i + 1000]
        insert_stmt = pg_insert(mal_stats_table).values(chunk)
        score: Any = insert_stmt.excluded.score
        members: Any = insert_stmt.excluded.members
        if keep_known:
            score = func.coalesce(score, mal_stats_table.c.score)
            members = func.coalesce(func.nullif(members, 0), mal_stats_table.c.members)
        upsert_stmt = insert_stmt.on_conflict_do_update(
            index_elements=["mal_id"],
            set_={
                "score": score,
                "members": members,
                "mal_url": insert_stmt.excluded.mal_url,
                "refreshed_at": insert_stmt.excluded.refreshed_at,
            },
        )
        await session.execute(upsert_stmt)
    return len(values)
