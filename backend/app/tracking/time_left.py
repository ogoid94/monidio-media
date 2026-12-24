"""Time left on Watching and Plan to watch titles, and forgotten shows (T-15, T-16)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.tracking.schemas import LibraryTimeLeftResponse, TimeLeftItem, TimeLeftTotal

FORGOTTEN_AFTER_DAYS = 60

# Counts only released, unwatched episodes (specials excluded). Unknown runtimes count as 0.
_TIME_LEFT_SQL = text(
    """
    WITH entries AS (
        SELECT le.media_id, le.status, le.status_updated_at, m.kind
        FROM library_entries le
        JOIN media m ON m.id = le.media_id
        WHERE le.user_id = :user_id AND le.status IN ('watching', 'plan_to_watch')
    ),
    watched_episodes AS (
        SELECT DISTINCT media_id, season_number, episode_number
        FROM watch_events
        WHERE user_id = :user_id AND season_number > 0
    ),
    show_episodes AS (
        SELECT ep.show_media_id AS media_id, NULLIF(ep.runtime, 0) AS runtime,
               ep.season_number > 0 AND ep.air_date <= :today
                   AND we.media_id IS NULL AS is_left
        FROM entries e
        JOIN episodes ep ON ep.show_media_id = e.media_id
        LEFT JOIN watched_episodes we
            ON we.media_id = ep.show_media_id
           AND we.season_number = ep.season_number
           AND we.episode_number = ep.episode_number
        WHERE e.kind = 'tv'
    ),
    tv AS (
        SELECT media_id, COUNT(*) FILTER (WHERE is_left) AS episodes,
               COALESCE(SUM(runtime) FILTER (WHERE is_left), 0)
                   + COUNT(*) FILTER (WHERE is_left AND runtime IS NULL)
                   * COALESCE(AVG(runtime), 0) AS minutes
        FROM show_episodes
        GROUP BY media_id
    ),
    anime_aired AS (
        SELECT e.media_id, COALESCE(ae.duration_min, 0) AS duration_min,
               CASE
                   WHEN ae.status = 'NOT_YET_RELEASED' THEN 0
                   WHEN ae.status = 'RELEASING' AND ae.next_airing_episode IS NOT NULL
                       THEN LEAST(ae.next_airing_episode - 1, NULLIF(ae.episodes, 0))
                   ELSE COALESCE(ae.episodes, 0)
               END AS aired
        FROM entries e
        JOIN anime_entries ae ON ae.media_id = e.media_id
    ),
    anime AS (
        SELECT a.media_id, a.duration_min,
               GREATEST(0, a.aired - (
                   SELECT COUNT(DISTINCT we.episode_number) FROM watch_events we
                   WHERE we.user_id = :user_id AND we.media_id = a.media_id
                     AND we.season_number IS NULL AND we.episode_number <= a.aired
               )) AS episodes
        FROM anime_aired a
    ),
    last_watch AS (
        SELECT we.media_id, MAX(COALESCE(we.watched_at, we.created_at)) AS last_watched_at
        FROM watch_events we
        JOIN entries e ON e.media_id = we.media_id
        WHERE we.user_id = :user_id
        GROUP BY we.media_id
    )
    SELECT e.media_id, e.status, e.kind,
           COALESCE(tv.episodes, anime.episodes, 0)::int AS episodes,
           ROUND(COALESCE(tv.minutes, anime.episodes * anime.duration_min, mv.runtime, 0))::int
               AS minutes,
           GREATEST(lw.last_watched_at, e.status_updated_at) AS last_activity_at
    FROM entries e
    LEFT JOIN tv ON tv.media_id = e.media_id
    LEFT JOIN anime ON anime.media_id = e.media_id
    LEFT JOIN movies mv ON mv.media_id = e.media_id AND mv.release_date <= :today
    LEFT JOIN last_watch lw ON lw.media_id = e.media_id
    """
)


async def get_library_time_left(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    now: datetime | None = None,
) -> LibraryTimeLeftResponse:
    """Return time left per Watching title, plus totals for Watching and Plan to watch."""
    current = now or datetime.now(UTC)
    cutoff = current - timedelta(days=FORGOTTEN_AFTER_DAYS)
    rows = (
        await session.execute(_TIME_LEFT_SQL, {"user_id": user_id, "today": current.date()})
    ).mappings().all()

    items: list[TimeLeftItem] = []
    totals = {"watching": TimeLeftTotal(), "plan_to_watch": TimeLeftTotal()}
    for row in rows:
        total = totals[row["status"]]
        if row["episodes"] or row["minutes"]:
            total.titles += 1
            total.episodes += row["episodes"]
            total.minutes += row["minutes"]
        if row["status"] == "watching":
            items.append(
                TimeLeftItem(
                    media_id=row["media_id"],
                    episodes=row["episodes"],
                    minutes=row["minutes"],
                    # Caught-up shows are waiting for new episodes, not forgotten
                    is_forgotten=row["kind"] != "movie"
                    and row["episodes"] > 0
                    and row["last_activity_at"] < cutoff,
                )
            )
    return LibraryTimeLeftResponse(items=items, **totals)
