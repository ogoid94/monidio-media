"""Statistics aggregation service facade and orchestrator (M8, PRD §9, DATA_MODEL §7)."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.datetime_utils import resolve_user_tz
from app.stats.aggregators import (
    SECTIONS,
    People,
    TitleBreakdowns,
    TitleWatches,
    bucket_minutes,
    build_period_series,
    compute_screen_time_period,
    compute_streaks,
    empty_bucket,
    extract_credits_people_with_ids,
    finalize_breakdowns,
    finalize_people,
    group_by_title,
    group_days,
    round_hours,
    section_watch_times,
)
from app.stats.queries import (
    fetch_library_completion_counts,
    fetch_ratings_with_provider_scores,
    fetch_screen_credits_for_stats,
    fetch_user_timezone,
    fetch_watch_events_with_metadata,
)
from app.stats.recap import compute_yearly_recap
from app.stats.schemas import (
    ActivitySummaryStats,
    HeatmapDayItem,
    PeopleStats,
    PeriodActivitySummary,
    ProviderRatingComparison,
    RatingBucketItem,
    RatingsStats,
    ScreenTimeStats,
    SectionCompletionItem,
    StatsBreakdowns,
    StatsResponse,
    StreakAndHeatmapStats,
    WatchTimeTotals,
)
from app.stats.titles import compute_title_sections

type ProviderLiteral = Literal["mal", "anilist", "tmdb", "imdb"]

PROVIDER_LABELS: dict[ProviderLiteral, str] = {
    "mal": "MyAnimeList",
    "anilist": "AniList (10-pt scale)",
    "tmdb": "TMDB",
    "imdb": "IMDb",
}



def _week_key(day: date) -> str:
    year, week, _ = day.isocalendar()
    return f"{year:04d}-W{week:02d}"


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _year_key(day: date) -> str:
    return f"{day.year:04d}"


def _activity_summary(titles: TitleWatches, ratings: int) -> PeriodActivitySummary:
    movies, tv, anime = section_watch_times(titles)
    minutes = movies.minutes + tv.minutes + anime.minutes
    return PeriodActivitySummary(
        minutes=minutes,
        hours=round_hours(minutes),
        plays=movies.event_count + tv.event_count + anime.event_count,
        movies=movies.distinct_titles,
        shows=tv.distinct_titles,
        anime=anime.distinct_titles,
        episodes=tv.event_count + anime.event_count,
        ratings=ratings,
    )


def _provider_scores(row: RowMapping) -> dict[str, float | None]:
    """Return the community scores (0-10) comparable with one user rating."""
    is_title = row["season_number"] is None and row["episode_number"] is None
    if row["kind"] == "anime":
        if not is_title:
            return {}
        anilist = row["anilist_score"]
        return {"mal": row["mal_score"], "anilist": anilist and float(anilist) / 10.0}
    if is_title:
        tmdb = row["movie_tmdb_score"] if row["kind"] == "movie" else row["show_tmdb_score"]
        return {"tmdb": tmdb, "imdb": row["title_imdb_score"]}
    if row["episode_number"] is not None:
        return {"tmdb": row["ep_tmdb_score"], "imdb": row["ep_imdb_score"]}
    return {}


def _compare_provider(
    provider: ProviderLiteral,
    label: str,
    pairs: Sequence[tuple[int, float]],
) -> ProviderRatingComparison:
    if not pairs:
        return ProviderRatingComparison(provider=provider, label=label, shared_count=0)
    user_avg = round(sum(u for u, _ in pairs) / len(pairs), 2)
    provider_avg = round(sum(p for _, p in pairs) / len(pairs), 2)
    return ProviderRatingComparison(
        provider=provider,
        label=label,
        shared_count=len(pairs),
        user_average=user_avg,
        provider_average=provider_avg,
        difference=round(user_avg - provider_avg, 2),
    )


def _compute_ratings(rows: Sequence[RowMapping]) -> RatingsStats:
    """Return the rating distribution and the comparison with community scores."""
    counts = Counter((row["rating"], row["kind"]) for row in rows)
    pairs: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for row in rows:
        for provider, score in _provider_scores(row).items():
            if score:
                pairs[provider].append((row["rating"], float(score)))

    seasons = sum(
        r["season_number"] is not None and r["episode_number"] is None for r in rows
    )
    episodes = sum(r["episode_number"] is not None for r in rows)
    return RatingsStats(
        total_ratings=len(rows),
        title_ratings_count=len(rows) - seasons - episodes,
        season_ratings_count=seasons,
        episode_ratings_count=episodes,
        overall_average=round(sum(r["rating"] for r in rows) / len(rows), 2) if rows else None,
        distribution=[
            RatingBucketItem(
                rating=score,
                count=sum(counts[score, section] for section in SECTIONS),
                movie_count=counts[score, "movie"],
                tv_count=counts[score, "tv"],
                anime_count=counts[score, "anime"],
            )
            for score in range(1, 11)
        ],
        provider_comparisons=[
            _compare_provider(provider, label, pairs[provider])
            for provider, label in PROVIDER_LABELS.items()
        ],
    )


def _compute_completion(lib_rows: Sequence[RowMapping]) -> list[SectionCompletionItem]:
    """Return completion and drop rates for all sections together and each one."""
    status_counts: dict[str, dict[str, int]] = {
        scope: {"watching": 0, "completed": 0, "plan_to_watch": 0, "dropped": 0}
        for scope in ("all", "movie", "tv", "anime")
    }
    for l_row in lib_rows:
        k = str(l_row["kind"])
        st = str(l_row["status"])
        c = int(l_row["cnt"])
        if k in status_counts and st in status_counts[k]:
            status_counts[k][st] += c
            status_counts["all"][st] += c

    completion_items: list[SectionCompletionItem] = []
    for scope in ("all", "movie", "tv", "anime"):
        sc = status_counts[scope]
        tot = sc["watching"] + sc["completed"] + sc["plan_to_watch"] + sc["dropped"]
        comp_rate = round((sc["completed"] / tot) * 100.0, 1) if tot > 0 else 0.0
        drop_rate = round((sc["dropped"] / tot) * 100.0, 1) if tot > 0 else 0.0
        completion_items.append(
            SectionCompletionItem(
                scope=scope,
                watching=sc["watching"],
                completed=sc["completed"],
                plan_to_watch=sc["plan_to_watch"],
                dropped=sc["dropped"],
                total=tot,
                completion_rate=comp_rate,
                drop_rate=drop_rate,
            )
        )
    return completion_items


def _compute_heatmap(days: dict[date, dict[str, int]], today_local: date) -> StreakAndHeatmapStats:
    """Return watch streaks and the activity heatmap of the last 365 days."""
    current, longest, longest_start, longest_end = compute_streaks(set(days), today_local)
    heatmap = []
    for offset in range(364, -1, -1):
        day = today_local - timedelta(days=offset)
        bucket = days.get(day) or empty_bucket()
        heatmap.append(
            HeatmapDayItem(
                date=day, event_count=bucket["events"], minutes=bucket_minutes(bucket)
            )
        )
    return StreakAndHeatmapStats(
        current_streak_days=current,
        longest_streak_days=longest,
        longest_streak_start=longest_start,
        longest_streak_end=longest_end,
        total_active_days=len(days),
        heatmap=heatmap,
    )


async def get_user_stats(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    recap_year: int | None = None,
    user_timezone: str | None = None,
    now_utc: datetime | None = None,
) -> StatsResponse:
    """Compute complete personal statistics and yearly recap for `user_id`."""
    current_utc = now_utc or datetime.now(UTC)
    if current_utc.tzinfo is None:
        current_utc = current_utc.replace(tzinfo=UTC)

    if user_timezone is None:
        user_timezone = await fetch_user_timezone(session, user_id)

    user_tz, canonical_tz = resolve_user_tz(user_timezone)
    today_local = current_utc.astimezone(user_tz).date()
    # 1. Load watch events with duration & metadata
    watch_rows = await fetch_watch_events_with_metadata(session, user_id)

    # 2. Load user ratings and provider scores
    rating_rows = await fetch_ratings_with_provider_scores(session, user_id)

    title_ratings: dict[uuid.UUID, int] = {}
    for r_row in rating_rows:
        if r_row["season_number"] is None and r_row["episode_number"] is None:
            title_ratings[r_row["media_id"]] = int(r_row["rating"])

    # 3. Aggregate per title and per day
    titles = group_by_title(watch_rows)
    dated_rows = [
        (row, row["watched_at"].astimezone(user_tz)) for row in watch_rows if row["watched_at"]
    ]
    days: dict[date, dict[str, int]] = defaultdict(empty_bucket)
    dated_events: list[tuple[date, int, int]] = []
    for row, local_dt in dated_rows:
        day = local_dt.date()
        days[day][row["kind"]] += row["duration_min"]
        days[day]["events"] += 1
        dated_events.append((day, local_dt.hour, row["duration_min"]))

    credits_rows = await fetch_screen_credits_for_stats(
        session, [mid for mid, t in titles.items() if t.row["kind"] != "anime"]
    )
    people: dict[uuid.UUID, People] = {
        c["media_id"]: extract_credits_people_with_ids(c["credits"]) for c in credits_rows
    }
    totals = TitleBreakdowns.of(titles, title_ratings, people)

    by_week = group_days(days, _week_key, today_local)
    by_month = group_days(days, _month_key, today_local)
    by_year = group_days(days, _year_key, today_local)
    all_time = _activity_summary(titles, len(rating_rows))
    this_month_key = _month_key(today_local)
    this_month = _activity_summary(
        group_by_title(row for row, dt in dated_rows if _month_key(dt) == this_month_key),
        sum(_month_key(r["rated_at"].astimezone(user_tz)) == this_month_key for r in rating_rows),
    )

    watch_time_totals = WatchTimeTotals(
        total_minutes=all_time.minutes,
        total_hours=all_time.hours,
        total_days=round(all_time.minutes / 1440.0, 2),
        total_events=all_time.plays,
        this_week_minutes=bucket_minutes(by_week[_week_key(today_local)]),
        this_month_minutes=this_month.minutes,
        this_year_minutes=bucket_minutes(by_year[_year_key(today_local)]),
        per_section=section_watch_times(titles),
        by_week=build_period_series(by_week, max_items=52),
        by_month=build_period_series(by_month, max_items=36),
        by_year=build_period_series(by_year, max_items=20),
    )

    breakdowns = StatsBreakdowns(
        genres=finalize_breakdowns(totals.genres, limit=25),
        studios=finalize_breakdowns(totals.studios, limit=20),
        networks=finalize_breakdowns(totals.networks, limit=20),
        decades=sorted(
            finalize_breakdowns(totals.decades, limit=20),
            key=lambda d: d.label,
        ),
        countries=finalize_breakdowns(totals.countries, limit=20),
    )

    people_stats = PeopleStats(
        actors=finalize_people(totals.actors, limit=20),
        directors=finalize_people(totals.directors, limit=20),
    )

    recap_stats = compute_yearly_recap(
        dated_rows=dated_rows,
        people=people,
        title_ratings=title_ratings,
        available_years={today_local.year, *(day.year for day in days)},
        recap_year=recap_year,
        today_local=today_local,
    )

    screen_time = ScreenTimeStats(
        last_7_days=compute_screen_time_period(
            days, dated_events, today_local, days=7
        ),
        last_30_days=compute_screen_time_period(
            days, dated_events, today_local, days=30
        ),
    )

    return StatsResponse(
        timezone=canonical_tz,
        watch_time=watch_time_totals,
        breakdowns=breakdowns,
        ratings=_compute_ratings(rating_rows),
        completion=_compute_completion(await fetch_library_completion_counts(session, user_id)),
        streaks=_compute_heatmap(days, today_local),
        people=people_stats,
        recap=recap_stats,
        activity_summary=ActivitySummaryStats(this_month=this_month, all_time=all_time),
        screen_time=screen_time,
        title_sections=await compute_title_sections(
            session, user_id, canonical_tz, today_local.year
        ),
    )

