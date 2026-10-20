"""Calendar service computing movie, TV, and TMDB-mapped anime schedules (M7, PRD §8)."""

from __future__ import annotations

import calendar
import re
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.calendar.schemas import (
    CalendarDayBucket,
    CalendarReleaseItem,
    CalendarResponse,
    CalendarViewLiteral,
)
from app.screen.service import get_tmdb_show_seasons_for_comparison

DEFAULT_TIMEZONE = "Europe/Zurich"
UNKNOWN_EPISODES_WEEKS_AHEAD = 12
MAX_WINDOW_DAYS = 93
_SEASON_RE = re.compile(r"^s(\d+)$", re.IGNORECASE)


def resolve_user_zoneinfo(tz_name: str | None) -> tuple[ZoneInfo, str]:
    """Return a valid (ZoneInfo, canonical_name), falling back to Europe/Zurich."""
    cleaned = (tz_name or "").strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(cleaned), cleaned
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE), DEFAULT_TIMEZONE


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


def _scope_to_season_number(scope: str | None) -> int | None:
    if not scope:
        return None
    m = _SEASON_RE.match(scope.strip())
    return int(m.group(1)) if m else None


def _expand_target_segments(
    segments: list[dict[str, Any]],
    *,
    max_bound: int | None = None,
    fallback_open_length: int = 24,
) -> list[int]:
    episodes: list[int] = []
    for seg in segments:
        start = int(seg["start"])
        raw_end = seg.get("end")
        if raw_end is None:
            end = (
                max_bound
                if max_bound is not None and max_bound >= start
                else start + fallback_open_length - 1
            )
        else:
            end = int(raw_end)
        if end >= start:
            episodes.extend(range(start, end + 1))
    return episodes


