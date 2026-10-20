"""Calendar service computing movie, TV, and estimated anime schedules (M7, PRD §8)."""

from __future__ import annotations

import calendar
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

DEFAULT_TIMEZONE = "Europe/Zurich"
UNKNOWN_EPISODES_WEEKS_AHEAD = 12
MAX_WINDOW_DAYS = 93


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
    """Compute inclusive (start_date, end_date) for a week or month calendar view."""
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

    # Month view: full Monday..Sunday grid covering the target month
    first_of_month = reference_date.replace(day=1)
    _, last_day = calendar.monthrange(reference_date.year, reference_date.month)
    last_of_month = reference_date.replace(day=last_day)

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
    """Compute estimated (episode_number, release_date) pairs per INGESTION §3.

    Rules:
    - Anchor = (next_airing_episode, next_airing_at) if not in the past (next_airing_at >= now_utc),
      otherwise (episode 1, start_date).
    - Episode n date = anchor + 7 * (n - anchor_episode) days, up to `episodes`
      (or 12 weeks ahead if unknown).
    """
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

    # Unknown total episodes: project up to 12 weeks ahead of max(today_local, anchor_date)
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
) -> CalendarResponse:
    """Return upcoming movie, TV, and estimated anime releases for followed titles."""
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

    # 3. Followed Anime with status RELEASING or NOT_YET_RELEASED from anime_view (PRD C-3)
    anime_rows = (
        await session.execute(
            text(
                """
                SELECT
                    av.media_id,
                    av.anilist_id,
                    av.display_title,
                    av.cover_image,
                    av.status AS airing_status,
                    av.episodes,
                    av.start_date,
                    av.next_airing_episode,
                    av.next_airing_at,
                    le.status AS library_status
                FROM library_entries le
                JOIN anime_view av ON av.media_id = le.media_id
                WHERE le.user_id = :uid
                  AND le.is_followed = true
                  AND av.status IN ('RELEASING', 'NOT_YET_RELEASED')
                ORDER BY av.display_title ASC
                """
            ),
            {"uid": user_id},
        )
    ).mappings().all()

    for r in anime_rows:
        mid = _as_uuid(r["media_id"])
        aid = int(r["anilist_id"])
        est_pairs = estimate_anime_episode_dates(
            next_airing_episode=r["next_airing_episode"],
            next_airing_at=r["next_airing_at"],
            start_date_str=r["start_date"],
            episodes=r["episodes"],
            user_tz=user_tz,
            now_utc=current_utc,
            window_start=win_start,
            window_end=win_end,
        )
        for ep_num, ep_date in est_pairs:
            items.append(
                CalendarReleaseItem(
                    id=f"anime:{mid}:ep{ep_num}:{ep_date.isoformat()}",
                    media_id=mid,
                    kind="anime",
                    anilist_id=aid,
                    title=str(r["display_title"]),
                    poster_path=r["cover_image"],
                    release_date=ep_date,
                    season_number=None,
                    episode_number=ep_num,
                    episode_title=f"Episode {ep_num}",
                    is_estimated=True,
                    library_status=r["library_status"],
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
        days.append(
            CalendarDayBucket(
                date=cursor_day,
                is_today=(cursor_day == today_local),
                is_current_month=(
                    cursor_day.year == ref_date.year and cursor_day.month == ref_date.month
                ),
                items=by_date.get(cursor_day, []),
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
