"""Calendar service computing movie, TV, anime and video game schedules (M7, PRD §8)."""

from __future__ import annotations

import calendar
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.calendar.anime import Window, as_date, as_uuid, get_anime_releases
from app.calendar.schemas import (
    CalendarDayBucket,
    CalendarReleaseItem,
    CalendarResponse,
    CalendarViewLiteral,
)
from app.core.datetime_utils import DEFAULT_TIMEZONE, resolve_user_tz
from app.games.service import cover_url

MAX_WINDOW_DAYS = 93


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
        (as_uuid(r["media_id"]), r["season_number"], r["episode_number"]) for r in rows
    }
    for it in items:
        if it.kind != "movie" and it.episode_number is None:
            it.can_mark_watched = False
        # Anime watches never carry a season number (DATA_MODEL §6)
        season = it.season_number if it.kind == "tv" else None
        it.is_watched = it.can_mark_watched and (
            (it.media_id, season, it.episode_number) in watched
        )


async def _movie_releases(
    session: AsyncSession,
    user_id: uuid.UUID,
    window: Window,
) -> list[CalendarReleaseItem]:
    """Return followed movies released in the window (PRD C-1, C-2)."""
    items: list[CalendarReleaseItem] = []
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
            {"uid": user_id, "win_start": window[0], "win_end": window[1]},
        )
    ).mappings().all()

    for r in movie_rows:
        mid = as_uuid(r["media_id"])
        rel_date = as_date(r["release_date"])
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
                library_status=r["library_status"],
            )
        )
    return items


async def _game_releases(
    session: AsyncSession,
    user_id: uuid.UUID,
    window: Window,
) -> list[CalendarReleaseItem]:
    """Return followed video games released in the window (S-13)."""
    rows = (
        await session.execute(
            text(
                """
                SELECT g.media_id, g.igdb_id, g.title, g.cover_image_id, g.first_release_date,
                       le.status AS library_status
                FROM library_entries le
                JOIN games g ON g.media_id = le.media_id
                WHERE le.user_id = :uid
                  AND le.is_followed = true
                  AND g.first_release_date BETWEEN :win_start AND :win_end
                """
            ),
            {"uid": user_id, "win_start": window[0], "win_end": window[1]},
        )
    ).mappings().all()
    return [
        CalendarReleaseItem(
            id=f"game:{r['media_id']}:{r['first_release_date'].isoformat()}",
            media_id=r["media_id"],
            kind="game",
            external_id=str(r["igdb_id"]),
            title=r["title"],
            poster_path=cover_url(r["cover_image_id"]),
            release_date=r["first_release_date"],
            library_status=r["library_status"],
            can_mark_watched=False,
        )
        for r in rows
    ]


async def _tv_releases(
    session: AsyncSession,
    user_id: uuid.UUID,
    window: Window,
) -> list[CalendarReleaseItem]:
    """Return episodes of followed shows airing in the window (PRD C-1, C-2)."""
    items: list[CalendarReleaseItem] = []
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
            {"uid": user_id, "win_start": window[0], "win_end": window[1]},
        )
    ).mappings().all()

    seen_show_dates: set[tuple[uuid.UUID, date]] = set()
    for r in tv_ep_rows:
        mid = as_uuid(r["media_id"])
        air_dt = as_date(r["air_date"])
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
            {"uid": user_id, "win_start": window[0], "win_end": window[1]},
        )
    ).mappings().all()

    for r in tv_next_rows:
        mid = as_uuid(r["media_id"])
        next_dt = as_date(r["next_episode_air_date"])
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
                library_status=r["library_status"],
            )
        )
    return items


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
    """Return upcoming movie, TV, anime and video game releases for followed titles."""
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
        user_timezone = tz_row[0] if tz_row and tz_row[0] else DEFAULT_TIMEZONE

    user_tz, canonical_tz = resolve_user_tz(user_timezone)
    today_local = current_utc.astimezone(user_tz).date()
    ref_date = reference_date or today_local
    win_start, win_end = compute_calendar_bounds(
        view,
        ref_date,
        start_date=start_date,
        end_date=end_date,
    )

    window = (win_start, win_end)
    items = [
        *await _movie_releases(session, user_id, window),
        *await _game_releases(session, user_id, window),
        *await _tv_releases(session, user_id, window),
        *await get_anime_releases(session, user_id, window, user_tz, tmdb_client=tmdb_client),
    ]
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
