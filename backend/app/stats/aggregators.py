"""In-memory accumulators and formatters for personal statistics calculations."""

from __future__ import annotations

import heapq
import itertools
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy.engine import RowMapping

from app.stats.schemas import (
    BreakdownItem,
    PersonStatItem,
    ScreenTimeDayBucket,
    ScreenTimeHourBucket,
    ScreenTimePeriodStats,
    SectionWatchTime,
    StatsSectionLiteral,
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
    titles: set[uuid.UUID] = field(default_factory=set)
    event_count: int = 0
    minutes: int = 0
    ratings: dict[uuid.UUID, int] = field(default_factory=dict)


@dataclass(slots=True)
class PersonAccumulator:
    titles: set[uuid.UUID] = field(default_factory=set)
    event_count: int = 0
    minutes: int = 0
    profile_path: str | None = None
    person_id: int | None = None


SECTIONS: tuple[StatsSectionLiteral, ...] = ("movie", "tv", "anime")

type People = tuple[
    list[tuple[str, str | None, int | None]],
    list[tuple[str, str | None, int | None]],
]


def _breakdown_map() -> defaultdict[str, BreakdownAccumulator]:
    return defaultdict(BreakdownAccumulator)


def _person_map() -> defaultdict[str, PersonAccumulator]:
    return defaultdict(PersonAccumulator)


@dataclass(slots=True)
class TitleWatch:
    """All plays of one title: its metadata row, play count and minutes watched."""

    row: RowMapping
    events: int = 0
    minutes: int = 0


type TitleWatches = dict[uuid.UUID, TitleWatch]


def group_by_title(rows: Iterable[RowMapping]) -> TitleWatches:
    """Sum plays per title, so everything that depends only on the title is counted once."""
    titles: TitleWatches = {}
    for row in rows:
        media_id = row["media_id"]
        title = titles.get(media_id)
        if title is None:
            title = titles[media_id] = TitleWatch(row)
        title.events += 1
        title.minutes += row["duration_min"]
    return titles


def section_watch_times(titles: TitleWatches) -> list[SectionWatchTime]:
    """Return minutes, plays and distinct titles per section."""
    result = []
    for section in SECTIONS:
        watched = [t for t in titles.values() if t.row["kind"] == section]
        minutes = sum(t.minutes for t in watched)
        result.append(
            SectionWatchTime(
                section=section,
                minutes=minutes,
                hours=round_hours(minutes),
                event_count=sum(t.events for t in watched),
                distinct_titles=len(watched),
            )
        )
    return result


def empty_bucket() -> dict[str, int]:
    return {"movie": 0, "tv": 0, "anime": 0, "events": 0}


def bucket_minutes(bucket: Mapping[str, int]) -> int:
    return sum(bucket[section] for section in SECTIONS)


def group_days(
    days: Mapping[date, Mapping[str, int]],
    period: Callable[[date], str],
    until: date | None = None,
) -> dict[str, dict[str, int]]:
    """Sum daily buckets into weeks, months or years.

    With `until`, periods without watches are kept as zeros up to that day.
    """
    buckets: dict[str, dict[str, int]] = defaultdict(empty_bucket)
    if days and until:
        # Imports can hold impossible dates; before 1900 only periods with watches are kept
        first = max(min(days), date(1900, 1, 1))
        for offset in range((until - first).days + 1):
            _ = buckets[period(first + timedelta(days=offset))]
    for day, values in days.items():
        bucket = buckets[period(day)]
        for key, value in values.items():
            bucket[key] += value
    return buckets


@dataclass(slots=True)
class TitleBreakdowns:
    """Watch totals per genre, studio, network, decade, country, actor and director."""

    genres: defaultdict[str, BreakdownAccumulator] = field(default_factory=_breakdown_map)
    studios: defaultdict[str, BreakdownAccumulator] = field(default_factory=_breakdown_map)
    networks: defaultdict[str, BreakdownAccumulator] = field(default_factory=_breakdown_map)
    decades: defaultdict[str, BreakdownAccumulator] = field(default_factory=_breakdown_map)
    countries: defaultdict[str, BreakdownAccumulator] = field(default_factory=_breakdown_map)
    actors: defaultdict[str, PersonAccumulator] = field(default_factory=_person_map)
    directors: defaultdict[str, PersonAccumulator] = field(default_factory=_person_map)

    @classmethod
    def of(
        cls,
        titles: TitleWatches,
        ratings: Mapping[uuid.UUID, int],
        people: Mapping[uuid.UUID, People],
    ) -> TitleBreakdowns:
        """Add up all titles."""
        totals = cls()
        for media_id, title in titles.items():
            totals._add(title, ratings.get(media_id), people.get(media_id))
        return totals

    def _add(self, title: TitleWatch, rating: int | None, people: People | None) -> None:
        row = title.row
        title_id = row["media_id"]
        labels = [
            (self.genres, row["genres"]),
            (self.studios, row["studios"]),
            (self.networks, row["networks"]),
            (self.decades, [format_decade(row["release_year"])]),
            (self.countries, [str(c).upper() for c in row["countries"] or []]),
        ]
        for acc_map, values in labels:
            for value in values or []:
                label = str(value or "").strip()
                if not label:
                    continue
                acc = acc_map[label]
                acc.titles.add(title_id)
                acc.event_count += title.events
                acc.minutes += title.minutes
                if rating is not None:
                    acc.ratings[title_id] = rating

        for person_map, persons in zip((self.actors, self.directors), people or (), strict=False):
            for name, profile_path, person_id in persons:
                person = person_map[name]
                person.titles.add(title_id)
                person.event_count += title.events
                person.minutes += title.minutes
                person.profile_path = person.profile_path or profile_path
                person.person_id = person.person_id or person_id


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
    top = heapq.nsmallest(
        limit,
        acc_map.items(),
        key=lambda x: (-x[1].minutes, -x[1].event_count, -len(x[1].titles), x[0].lower()),
    )
    return [
        PersonStatItem(
            person_id=acc.person_id,
            name=name,
            title_count=len(acc.titles),
            event_count=acc.event_count,
            minutes=acc.minutes,
            hours=round_hours(acc.minutes),
            profile_path=acc.profile_path,
        )
        for name, acc in top
    ]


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
            total_minutes=bucket_minutes(raw_buckets[k]),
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
    daily_activity: Mapping[date, Mapping[str, int]],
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
        day_mins = bucket_minutes(info) if info else 0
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
            previous_total_minutes += bucket_minutes(prev_info)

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
