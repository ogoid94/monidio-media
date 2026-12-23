"""Calendar service computing movie, TV, and TMDB-mapped anime schedules (M7, PRD §8)."""

from __future__ import annotations

import asyncio
import calendar
import logging
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.calendar.schemas import (
    CalendarDayBucket,
    CalendarReleaseItem,
    CalendarResponse,
    CalendarViewLiteral,
)
from app.catalog.anibridge import map_episode_across_ranges, parse_scope
from app.core.datetime_utils import DEFAULT_TIMEZONE, resolve_user_tz
from app.screen.service import get_tmdb_show_seasons_for_comparison

logger = logging.getLogger(__name__)

MAX_WINDOW_DAYS = 93
resolve_user_zoneinfo = resolve_user_tz
_scope_to_season_number = parse_scope


def compute_calendar_bounds(
    view: CalendarViewLiteral,
    reference_date: date,
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[date, date]:
    """Compute inclusive (start_date, end_date) for a week, month, or list calendar view."""
    if start_date is not None and end_date is not None:
        if end_date < start_date:
            raise ValueError("end_date must be greater than or equal to start_date.")
        if (end_date - start_date).days > MAX_WINDOW_DAYS:
            raise ValueError(f"Calendar window cannot exceed {MAX_WINDOW_DAYS} days.")
        return start_date, end_date

    if view == "week":
        monday = reference_date - timedelta(days=reference_date.weekday())
        sunday = monday + timedelta(days=6)
        return monday, sunday

    first_of_month = reference_date.replace(day=1)
    _, last_day = calendar.monthrange(reference_date.year, reference_date.month)
    last_of_month = reference_date.replace(day=last_day)

    if view == "list":
        return first_of_month, last_of_month

    # Month view: full Monday..Sunday grid covering the target month
    grid_start = first_of_month - timedelta(days=first_of_month.weekday())
    grid_end = last_of_month + timedelta(days=(6 - last_of_month.weekday()))
    return grid_start, grid_end


def _parse_iso_date(raw: str | None) -> date | None:
    """Parse a strict YYYY-MM-DD string into a date, returning None if partial/invalid."""
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if len(cleaned) < 10:
        return None
    try:
        return date.fromisoformat(cleaned[:10])
    except ValueError:
        return None


def _as_date(val: Any) -> date | None:
    """Coerce a value to a date object if possible."""
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        return _parse_iso_date(val)
    return None


def _as_uuid(val: Any) -> uuid.UUID:
    """Coerce a value to a UUID object."""
    return val if isinstance(val, uuid.UUID) else uuid.UUID(str(val))


def _translate_edge_pairs(
    *,
    source_start: int,
    source_end: int | None,
    target_segments: list[dict[str, Any]],
    ratio: int | None,
    source_max_ep: int | None = None,
    target_max_ep: int | None = None,
) -> list[tuple[int, int]]:
    """Translate an AniBridge edge into (source_ep, target_ep) pairs via shared catalog math."""
    pairs, _ = map_episode_across_ranges(
        source_start=source_start,
        source_end=source_end,
        target_segments=target_segments,
        ratio=ratio,
        source_max_ep=source_max_ep,
        target_max_ep=target_max_ep,
        fallback_open_length=24,
    )
    return pairs


async def _load_tmdb_episodes_for_anime(
    session: AsyncSession,
    tmdb_ids: set[int],
    *,
    tmdb_client: Any = None,
) -> dict[tuple[int, int, int], tuple[date, str | None]]:
    """Return {(tmdb_id, season_number, episode_number): (air_date, episode_name)}."""
    if not tmdb_ids:
        return {}

    ep_lookup: dict[tuple[int, int, int], tuple[date, str | None]] = {}
    sorted_ids = sorted(tmdb_ids)

    # 1. Check stored `shows` + `episodes` in Postgres first
    stored_rows = (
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
                  AND e.air_date IS NOT NULL
                """
            ),
            {"tids": sorted_ids},
        )
    ).mappings().all()

    tmdb_ids_with_stored: set[int] = set()
    for row in stored_rows:
        air_dt = _as_date(row["air_date"])
        if air_dt is None:
            continue
        tid = int(row["tmdb_id"])
        s_num = int(row["season_number"])
        e_num = int(row["episode_number"])
        tmdb_ids_with_stored.add(tid)
        ep_lookup[(tid, s_num, e_num)] = (air_dt, row["name"])

    # 2. Only if tmdb_client is explicitly provided, resolve missing via comparison service
    if tmdb_client is not None:
        missing_tids = [tid for tid in sorted_ids if tid not in tmdb_ids_with_stored]
        if missing_tids:
            sem = asyncio.Semaphore(5)

            async def _fetch_bundle(tid: int) -> tuple[int, dict[str, Any] | None]:
                async with sem:
                    try:
                        b = await get_tmdb_show_seasons_for_comparison(
                            session,
                            tid,
                            tmdb_client=tmdb_client,
                        )
                    except Exception as exc:  # one failing show must not break the calendar
                        logger.warning("Calendar TMDB fetch failed for %s: %s", tid, exc)
                        return tid, None
                    return tid, b

            results = await asyncio.gather(*(_fetch_bundle(tid) for tid in missing_tids))
            for tid, bundle in results:
                if not bundle:
                    continue
                for s_data in bundle.get("seasons", []):
                    s_num = int(s_data["season_number"])
                    for ep_data in s_data.get("episodes", []):
                        air_dt = _as_date(ep_data.get("air_date"))
                        if air_dt is None:
                            continue
                        e_num = int(ep_data["episode_number"])
                        ep_lookup[(tid, s_num, e_num)] = (air_dt, ep_data.get("name"))

    return ep_lookup


async def _set_watched_flags(
    session: AsyncSession,
    user_id: uuid.UUID,
    items: list[CalendarReleaseItem],
) -> None:
    """Flag releases the user already watched and those that can't be logged."""
    if not items:
        return
    rows = (
        await session.execute(
            text(
                """
                SELECT media_id, season_number, episode_number
                FROM watch_events
                WHERE user_id = :uid AND media_id = ANY(:mids)
                """
            ),
            {"uid": user_id, "mids": list({it.media_id for it in items})},
        )
    ).mappings().all()
    watched = {
        (_as_uuid(r["media_id"]), r["season_number"], r["episode_number"]) for r in rows
    }
    for it in items:
        if it.kind != "movie" and it.episode_number is None:
            it.can_mark_watched = False
        # Anime watches never carry a season number (DATA_MODEL §6)
        season = it.season_number if it.kind == "tv" else None
        it.is_watched = it.can_mark_watched and (
            (it.media_id, season, it.episode_number) in watched
        )


async def get_user_calendar(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    view: CalendarViewLiteral = "month",
    reference_date: date | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    user_timezone: str | None = None,
    now_utc: datetime | None = None,
    tmdb_client: Any = None,
) -> CalendarResponse:
    """Return upcoming movie, TV, and TMDB-mapped anime releases for followed titles."""
    current_utc = now_utc or datetime.now(UTC)
    if current_utc.tzinfo is None:
        current_utc = current_utc.replace(tzinfo=UTC)

    if user_timezone is None:
        tz_row = (
            await session.execute(
                text("SELECT timezone FROM user_settings WHERE user_id = :uid"),
                {"uid": user_id},
            )
        ).first()
        if tz_row is not None:
            try:
                user_timezone = str(tz_row[0]) if tz_row[0] else DEFAULT_TIMEZONE
            except (KeyError, IndexError, TypeError):
                user_timezone = (
                    str(tz_row.get("timezone") or DEFAULT_TIMEZONE)
                    if hasattr(tz_row, "get")
                    else getattr(tz_row, "timezone", DEFAULT_TIMEZONE)
                )
        else:
            user_timezone = DEFAULT_TIMEZONE

    user_tz, canonical_tz = resolve_user_zoneinfo(user_timezone)
    today_local = current_utc.astimezone(user_tz).date()
    ref_date = reference_date or today_local
    win_start, win_end = compute_calendar_bounds(
        view,
        ref_date,
        start_date=start_date,
        end_date=end_date,
    )

    items: list[CalendarReleaseItem] = []
    seen_item_ids: set[str] = set()

    def _add_item(it: CalendarReleaseItem) -> None:
        if it.id not in seen_item_ids:
            seen_item_ids.add(it.id)
            items.append(it)

    # 1. Followed Movies with release_date in [win_start, win_end] (PRD C-1, C-2)
    movie_rows = (
        await session.execute(
            text(
                """
                SELECT
                    m.media_id,
                    m.tmdb_id,
                    m.title,
                    m.poster_path,
                    m.release_date,
                    le.status AS library_status
                FROM library_entries le
                JOIN movies m ON m.media_id = le.media_id
                WHERE le.user_id = :uid
                  AND le.is_followed = true
                  AND m.release_date IS NOT NULL
                  AND m.release_date >= :win_start
                  AND m.release_date <= :win_end
                ORDER BY m.release_date ASC, m.title ASC
                """
            ),
            {"uid": user_id, "win_start": win_start, "win_end": win_end},
        )
    ).mappings().all()

    for r in movie_rows:
        mid = _as_uuid(r["media_id"])
        rel_date = _as_date(r["release_date"])
        if rel_date is None:
            continue
        _add_item(
            CalendarReleaseItem(
                id=f"movie:{mid}:{rel_date.isoformat()}",
                media_id=mid,
                kind="movie",
                tmdb_id=int(r["tmdb_id"]),
                title=str(r["title"]),
                poster_path=r["poster_path"],
                release_date=rel_date,
                library_status=r["library_status"],
            )
        )

    # 2. Followed TV Shows: episodes in [win_start, win_end] (season_number > 0) (PRD C-1, C-2)
    tv_ep_rows = (
        await session.execute(
            text(
                """
                SELECT
                    s.media_id,
                    s.tmdb_id,
                    s.name AS show_name,
                    s.poster_path,
                    e.season_number,
                    e.episode_number,
                    e.name AS episode_name,
                    e.air_date,
                    le.status AS library_status
                FROM library_entries le
                JOIN shows s ON s.media_id = le.media_id
                JOIN episodes e ON e.show_media_id = s.media_id
                WHERE le.user_id = :uid
                  AND le.is_followed = true
                  AND e.season_number > 0
                  AND e.air_date IS NOT NULL
                  AND e.air_date >= :win_start
                  AND e.air_date <= :win_end
                ORDER BY e.air_date ASC, s.name ASC, e.season_number ASC, e.episode_number ASC
                """
            ),
            {"uid": user_id, "win_start": win_start, "win_end": win_end},
        )
    ).mappings().all()

    seen_show_dates: set[tuple[uuid.UUID, date]] = set()
    for r in tv_ep_rows:
        mid = _as_uuid(r["media_id"])
        air_dt = _as_date(r["air_date"])
        if air_dt is None:
            continue
        s_num = int(r["season_number"])
        e_num = int(r["episode_number"])
        seen_show_dates.add((mid, air_dt))
        _add_item(
            CalendarReleaseItem(
                id=f"tv:{mid}:s{s_num}e{e_num}:{air_dt.isoformat()}",
                media_id=mid,
                kind="tv",
                tmdb_id=int(r["tmdb_id"]),
                title=str(r["show_name"]),
                poster_path=r["poster_path"],
                release_date=air_dt,
                season_number=s_num,
                episode_number=e_num,
                episode_title=r["episode_name"],
                library_status=r["library_status"],
            )
        )

    # Fallback for followed TV shows with next_episode_air_date not yet in `episodes`
    tv_next_rows = (
        await session.execute(
            text(
                """
                SELECT
                    s.media_id,
                    s.tmdb_id,
                    s.name AS show_name,
                    s.poster_path,
                    s.next_episode_air_date,
                    le.status AS library_status
                FROM library_entries le
                JOIN shows s ON s.media_id = le.media_id
                WHERE le.user_id = :uid
                  AND le.is_followed = true
                  AND s.next_episode_air_date IS NOT NULL
                  AND s.next_episode_air_date >= :win_start
                  AND s.next_episode_air_date <= :win_end
                """
            ),
            {"uid": user_id, "win_start": win_start, "win_end": win_end},
        )
    ).mappings().all()

    for r in tv_next_rows:
        mid = _as_uuid(r["media_id"])
        next_dt = _as_date(r["next_episode_air_date"])
        if next_dt is None or (mid, next_dt) in seen_show_dates:
            continue
        _add_item(
            CalendarReleaseItem(
                id=f"tv:{mid}:next:{next_dt.isoformat()}",
                media_id=mid,
                kind="tv",
                tmdb_id=int(r["tmdb_id"]),
                title=str(r["show_name"]),
                poster_path=r["poster_path"],
                release_date=next_dt,
                library_status=r["library_status"],
            )
        )

    # 3. Followed Anime: episode air dates from TMDB via anibridge_mappings (PRD C-3, R62)
    anime_rows = (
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

    if anime_rows:
        anime_by_aid: dict[int, dict[str, Any]] = {
            int(r["anilist_id"]): dict(r) for r in anime_rows if r["anilist_id"] is not None
        }
        followed_aids = sorted(anime_by_aid.keys())

        # 1. Gather direct and franchise AniList IDs to query AniBridge mappings
        franchise_aids_by_followed: dict[int, set[int]] = {aid: {aid} for aid in followed_aids}
        all_lookup_aids: set[int] = set(followed_aids)

        try:
            rel_types = (
                "PREQUEL",
                "SEQUEL",
                "PARENT",
                "SIDE_STORY",
                "SPIN_OFF",
                "SUMMARY",
                "ALTERNATIVE",
            )
            rel_rows = (
                await session.execute(
                    text(
                        """
                        SELECT anilist_id, related_anilist_id, relation_type
                        FROM anime_relations
                        WHERE anilist_id = ANY(:aids)
                          AND relation_type = ANY(:rtypes)
                        """
                    ),
                    {"aids": followed_aids, "rtypes": list(rel_types)},
                )
            ).all()

            spine_frontier: set[int] = set()
            aid_to_orig: dict[int, set[int]] = {aid: {aid} for aid in followed_aids}
            for src_id, rel_id, rel_type in rel_rows:
                s_id = int(src_id)
                r_id = int(rel_id)
                for orig in aid_to_orig.get(s_id, {s_id}):
                    franchise_aids_by_followed[orig].add(r_id)
                all_lookup_aids.add(r_id)
                aid_to_orig.setdefault(r_id, set()).update(aid_to_orig.get(s_id, {s_id}))
                if str(rel_type) in ("PREQUEL", "SEQUEL", "PARENT"):
                    spine_frontier.add(r_id)

            if spine_frontier:
                rel_rows_hop2 = (
                    await session.execute(
                        text(
                            """
                            SELECT anilist_id, related_anilist_id, relation_type
                            FROM anime_relations
                            WHERE anilist_id = ANY(:aids)
                              AND relation_type = ANY(:rtypes)
                            """
                        ),
                        {"aids": sorted(spine_frontier), "rtypes": list(rel_types)},
                    )
                ).all()
                for src_id, rel_id, _ in rel_rows_hop2:
                    s_id = int(src_id)
                    r_id = int(rel_id)
                    for orig in aid_to_orig.get(s_id, set()):
                        franchise_aids_by_followed[orig].add(r_id)
                    all_lookup_aids.add(r_id)
        except Exception as exc:
            logger.warning("Calendar franchise relation lookup fallback: %s", exc)

        edge_rows = (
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
                    WHERE (source_provider = 'anilist' AND source_id = ANY(:aids))
                       OR (target_provider = 'anilist' AND target_id = ANY(:aids))
                    """
                ),
                {"aids": sorted(all_lookup_aids)},
            )
        ).mappings().all()

        tmdb_ids_by_aid: dict[int, set[int]] = defaultdict(set)
        direct_seasons_by_aid: dict[int, set[tuple[int, int]]] = defaultdict(set)
        all_tmdb_ids: set[int] = set()

        for edge in edge_rows:
            if edge["source_provider"] == "anilist":
                aid = int(edge["source_id"])
                tid = int(edge["target_id"])
                parsed_s_num = _scope_to_season_number(edge["target_scope"])
            else:
                aid = int(edge["target_id"])
                tid = int(edge["source_id"])
                parsed_s_num = _scope_to_season_number(edge["source_scope"])

            if parsed_s_num is None or parsed_s_num <= 0:
                continue
            tmdb_ids_by_aid[aid].add(tid)
            direct_seasons_by_aid[aid].add((tid, parsed_s_num))
            all_tmdb_ids.add(tid)

        # 2. Load episode lookup from TMDB/stored episodes
        anime_mids_with_items: set[uuid.UUID] = set()
        seen_tmdb_episodes: set[tuple[int, int, int]] = set()

        if all_tmdb_ids:
            ep_lookup = await _load_tmdb_episodes_for_anime(
                session,
                all_tmdb_ids,
                tmdb_client=tmdb_client,
            )

            # Method A: Direct AniBridge range-based assertions for followed anilist_ids
            for edge in edge_rows:
                raw_segments = edge["target_segments"] or []
                segments_list = list(raw_segments) if isinstance(raw_segments, list) else []
                ratio_val = int(edge["ratio"]) if edge["ratio"] is not None else None

                if edge["source_provider"] == "anilist":
                    al_id = int(edge["source_id"])
                    if al_id not in anime_by_aid:
                        continue
                    tm_id = int(edge["target_id"])
                    target_season = _scope_to_season_number(edge["target_scope"])
                    if target_season is None or target_season <= 0:
                        continue
                    al_max = anime_by_aid[al_id].get("episodes")
                    s_end = (
                        int(edge["source_end"]) if edge["source_end"] is not None else None
                    )
                    pairs = _translate_edge_pairs(
                        source_start=int(edge["source_start"]),
                        source_end=s_end,
                        target_segments=segments_list,
                        ratio=ratio_val,
                        source_max_ep=int(al_max) if al_max is not None else None,
                    )
                    for al_ep, tm_ep in pairs:
                        ep_info = ep_lookup.get((tm_id, target_season, tm_ep))
                        if ep_info is None:
                            continue
                        air_dt, ep_name = ep_info
                        if air_dt < win_start or air_dt > win_end:
                            continue
                        seen_tmdb_episodes.add((tm_id, target_season, tm_ep))
                        a_row = anime_by_aid[al_id]
                        mid = _as_uuid(a_row["media_id"])
                        anime_mids_with_items.add(mid)
                        _add_item(
                            CalendarReleaseItem(
                                id=f"anime:{mid}:s{target_season}e{al_ep}:{air_dt.isoformat()}",
                                media_id=mid,
                                kind="anime",
                                tmdb_id=tm_id,
                                anilist_id=al_id,
                                title=str(a_row["display_title"]),
                                poster_path=a_row["cover_image"],
                                release_date=air_dt,
                                season_number=target_season,
                                episode_number=al_ep,
                                episode_title=ep_name or f"Episode {al_ep}",
                                library_status=a_row["library_status"],
                            )
                        )
                else:
                    al_id = int(edge["target_id"])
                    if al_id not in anime_by_aid:
                        continue
                    tm_id = int(edge["source_id"])
                    source_season = _scope_to_season_number(edge["source_scope"])
                    if source_season is None or source_season <= 0:
                        continue
                    al_max = anime_by_aid[al_id].get("episodes")
                    s_end = (
                        int(edge["source_end"]) if edge["source_end"] is not None else None
                    )
                    pairs = _translate_edge_pairs(
                        source_start=int(edge["source_start"]),
                        source_end=s_end,
                        target_segments=segments_list,
                        ratio=ratio_val,
                        target_max_ep=int(al_max) if al_max is not None else None,
                    )
                    for tm_ep, al_ep in pairs:
                        ep_info = ep_lookup.get((tm_id, source_season, tm_ep))
                        if ep_info is None:
                            continue
                        air_dt, ep_name = ep_info
                        if air_dt < win_start or air_dt > win_end:
                            continue
                        seen_tmdb_episodes.add((tm_id, source_season, tm_ep))
                        a_row = anime_by_aid[al_id]
                        mid = _as_uuid(a_row["media_id"])
                        anime_mids_with_items.add(mid)
                        _add_item(
                            CalendarReleaseItem(
                                id=f"anime:{mid}:s{source_season}e{al_ep}:{air_dt.isoformat()}",
                                media_id=mid,
                                kind="anime",
                                tmdb_id=tm_id,
                                anilist_id=al_id,
                                title=str(a_row["display_title"]),
                                poster_path=a_row["cover_image"],
                                release_date=air_dt,
                                season_number=source_season,
                                episode_number=al_ep,
                                episode_title=ep_name or f"Episode {al_ep}",
                                library_status=a_row["library_status"],
                            )
                        )

            # Method B: Route unclaimed TMDB episodes (e.g. Season 2) to followed anime
            fallback_aid_by_tmdb: dict[int, int] = {}
            for aid in followed_aids:
                direct_tids = tmdb_ids_by_aid.get(aid, set())
                for tid in direct_tids:
                    fallback_aid_by_tmdb.setdefault(tid, aid)
                if not direct_tids:
                    for rel_aid in franchise_aids_by_followed.get(aid, set()):
                        for tid in tmdb_ids_by_aid.get(rel_aid, set()):
                            fallback_aid_by_tmdb.setdefault(tid, aid)

            for (tid, s_num, tm_ep), (air_dt, ep_name) in ep_lookup.items():
                if (tid, s_num, tm_ep) in seen_tmdb_episodes:
                    continue
                if air_dt < win_start or air_dt > win_end:
                    continue
                target_aid = fallback_aid_by_tmdb.get(tid)
                if target_aid is None or target_aid not in anime_by_aid:
                    continue
                seen_tmdb_episodes.add((tid, s_num, tm_ep))
                a_row = anime_by_aid[target_aid]
                mid = _as_uuid(a_row["media_id"])
                anime_mids_with_items.add(mid)
                _add_item(
                    CalendarReleaseItem(
                        id=f"anime:{mid}:s{s_num}e{tm_ep}:{air_dt.isoformat()}",
                        media_id=mid,
                        kind="anime",
                        tmdb_id=tid,
                        anilist_id=target_aid,
                        title=str(a_row["display_title"]),
                        poster_path=a_row["cover_image"],
                        release_date=air_dt,
                        season_number=s_num,
                        episode_number=tm_ep,
                        episode_title=ep_name or f"Episode {tm_ep}",
                        library_status=a_row["library_status"],
                        # TMDB numbering, which may not match the AniList entry
                        can_mark_watched=False,
                    )
                )

        # Method C: Fallback to next_airing_at for anime with no dated TMDB rows
        for anime_r in anime_rows:
            mid = _as_uuid(anime_r["media_id"])
            if mid in anime_mids_with_items:
                continue
            next_at = anime_r.get("next_airing_at")
            if next_at is not None:
                if isinstance(next_at, str):
                    try:
                        next_at = datetime.fromisoformat(next_at)
                    except ValueError:
                        continue
                if isinstance(next_at, datetime):
                    next_at_utc = (
                        next_at.astimezone(UTC)
                        if next_at.tzinfo
                        else next_at.replace(tzinfo=UTC)
                    )
                    air_dt = next_at_utc.astimezone(user_tz).date()
                elif isinstance(next_at, date):
                    air_dt = next_at
                else:
                    continue

                if win_start <= air_dt <= win_end:
                    al_id = int(anime_r["anilist_id"])
                    next_ep = anime_r.get("next_airing_episode")
                    ep_label = f"Episode {next_ep}" if next_ep else "Next Episode"
                    _add_item(
                        CalendarReleaseItem(
                            id=f"anime:{mid}:airing:{air_dt.isoformat()}",
                            media_id=mid,
                            kind="anime",
                            tmdb_id=None,
                            anilist_id=al_id,
                            title=str(anime_r["display_title"]),
                            poster_path=anime_r["cover_image"],
                            release_date=air_dt,
                            season_number=None,
                            episode_number=int(next_ep) if next_ep is not None else None,
                            episode_title=ep_label,
                            library_status=anime_r["library_status"],
                        )
                    )

    items.sort(
        key=lambda it: (
            it.release_date,
            it.kind,
            it.title.lower(),
            it.season_number or 0,
            it.episode_number or 0,
        )
    )

    await _set_watched_flags(session, user_id, items)

    by_date: dict[date, list[CalendarReleaseItem]] = defaultdict(list)
    for item in items:
        by_date[item.release_date].append(item)

    days: list[CalendarDayBucket] = []
    cursor_day = win_start
    while cursor_day <= win_end:
        day_items = by_date.get(cursor_day, [])
        if view != "list" or day_items:
            days.append(
                CalendarDayBucket(
                    date=cursor_day,
                    is_today=(cursor_day == today_local),
                    is_current_month=(
                        cursor_day.year == ref_date.year and cursor_day.month == ref_date.month
                    ),
                    items=day_items,
                )
            )
        cursor_day += timedelta(days=1)

    return CalendarResponse(
        view=view,
        timezone=canonical_tz,
        reference_date=ref_date,
        today=today_local,
        start_date=win_start,
        end_date=win_end,
        items=items,
        days=days,
    )
