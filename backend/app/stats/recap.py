"""Yearly recap aggregation logic."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime

from sqlalchemy.engine import RowMapping

from app.stats.aggregators import (
    People,
    TitleBreakdowns,
    build_period_series,
    compute_streaks,
    empty_bucket,
    finalize_breakdowns,
    finalize_people,
    group_by_title,
    round_hours,
    section_watch_times,
)
from app.stats.schemas import RecapTopTitleItem, YearlyRecapStats


def compute_yearly_recap(
    *,
    dated_rows: Sequence[tuple[RowMapping, datetime]],
    people: Mapping[uuid.UUID, People],
    title_ratings: Mapping[uuid.UUID, int],
    available_years: set[int],
    recap_year: int | None,
    today_local: date,
) -> YearlyRecapStats:
    """Compute the YearlyRecapStats for a specific calendar year."""
    year = recap_year if recap_year is not None else max(available_years)
    year_rows = [(row, dt) for row, dt in dated_rows if dt.year == year]
    titles = group_by_title(row for row, _ in year_rows)
    totals = TitleBreakdowns.of(titles, title_ratings, people)

    months = {f"{year:04d}-{month:02d}": empty_bucket() for month in range(1, 13)}
    for row, dt in year_rows:
        month = months[f"{year:04d}-{dt.month:02d}"]
        month[row["kind"]] += row["duration_min"]
        month["events"] += 1

    active_dates = {dt.date() for _, dt in year_rows}
    _, longest_streak, _, _ = compute_streaks(active_dates, today_local)
    per_section = section_watch_times(titles)
    total_minutes = sum(s.minutes for s in per_section)
    scores = [title_ratings[mid] for mid in titles if mid in title_ratings]

    top_titles = sorted(
        (
            RecapTopTitleItem(
                media_id=str(mid),
                kind=t.row["kind"],
                tmdb_id=t.row["tmdb_id"],
                anilist_id=t.row["anilist_id"],
                title=t.row["display_title"],
                poster_path=t.row["poster_path"],
                user_rating=title_ratings.get(mid),
                minutes_watched=t.minutes,
                event_count=t.events,
            )
            for mid, t in titles.items()
        ),
        key=lambda t: (-(t.user_rating or 0), -t.minutes_watched, -t.event_count, t.title.lower()),
    )[:12]

    return YearlyRecapStats(
        year=year,
        available_years=sorted({*available_years, year}, reverse=True),
        total_minutes=total_minutes,
        total_hours=round_hours(total_minutes),
        total_events=len(year_rows),
        distinct_titles=len(titles),
        movies_watched=per_section[0].event_count,
        tv_episodes_watched=per_section[1].event_count,
        anime_episodes_watched=per_section[2].event_count,
        active_days=len(active_dates),
        longest_streak_days=longest_streak,
        average_rating=round(sum(scores) / len(scores), 2) if scores else None,
        per_section=per_section,
        by_month=build_period_series(months, max_items=12),
        top_genres=finalize_breakdowns(totals.genres, limit=10),
        top_studios=finalize_breakdowns(totals.studios, limit=10),
        top_networks=finalize_breakdowns(totals.networks, limit=10),
        top_actors=finalize_people(totals.actors, limit=10),
        top_directors=finalize_people(totals.directors, limit=10),
        top_titles=top_titles,
    )