def _translate_edge_pairs(
    *,
    source_start: int,
    source_end: int | None,
    target_segments: list[dict[str, Any]],
    ratio: int | None,
    source_max_ep: int | None = None,
    target_max_ep: int | None = None,
) -> list[tuple[int, int]]:
    """Translate an AniBridge edge into (source_ep, target_ep) pairs."""
    tgt_eps = _expand_target_segments(target_segments, max_bound=target_max_ep)
    if source_end is not None:
        src_eps = list(range(source_start, source_end + 1))
    elif source_max_ep is not None and source_max_ep >= source_start:
        src_eps = list(range(source_start, source_max_ep + 1))
    elif tgt_eps:
        if ratio is not None and ratio > 1:
            inferred_len = len(tgt_eps) * ratio
        elif ratio is not None and ratio < -1:
            inferred_len = max(1, len(tgt_eps) // abs(ratio))
        else:
            inferred_len = len(tgt_eps)
        src_eps = list(range(source_start, source_start + inferred_len))
    else:
        src_eps = [source_start]

    if not src_eps or not tgt_eps:
        return []

    pairs: list[tuple[int, int]] = []
    if ratio is None or ratio in (1, -1):
        for idx, s_ep in enumerate(src_eps):
            if idx < len(tgt_eps):
                pairs.append((s_ep, tgt_eps[idx]))
        return pairs

    if ratio > 1:
        if len(src_eps) >= len(tgt_eps) * ratio:
            for idx, s_ep in enumerate(src_eps):
                t_idx = idx // ratio
                if t_idx < len(tgt_eps):
                    pairs.append((s_ep, tgt_eps[t_idx]))
        else:
            for idx, s_ep in enumerate(src_eps):
                for offset in range(ratio):
                    t_idx = idx * ratio + offset
                    if t_idx < len(tgt_eps):
                        pairs.append((s_ep, tgt_eps[t_idx]))
        return pairs

    step = abs(ratio)
    if len(tgt_eps) >= len(src_eps) * step:
        for idx, s_ep in enumerate(src_eps):
            for offset in range(step):
                t_idx = idx * step + offset
                if t_idx < len(tgt_eps):
                    pairs.append((s_ep, tgt_eps[t_idx]))
    else:
        for idx, s_ep in enumerate(src_eps):
            t_idx = idx // step
            if t_idx < len(tgt_eps):
                pairs.append((s_ep, tgt_eps[t_idx]))
    return pairs


def estimate_anime_episode_dates(
    *,
    next_airing_episode: int | None,
    next_airing_at: datetime | None,
    start_date_str: str | None,
    episodes: int | None,
    user_tz: ZoneInfo,
    now_utc: datetime | None = None,
    window_start: date | None = None,
    window_end: date | None = None,
) -> list[tuple[int, date]]:
    """Legacy helper retained for backwards compatibility."""
    current_utc = now_utc or datetime.now(UTC)
    if current_utc.tzinfo is None:
        current_utc = current_utc.replace(tzinfo=UTC)
    today_local = current_utc.astimezone(user_tz).date()

    anchor_ep: int | None = None
    anchor_date: date | None = None

    if (
        next_airing_episode is not None
        and next_airing_episode >= 1
        and next_airing_at is not None
    ):
        airing_utc = (
            next_airing_at.replace(tzinfo=UTC)
            if next_airing_at.tzinfo is None
            else next_airing_at.astimezone(UTC)
        )
        if airing_utc >= current_utc:
            anchor_ep = int(next_airing_episode)
            anchor_date = airing_utc.astimezone(user_tz).date()

    if anchor_ep is None or anchor_date is None:
        parsed_start = _parse_iso_date(start_date_str)
        if parsed_start is None:
            return []
        anchor_ep = 1
        anchor_date = parsed_start

    results: list[tuple[int, date]] = []
    if episodes is not None and episodes > 0:
        if anchor_ep > episodes:
            return []
        for ep_num in range(anchor_ep, int(episodes) + 1):
            ep_date = anchor_date + timedelta(days=7 * (ep_num - anchor_ep))
            if window_start is not None and ep_date < window_start:
                continue
            if window_end is not None and ep_date > window_end:
                break
            results.append((ep_num, ep_date))
        return results

    horizon_end = max(today_local, anchor_date) + timedelta(weeks=UNKNOWN_EPISODES_WEEKS_AHEAD)
    ep_num = anchor_ep
    while True:
        ep_date = anchor_date + timedelta(days=7 * (ep_num - anchor_ep))
        if ep_date > horizon_end:
            break
        if window_end is not None and ep_date > window_end:
            break
        if window_start is None or ep_date >= window_start:
            results.append((ep_num, ep_date))
        ep_num += 1

    return results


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

    # 2. For any TMDB show not stored in `episodes`, resolve via screen comparison service
    missing_tids = [tid for tid in sorted_ids if tid not in tmdb_ids_with_stored]
    for tid in missing_tids:
        bundle = await get_tmdb_show_seasons_for_comparison(
            session,
            tid,
            tmdb_client=tmdb_client,
        )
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
        items.append(
            CalendarReleaseItem(
                id=f"movie:{mid}:{rel_date.isoformat()}",
                media_id=mid,
                kind="movie",
                tmdb_id=int(r["tmdb_id"]),
                title=str(r["title"]),
                poster_path=r["poster_path"],
                release_date=rel_date,
                is_estimated=False,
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
        items.append(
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
                is_estimated=False,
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
        items.append(
            CalendarReleaseItem(
                id=f"tv:{mid}:next:{next_dt.isoformat()}",
                media_id=mid,
                kind="tv",
                tmdb_id=int(r["tmdb_id"]),
                title=str(r["show_name"]),
                poster_path=r["poster_path"],
                release_date=next_dt,
                is_estimated=False,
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
            int(r["anilist_id"]): dict(r) for r in anime_rows
        }
        followed_aids = sorted(anime_by_aid.keys())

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
                {"aids": followed_aids},
            )
        ).mappings().all()

        # Expand and deduplicate assertions: (anilist_id, al_ep, tmdb_id, season_num, tmdb_ep)
        assertions: set[tuple[int, int, int, int, int]] = set()
        referenced_tmdb_ids: set[int] = set()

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
                pairs = _translate_edge_pairs(
                    source_start=int(edge["source_start"]),
                    source_end=int(edge["source_end"]) if edge["source_end"] is not None else None,
                    target_segments=segments_list,
                    ratio=ratio_val,
                    source_max_ep=int(al_max) if al_max is not None else None,
                )
                for al_ep, tm_ep in pairs:
                    assertions.add((al_id, al_ep, tm_id, target_season, tm_ep))
                    referenced_tmdb_ids.add(tm_id)
            else:
                al_id = int(edge["target_id"])
                if al_id not in anime_by_aid:
                    continue
                tm_id = int(edge["source_id"])
                source_season = _scope_to_season_number(edge["source_scope"])
                if source_season is None or source_season <= 0:
                    continue
                al_max = anime_by_aid[al_id].get("episodes")
                pairs = _translate_edge_pairs(
                    source_start=int(edge["source_start"]),
                    source_end=int(edge["source_end"]) if edge["source_end"] is not None else None,
                    target_segments=segments_list,
                    ratio=ratio_val,
                    target_max_ep=int(al_max) if al_max is not None else None,
                )
                for tm_ep, al_ep in pairs:
                    assertions.add((al_id, al_ep, tm_id, source_season, tm_ep))
                    referenced_tmdb_ids.add(tm_id)

        if assertions and referenced_tmdb_ids:
            ep_lookup = await _load_tmdb_episodes_for_anime(
                session,
                referenced_tmdb_ids,
                tmdb_client=tmdb_client,
            )
            seen_anime_ep_dates: set[tuple[uuid.UUID, int, date]] = set()

            for al_id, al_ep, tm_id, s_num, tm_ep in sorted(assertions):
                ep_info = ep_lookup.get((tm_id, s_num, tm_ep))
                if ep_info is None:
                    continue
                air_dt, ep_name = ep_info
                if air_dt < win_start or air_dt > win_end:
                    continue
                a_row = anime_by_aid[al_id]
                mid = _as_uuid(a_row["media_id"])
                dedupe_key = (mid, al_ep, air_dt)
                if dedupe_key in seen_anime_ep_dates:
                    continue
                seen_anime_ep_dates.add(dedupe_key)

                items.append(
                    CalendarReleaseItem(
                        id=f"anime:{mid}:s{s_num}e{al_ep}:{air_dt.isoformat()}",
                        media_id=mid,
                        kind="anime",
                        tmdb_id=tm_id,
                        anilist_id=al_id,
                        title=str(a_row["display_title"]),
                        poster_path=a_row["cover_image"],
                        release_date=air_dt,
                        season_number=s_num,
                        episode_number=al_ep,
                        episode_title=ep_name or f"Episode {al_ep}",
                        is_estimated=False,
                        library_status=a_row["library_status"],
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
