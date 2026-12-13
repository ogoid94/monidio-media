"""In-memory accumulators and formatters for personal statistics calculations."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from app.stats.schemas import (
    BreakdownItem,
    PersonStatItem,
    ScreenTimeDayBucket,
    ScreenTimeHourBucket,
    ScreenTimePeriodStats,
    TimePeriodBucket,
)


def round_hours(minutes: int) -> float:
    """Convert minutes to hours rounded to 1 decimal place."""
    return round(minutes / 60.0, 1)


def format_decade(year: int | None) -> str | None:
    """Format an integer year into a decade label (e.g. 1994 -> '1990s')."""
    if year is None or year < 1880 or year > 2100:
        return None
    decade_start = (year // 10) * 10
    return f"{decade_start}s"


def extract_credits_people_with_ids(
    credits: Any,
) -> tuple[
    list[tuple[str, str | None, int | None]],
    list[tuple[str, str | None, int | None]],
]:
    """Extract (actors, directors) as [(name, profile_path, person_id)] from stored credits."""
    if not isinstance(credits, dict):
        return [], []

    actors: list[tuple[str, str | None, int | None]] = []
    seen_actors: set[str] = set()
    raw_cast = credits.get("cast")
    if isinstance(raw_cast, list):
        for member in raw_cast[:25]:
            if not isinstance(member, dict):
                continue
            name = str(member.get("name") or "").strip()
            if not name or name in seen_actors:
                continue
            seen_actors.add(name)
            profile = (
                str(member["profile_path"]).strip()
                if isinstance(member.get("profile_path"), str) and member.get("profile_path")
                else None
            )
            pid = int(member["id"]) if isinstance(member.get("id"), int) else None
            actors.append((name, profile, pid))

    directors: list[tuple[str, str | None, int | None]] = []
    seen_directors: set[str] = set()

    # Check explicit 'directors' list first, then fallback to 'crew' with job=='Director'
    raw_directors = credits.get("directors")
    if isinstance(raw_directors, list):
        for d in raw_directors:
            if isinstance(d, dict):
                name = str(d.get("name") or "").strip()
                profile = (
                    str(d["profile_path"]).strip()
                    if isinstance(d.get("profile_path"), str) and d.get("profile_path")
                    else None
                )
                pid = int(d["id"]) if isinstance(d.get("id"), int) else None
            elif isinstance(d, str):
                name = d.strip()
                profile = None
                pid = None
            else:
                continue
            if name and name not in seen_directors:
                seen_directors.add(name)
                directors.append((name, profile, pid))

    raw_crew = credits.get("crew")
    if isinstance(raw_crew, list):
        for member in raw_crew:
            if not isinstance(member, dict):
                continue
            job = str(member.get("job") or "").strip().lower()
            if job != "director":
                continue
            name = str(member.get("name") or "").strip()
            if not name or name in seen_directors:
                continue
            seen_directors.add(name)
            profile = (
                str(member["profile_path"]).strip()
                if isinstance(member.get("profile_path"), str) and member.get("profile_path")
                else None
            )
            pid = int(member["id"]) if isinstance(member.get("id"), int) else None
            directors.append((name, profile, pid))

    return actors, directors


@dataclass(slots=True)
class BreakdownAccumulator:
    titles: set[str] = field(default_factory=set)
    event_count: int = 0
    minutes: int = 0
    ratings: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class PersonAccumulator:
    titles: set[str] = field(default_factory=set)
    event_count: int = 0
    minutes: int = 0
    profile_path: str | None = None
    person_id: int | None = None


def finalize_breakdowns(
    acc_map: dict[str, BreakdownAccumulator],
    *,
    limit: int = 25,
) -> list[BreakdownItem]:
    items: list[BreakdownItem] = []
    for label, acc in acc_map.items():
        if not label:
            continue
        avg_rating: float | None = None
        if acc.ratings:
            avg_rating = round(sum(acc.ratings.values()) / len(acc.ratings), 2)
        items.append(
            BreakdownItem(
                label=label,
                title_count=len(acc.titles),
                event_count=acc.event_count,
                minutes=acc.minutes,
                hours=round_hours(acc.minutes),
                average_user_rating=avg_rating,
            )
        )
    items.sort(key=lambda x: (-x.minutes, -x.title_count, -x.event_count, x.label.lower()))
    return items[:limit]


def finalize_people(
    acc_map: dict[str, PersonAccumulator],
    *,
    limit: int = 20,
) -> list[PersonStatItem]:
    items = [
        PersonStatItem(
            person_id=acc.person_id,
            name=name,
            title_count=len(acc.titles),
            event_count=acc.event_count,
            minutes=acc.minutes,
            hours=round_hours(acc.minutes),
            profile_path=acc.profile_path,
        )
        for name, acc in acc_map.items()
        if name
    ]
    items.sort(key=lambda x: (-x.minutes, -x.event_count, -x.title_count, x.name.lower()))
    return items[:limit]


def compute_streaks(
    active_dates: set[date],
    today_local: date,
) -> tuple[int, int, date | None, date | None]:
    """Compute (current_streak, longest_streak, longest_start, longest_end)."""
    if not active_dates:
        return 0, 0, None, None

    sorted_dates = sorted(active_dates)
    longest_len = 1
    longest_start = sorted_dates[0]
    longest_end = sorted_dates[0]

    cur_len = 1
    cur_start = sorted_dates[0]

    for prev_d, next_d in itertools.pairwise(sorted_dates):
        if (next_d - prev_d).days == 1:
            cur_len += 1
        else:
            cur_len = 1
            cur_start = next_d

        if cur_len >= longest_len:
            longest_len = cur_len
            longest_start = cur_start
            longest_end = next_d

    # Current streak is active if the user logged a watch today or yesterday
    anchor = (
        today_local
        if today_local in active_dates
        else (today_local - timedelta(days=1))
        if (today_local - timedelta(days=1)) in active_dates
        else None
    )
    current_streak = 0
    if anchor is not None:
        cursor = anchor
        while cursor in active_dates:
            current_streak += 1
            cursor -= timedelta(days=1)

    return current_streak, longest_len, longest_start, longest_end


def build_period_series(
    raw_buckets: dict[str, dict[str, int]],
    *,
    max_items: int,
) -> list[TimePeriodBucket]:
    sorted_keys = sorted(raw_buckets.keys())[-max_items:]
    return [
        TimePeriodBucket(
            period=k,
            movie_minutes=raw_buckets[k]["movie"],
            tv_minutes=raw_buckets[k]["tv"],
            anime_minutes=raw_buckets[k]["anime"],
            total_minutes=(
                raw_buckets[k]["movie"]
                + raw_buckets[k]["tv"]
                + raw_buckets[k]["anime"]
            ),
            event_count=raw_buckets[k]["events"],
        )
        for k in sorted_keys
    ]


def compute_change_pct(current: float, previous: float) -> float | None:
    """Return percentage delta vs previous period, or None when previous is zero."""
    if previous <= 0:
        return None
    return round(((current - previous) / previous) * 100.0, 1)


def compute_screen_time_period(
    daily_activity: dict[date, dict[str, int]],
    dated_events: list[tuple[date, int, int]],
    today_local: date,
    days: int,
) -> ScreenTimePeriodStats:
    """Compute Screen Time metrics and comparisons for a rolling `days` window."""
    start_date = today_local - timedelta(days=days - 1)
    end_date = today_local
    prev_start_date = start_date - timedelta(days=days)

    daily_breakdown: list[ScreenTimeDayBucket] = []
    total_minutes = 0
    for offset in range(days):
        cur_day = start_date + timedelta(days=offset)
        info = daily_activity.get(cur_day)
        day_mins = info["minutes"] if info else 0
        day_events = info["events"] if info else 0
        total_minutes += day_mins
        daily_breakdown.append(
            ScreenTimeDayBucket(
                date=cur_day,
                weekday=cur_day.strftime("%a"),
                minutes=day_mins,
                event_count=day_events,
            )
        )

    previous_total_minutes = 0
    for offset in range(days):
        prev_day = prev_start_date + timedelta(days=offset)
        prev_info = daily_activity.get(prev_day)
        if prev_info:
            previous_total_minutes += prev_info["minutes"]

    hour_minutes = [0] * 24
    hour_events = [0] * 24
    for ev_date, ev_hour, ev_mins in dated_events:
        if start_date <= ev_date <= end_date and 0 <= ev_hour < 24:
            hour_minutes[ev_hour] += ev_mins
            hour_events[ev_hour] += 1

    hourly_breakdown = [
        ScreenTimeHourBucket(hour=h, minutes=hour_minutes[h], event_count=hour_events[h])
        for h in range(24)
    ]

    peak_hour_start: int | None = None
    peak_hour_end: int | None = None
    if sum(hour_events) > 0:
        best_key = (-1, -1, -24)
        best_start = 0
        for h in range(24):
            w_mins = hour_minutes[h] + hour_minutes[(h + 1) % 24] + hour_minutes[(h + 2) % 24]
            w_events = hour_events[h] + hour_events[(h + 1) % 24] + hour_events[(h + 2) % 24]
            cand_key = (w_mins, w_events, -h)
            if cand_key > best_key:
                best_key = cand_key
                best_start = h
        peak_hour_start = best_start
        peak_hour_end = (best_start + 3) % 24

    daily_average_minutes = round(total_minutes / days, 1)
    previous_daily_average_minutes = round(previous_total_minutes / days, 1)

    waking_denom = float(days * 16 * 60)
    waking_hours_pct = round(min(100.0, (total_minutes / waking_denom) * 100.0), 1)
    previous_waking_hours_pct = round(
        min(100.0, (previous_total_minutes / waking_denom) * 100.0), 1
    )
    waking_hours_change_pct = round(waking_hours_pct - previous_waking_hours_pct, 1)

    return ScreenTimePeriodStats(
        days=days,
        start_date=start_date,
        end_date=end_date,
        total_minutes=total_minutes,
        previous_total_minutes=previous_total_minutes,
        total_change_pct=compute_change_pct(float(total_minutes), float(previous_total_minutes)),
        daily_average_minutes=daily_average_minutes,
        previous_daily_average_minutes=previous_daily_average_minutes,
        daily_average_change_pct=compute_change_pct(
            daily_average_minutes, previous_daily_average_minutes
        ),
        waking_hours_pct=waking_hours_pct,
        previous_waking_hours_pct=previous_waking_hours_pct,
        waking_hours_change_pct=waking_hours_change_pct,
        peak_hour_start=peak_hour_start,
        peak_hour_end=peak_hour_end,
        daily_breakdown=daily_breakdown,
        hourly_breakdown=hourly_breakdown,
    )
