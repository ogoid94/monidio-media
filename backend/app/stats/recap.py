"""Yearly recap aggregation logic."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

from app.core.datetime_utils import ensure_utc
from app.stats.aggregators import (
    BreakdownAccumulator,
    PersonAccumulator,
    compute_streaks,
    finalize_breakdowns,
    finalize_people,
    round_hours,
)
from app.stats.schemas import (
    RecapTopTitleItem,
    SectionWatchTime,
    StatsSectionLiteral,
    TimePeriodBucket,
    YearlyRecapStats,
)

SECTIONS: tuple[StatsSectionLiteral, ...] = ("movie", "tv", "anime")


def compute_yearly_recap(
    *,
    watch_rows: Sequence[Any],
    parsed_credits_cache: Mapping[str, Any],
    title_ratings_by_media: Mapping[str, int],
    available_years_set: set[int],
    recap_year: int | None,
    today_local: date,
    user_tz: ZoneInfo,
) -> YearlyRecapStats:
    """Compute the YearlyRecapStats for a specific calendar year."""
    available_years = sorted(available_years_set, reverse=True)
    target_year = recap_year if recap_year is not None else available_years[0]
    if target_year not in available_years_set:
        available_years = sorted({*available_years_set, target_year}, reverse=True)

    recap_sec_mins: dict[StatsSectionLiteral, int] = {"movie": 0, "tv": 0, "anime": 0}
    recap_sec_events: dict[StatsSectionLiteral, int] = {"movie": 0, "tv": 0, "anime": 0}
    recap_sec_titles: dict[StatsSectionLiteral, set[str]] = {
        "movie": set(),
        "tv": set(),
        "anime": set(),
    }
    recap_months: dict[str, dict[str, int]] = {
        f"{target_year:04d}-{m:02d}": {"movie": 0, "tv": 0, "anime": 0, "events": 0}
        for m in range(1, 13)
    }
    recap_genres: dict[str, BreakdownAccumulator] = defaultdict(BreakdownAccumulator)
    recap_studios: dict[str, BreakdownAccumulator] = defaultdict(BreakdownAccumulator)
    recap_networks: dict[str, BreakdownAccumulator] = defaultdict(BreakdownAccumulator)
    recap_actors: dict[str, PersonAccumulator] = defaultdict(PersonAccumulator)
    recap_directors: dict[str, PersonAccumulator] = defaultdict(PersonAccumulator)
    recap_active_dates: set[date] = set()
    recap_titles_map: dict[str, dict[str, Any]] = {}

    for row in watch_rows:
        watched_at = row["watched_at"]
        if watched_at is None:
            continue
        w_utc = ensure_utc(watched_at)
        assert w_utc is not None
        local_dt = w_utc.astimezone(user_tz)
        if local_dt.year != target_year:
            continue

        kind = str(row["kind"])
        if kind not in ("movie", "tv", "anime"):
            continue
        sec_r: StatsSectionLiteral = kind  # type: ignore[assignment]
        mid_str = str(row["media_id"])
        dur = max(0, int(row["duration_min"] or 0))
        user_title_rating = title_ratings_by_media.get(mid_str)

        recap_sec_mins[sec_r] += dur
        recap_sec_events[sec_r] += 1
        recap_sec_titles[sec_r].add(mid_str)
        recap_active_dates.add(local_dt.date())

        mo_key = f"{target_year:04d}-{local_dt.month:02d}"
        recap_months[mo_key][sec_r] += dur
        recap_months[mo_key]["events"] += 1

        if mid_str not in recap_titles_map:
            recap_titles_map[mid_str] = {
                "media_id": mid_str,
                "kind": sec_r,
                "tmdb_id": int(row["tmdb_id"]) if row["tmdb_id"] is not None else None,
                "anilist_id": int(row["anilist_id"]) if row["anilist_id"] is not None else None,
                "title": str(row["display_title"]),
                "poster_path": row["poster_path"],
                "user_rating": user_title_rating,
                "minutes_watched": 0,
                "event_count": 0,
            }
        recap_titles_map[mid_str]["minutes_watched"] += dur
        recap_titles_map[mid_str]["event_count"] += 1

        for g in row["genres"] or []:
            g_clean = str(g).strip()
            if g_clean:
                b = recap_genres[g_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        for st in row["studios"] or []:
            st_clean = str(st).strip()
            if st_clean:
                b = recap_studios[st_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        for net in row["networks"] or []:
            net_clean = str(net).strip()
            if net_clean:
                b = recap_networks[net_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        if sec_r in ("movie", "tv") and mid_str in parsed_credits_cache:
            actors, directors = parsed_credits_cache[mid_str]
            for actor_name, actor_profile, actor_pid in actors:
                pa = recap_actors[actor_name]
                pa.titles.add(mid_str)
                pa.event_count += 1
                pa.minutes += dur
                if pa.profile_path is None and actor_profile is not None:
                    pa.profile_path = actor_profile
                if pa.person_id is None and actor_pid is not None:
                    pa.person_id = actor_pid
            for dir_name, dir_profile, dir_pid in directors:
                pd = recap_directors[dir_name]
                pd.titles.add(mid_str)
                pd.event_count += 1
                pd.minutes += dur
                if pd.profile_path is None and dir_profile is not None:
                    pd.profile_path = dir_profile
                if pd.person_id is None and dir_pid is not None:
                    pd.person_id = dir_pid

    _, recap_longest_streak, _, _ = compute_streaks(recap_active_dates, today_local)
    recap_total_mins = sum(recap_sec_mins.values())
    recap_total_events = sum(recap_sec_events.values())
    recap_all_titles = (
        recap_sec_titles["movie"] | recap_sec_titles["tv"] | recap_sec_titles["anime"]
    )
    recap_rated_scores = [
        int(t["user_rating"])
        for t in recap_titles_map.values()
        if t["user_rating"] is not None
    ]

    top_recap_titles = sorted(
        recap_titles_map.values(),
        key=lambda t: (
            -(t["user_rating"] or 0),
            -t["minutes_watched"],
            -t["event_count"],
            t["title"].lower(),
        ),
    )[:12]

    return YearlyRecapStats(
        year=target_year,
        available_years=available_years,
        total_minutes=recap_total_mins,
        total_hours=round_hours(recap_total_mins),
        total_events=recap_total_events,
        distinct_titles=len(recap_all_titles),
        movies_watched=recap_sec_events["movie"],
        tv_episodes_watched=recap_sec_events["tv"],
        anime_episodes_watched=recap_sec_events["anime"],
        active_days=len(recap_active_dates),
        longest_streak_days=recap_longest_streak,
        average_rating=(
            round(sum(recap_rated_scores) / len(recap_rated_scores), 2)
            if recap_rated_scores
            else None
        ),
        per_section=[
            SectionWatchTime(
                section=sec,
                minutes=recap_sec_mins[sec],
                hours=round_hours(recap_sec_mins[sec]),
                event_count=recap_sec_events[sec],
                distinct_titles=len(recap_sec_titles[sec]),
            )
            for sec in SECTIONS
        ],
        by_month=[
            TimePeriodBucket(
                period=k,
                movie_minutes=recap_months[k]["movie"],
                tv_minutes=recap_months[k]["tv"],
                anime_minutes=recap_months[k]["anime"],
                total_minutes=(
                    recap_months[k]["movie"]
                    + recap_months[k]["tv"]
                    + recap_months[k]["anime"]
                ),
                event_count=recap_months[k]["events"],
            )
            for k in sorted(recap_months.keys())
        ],
        top_genres=finalize_breakdowns(recap_genres, limit=10),
        top_studios=finalize_breakdowns(recap_studios, limit=10),
        top_networks=finalize_breakdowns(recap_networks, limit=10),
        top_actors=finalize_people(recap_actors, limit=10),
        top_directors=finalize_people(recap_directors, limit=10),
        top_titles=[RecapTopTitleItem(**t) for t in top_recap_titles],
    )
