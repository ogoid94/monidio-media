"""Statistics of books, board games and video games (S-14), kept apart from watch time."""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.kinds import TitleKind
from app.stats.schemas import TitleSectionStats, YearCount

_SECTIONS: tuple[TitleKind, ...] = ("book", "boardgame", "game")

_LIBRARY_SQL = text(
    """
    SELECT m.kind, COUNT(*) AS titles,
           COUNT(*) FILTER (WHERE le.status = 'completed') AS finished,
           SUM(le.hours_played) AS hours_played
    FROM library_entries le
    JOIN media m ON m.id = le.media_id
    WHERE le.user_id = :uid AND m.kind IN ('book', 'boardgame', 'game')
    GROUP BY m.kind
    """
)
_EVENTS_SQL = text(
    """
    SELECT m.kind, EXTRACT(YEAR FROM we.watched_at AT TIME ZONE :tz)::int AS year,
           COUNT(*) AS events
    FROM watch_events we
    JOIN media m ON m.id = we.media_id
    WHERE we.user_id = :uid AND m.kind IN ('book', 'boardgame', 'game')
    GROUP BY 1, 2
    ORDER BY 1, 2
    """
)
_RATINGS_SQL = text(
    """
    SELECT m.kind, ROUND(AVG(r.rating), 2) AS average_rating
    FROM ratings r
    JOIN media m ON m.id = r.media_id
    WHERE r.user_id = :uid AND m.kind IN ('book', 'boardgame', 'game')
    GROUP BY m.kind
    """
)


async def compute_title_sections(
    session: AsyncSession, user_id: uuid.UUID, timezone: str, current_year: int
) -> list[TitleSectionStats]:
    """Return one item per section, also for empty ones."""
    result = {section: TitleSectionStats(section=section) for section in _SECTIONS}
    for row in (await session.execute(_LIBRARY_SQL, {"uid": user_id})).mappings():
        stats = result[row["kind"]]
        stats.titles = row["titles"]
        stats.finished = row["finished"]
        stats.hours_played = float(row["hours_played"]) if row["hours_played"] else None
    for row in (
        await session.execute(_EVENTS_SQL, {"uid": user_id, "tz": timezone})
    ).mappings():
        stats = result[row["kind"]]
        stats.events += row["events"]
        if row["year"] is not None:
            stats.by_year.append(YearCount(year=row["year"], count=row["events"]))
        if row["year"] == current_year:
            stats.events_this_year = row["events"]
    for row in (await session.execute(_RATINGS_SQL, {"uid": user_id})).mappings():
        result[row["kind"]].average_rating = float(row["average_rating"])
    return list(result.values())
