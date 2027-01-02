"""Anime releases for the calendar: TMDB air dates mapped via AniBridge (PRD C-3, R62)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import defaultdict
from collections.abc import Collection
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.calendar.schemas import CalendarReleaseItem
from app.catalog.anibridge import map_episode_across_ranges, parse_scope
from app.screen.client import TmdbApiClient
from app.screen.service import fetch_tmdb_episode_dates

logger = logging.getLogger(__name__)

type Window = tuple[date, date]
# (tmdb_id, season_number, episode_number)
type TmdbEpisode = tuple[int, int, int]

TMDB_CONCURRENCY = 5
#: After this the calendar opens with what there is, and AniList's next airing times
TMDB_DEADLINE_SECONDS = 8.0
_FRANCHISE_RELATIONS = [
    "PREQUEL",
    "SEQUEL",
    "PARENT",
    "SIDE_STORY",
    "SPIN_OFF",
    "SUMMARY",
    "ALTERNATIVE",
]


def as_date(val: Any) -> date | None:
    """Coerce a datetime, date or ISO string to a date, or None."""
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        try:
            return date.fromisoformat(val.strip()[:10])
        except ValueError:
            return None
    return None


def as_uuid(val: Any) -> uuid.UUID:
    """Coerce a value to a UUID object."""
    return val if isinstance(val, uuid.UUID) else uuid.UUID(str(val))


async def get_anime_releases(
    session: AsyncSession,
    user_id: uuid.UUID,
    window: Window,
    user_tz: ZoneInfo,
    *,
    tmdb_client: TmdbApiClient | None = None,
) -> list[CalendarReleaseItem]:
    """Return followed anime episodes in the window."""
    rows = (
        await session.execute(
            text(
                """
                SELECT
                    av.media_id,
                    av.anilist_id,
                    av.display_title,
                    av.cover_image,
                    av.episodes,
                    av.next_airing_at,
                    av.next_airing_episode,
                    le.status AS library_status
                FROM library_entries le
                JOIN anime_view av ON av.media_id = le.media_id
                WHERE le.user_id = :uid
                  AND le.is_followed = true
                ORDER BY av.display_title ASC
                """
            ),
            {"uid": user_id},
        )
    ).mappings().all()
    if not rows:
        return []

    anime_by_id = {int(r["anilist_id"]): r for r in rows}
    franchises = await _load_franchises(session, sorted(anime_by_id))
    edges = await _load_edges(session, sorted(set().union(*franchises.values())))

    shows_by_anime: dict[int, set[int]] = defaultdict(set)
    for edge in edges:
        shows_by_anime[edge["anilist_id"]].add(edge["tmdb_id"])
    air_dates = await _load_air_dates(
        session, set().union(*shows_by_anime.values()), window, tmdb_client
    )

    items: list[CalendarReleaseItem] = []
    placed: set[TmdbEpisode] = set()

    # A. Episodes AniBridge maps directly to a followed entry
    for edge in edges:
        anime = anime_by_id.get(edge["anilist_id"])
        if anime is None:
            continue
        for anilist_ep, tmdb_ep in _episode_pairs(edge, anime["episodes"]):
            key = (edge["tmdb_id"], edge["season"], tmdb_ep)
            if key in air_dates:
                placed.add(key)
                items.append(_tmdb_item(anime, key, anilist_ep, air_dates[key]))

    # B. Episodes no mapping claims (e.g. a new season) go to a followed entry of the franchise
    fallback: dict[int, int] = {}
    for anilist_id in sorted(anime_by_id):
        shows = shows_by_anime.get(anilist_id) or {
            tmdb_id
            for related in franchises[anilist_id]
            for tmdb_id in shows_by_anime.get(related, ())
        }
        for tmdb_id in shows:
            fallback.setdefault(tmdb_id, anilist_id)
    for key, info in air_dates.items():
        if key not in placed and key[0] in fallback:
            item = _tmdb_item(anime_by_id[fallback[key[0]]], key, key[2], info)
            # TMDB numbering, which may not match the AniList entry
            item.can_mark_watched = False
            items.append(item)

    # C. AniList's next airing time for anime without dated TMDB episodes
    dated = {it.media_id for it in items}
    for row in rows:
        if as_uuid(row["media_id"]) in dated:
            continue
        air_date = _local_date(row["next_airing_at"], user_tz)
        if air_date is not None and window[0] <= air_date <= window[1]:
            items.append(_next_airing_item(row, air_date))

    return list({it.id: it for it in reversed(items)}.values())


async def _load_franchises(
    session: AsyncSession,
    anilist_ids: list[int],
) -> dict[int, set[int]]:
    """Return each followed anime with its related entries, up to two relations away."""
    franchises = {aid: {aid} for aid in anilist_ids}
    # Which followed anime led to an entry
    origins = {aid: {aid} for aid in anilist_ids}

    async def _relations(ids: list[int]) -> list[tuple[int, int, str]]:
        res = await session.execute(
            text(
                """
                SELECT anilist_id, related_anilist_id, relation_type
                FROM anime_relations
                WHERE anilist_id = ANY(:aids)
                  AND relation_type = ANY(:rtypes)
                """
            ),
            {"aids": ids, "rtypes": _FRANCHISE_RELATIONS},
        )
        return [(int(src), int(rel), str(kind)) for src, rel, kind in res.all()]

    main_story: set[int] = set()
    for src, related, kind in await _relations(anilist_ids):
        for origin in origins[src]:
            franchises[origin].add(related)
        origins.setdefault(related, set()).update(origins[src])
        if kind in ("PREQUEL", "SEQUEL", "PARENT"):
            main_story.add(related)
    if main_story:
        for src, related, _ in await _relations(sorted(main_story)):
            for origin in origins.get(src, ()):
                franchises[origin].add(related)
    return franchises


async def _load_edges(session: AsyncSession, anilist_ids: list[int]) -> list[dict[str, Any]]:
    """Return AniBridge mappings between these anime and regular TMDB seasons."""
    rows = (
        await session.execute(
            text(
                """
                SELECT
                    source_provider,
                    source_id,
                    source_scope,
                    target_provider,
                    target_id,
                    target_scope,
                    source_start,
                    source_end,
                    target_segments,
                    ratio
                FROM anibridge_mappings
                WHERE (source_provider = 'anilist' AND source_id = ANY(:aids)
                       AND target_provider = 'tmdb_show')
                   OR (target_provider = 'anilist' AND target_id = ANY(:aids)
                       AND source_provider = 'tmdb_show')
                """
            ),
            {"aids": anilist_ids},
        )
    ).mappings().all()
    edges = []
    for row in rows:
        from_anilist = row["source_provider"] == "anilist"
        season = parse_scope(row["target_scope"] if from_anilist else row["source_scope"])
        if season:
            edges.append(
                {
                    **row,
                    "from_anilist": from_anilist,
                    "anilist_id": int(row["source_id"] if from_anilist else row["target_id"]),
                    "tmdb_id": int(row["target_id"] if from_anilist else row["source_id"]),
                    "season": season,
                }
            )
    return edges


def _episode_pairs(edge: dict[str, Any], total_episodes: int | None) -> list[tuple[int, int]]:
    """Return (AniList episode, TMDB episode) pairs of a mapping in either direction."""
    from_anilist = edge["from_anilist"]
    pairs, _ = map_episode_across_ranges(
        source_start=edge["source_start"],
        source_end=edge["source_end"],
        target_segments=edge["target_segments"] or [],
        ratio=edge["ratio"],
        source_max_ep=total_episodes if from_anilist else None,
        target_max_ep=None if from_anilist else total_episodes,
        fallback_open_length=24,
    )
    return pairs if from_anilist else [(target, source) for source, target in pairs]


async def _load_air_dates(
    session: AsyncSession,
    tmdb_ids: Collection[int],
    window: Window,
    tmdb_client: TmdbApiClient | None,
) -> dict[TmdbEpisode, tuple[date, str | None]]:
    """Return {(tmdb_id, season, episode): (air_date, name)} for episodes in the window.

    Uses stored shows first and TMDB for the rest, when a client is given.
    """
    if not tmdb_ids:
        return {}
    rows = (
        await session.execute(
            text(
                """
                SELECT
                    s.tmdb_id,
                    e.season_number,
                    e.episode_number,
                    e.name,
                    e.air_date
                FROM shows s
                JOIN episodes e ON e.show_media_id = s.media_id
                WHERE s.tmdb_id = ANY(:tids)
                  AND e.air_date BETWEEN :start AND :end
                """
            ),
            {"tids": sorted(tmdb_ids), "start": window[0], "end": window[1]},
        )
    ).mappings().all()
    found = {
        (int(r["tmdb_id"]), int(r["season_number"]), int(r["episode_number"])): (
            as_date(r["air_date"]),
            r["name"],
        )
        for r in rows
    }

    if tmdb_client is not None:
        limit = asyncio.Semaphore(TMDB_CONCURRENCY)

        async def _fetch(tmdb_id: int) -> None:
            async with limit:
                try:
                    episodes = await fetch_tmdb_episode_dates(
                        tmdb_client, tmdb_id, from_date=window[0]
                    )
                except Exception as exc:  # one failing show must not break the calendar
                    logger.warning("Calendar TMDB fetch failed for %s: %s", tmdb_id, exc)
                    return
            for (season, episode), (air_date, name) in episodes.items():
                found[(tmdb_id, season, episode)] = (as_date(air_date), name)

        # Also shows without an episode in the window: there is nothing to ask TMDB for
        stored = (
            await session.execute(
                text(
                    """
                    SELECT s.tmdb_id FROM shows s
                    WHERE s.tmdb_id = ANY(:tids) AND EXISTS (
                        SELECT 1 FROM episodes e
                        WHERE e.show_media_id = s.media_id AND e.air_date IS NOT NULL
                    )
                    """
                ),
                {"tids": sorted(tmdb_ids)},
            )
        ).mappings().all()
        missing = sorted(set(tmdb_ids) - {int(row["tmdb_id"]) for row in stored})
        try:
            async with asyncio.timeout(TMDB_DEADLINE_SECONDS):
                await asyncio.gather(*(_fetch(tid) for tid in missing))
        except TimeoutError:  # answers are cached, so the next visit gets further
            logger.warning("Calendar: TMDB was too slow for some of %d shows", len(missing))

    return {
        key: (air_date, name)
        for key, (air_date, name) in found.items()
        if air_date is not None and window[0] <= air_date <= window[1]
    }


def _tmdb_item(
    anime: Any,
    key: TmdbEpisode,
    episode: int,
    info: tuple[date, str | None],
) -> CalendarReleaseItem:
    tmdb_id, season, _ = key
    air_date, name = info
    media_id = as_uuid(anime["media_id"])
    return CalendarReleaseItem(
        id=f"anime:{media_id}:s{season}e{episode}:{air_date.isoformat()}",
        media_id=media_id,
        kind="anime",
        tmdb_id=tmdb_id,
        anilist_id=anime["anilist_id"],
        title=str(anime["display_title"]),
        poster_path=anime["cover_image"],
        release_date=air_date,
        season_number=season,
        episode_number=episode,
        episode_title=name or f"Episode {episode}",
        library_status=anime["library_status"],
    )


def _next_airing_item(anime: Any, air_date: date) -> CalendarReleaseItem:
    media_id = as_uuid(anime["media_id"])
    episode = anime["next_airing_episode"]
    return CalendarReleaseItem(
        id=f"anime:{media_id}:airing:{air_date.isoformat()}",
        media_id=media_id,
        kind="anime",
        anilist_id=anime["anilist_id"],
        title=str(anime["display_title"]),
        poster_path=anime["cover_image"],
        release_date=air_date,
        episode_number=episode,
        episode_title=f"Episode {episode}" if episode else "Next Episode",
        library_status=anime["library_status"],
    )


def _local_date(value: datetime | None, user_tz: ZoneInfo) -> date | None:
    if value is None:
        return None
    aware = value if value.tzinfo else value.replace(tzinfo=UTC)
    return aware.astimezone(user_tz).date()
