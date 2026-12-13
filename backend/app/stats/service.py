"""Statistics aggregation service facade and orchestrator (M8, PRD §9, DATA_MODEL §7)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.datetime_utils import ensure_utc, resolve_user_tz
from app.stats.aggregators import (
    BreakdownAccumulator,
    PersonAccumulator,
    build_period_series,
    compute_screen_time_period,
    compute_streaks,
    extract_credits_people_with_ids,
    finalize_breakdowns,
    finalize_people,
    format_decade,
    round_hours,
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
    SectionWatchTime,
    StatsBreakdowns,
    StatsResponse,
    StatsSectionLiteral,
    StreakAndHeatmapStats,
    WatchTimeTotals,
)

SECTIONS: tuple[StatsSectionLiteral, ...] = ("movie", "tv", "anime")
_resolve_timezone = resolve_user_tz

# Backwards-compatible aliases for private helper symbols
_round_hours = round_hours
_format_decade = format_decade
_extract_credits_people_with_ids = extract_credits_people_with_ids
_finalize_breakdowns = finalize_breakdowns
_finalize_people = finalize_people
_compute_streaks = compute_streaks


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
    current_iso_year, current_iso_week, _ = today_local.isocalendar()
    current_week_key = f"{current_iso_year:04d}-W{current_iso_week:02d}"
    current_month_key = f"{today_local.year:04d}-{today_local.month:02d}"
    current_year_key = f"{today_local.year:04d}"

    # 1. Load watch events with duration & metadata
    watch_rows = await fetch_watch_events_with_metadata(session, user_id)

    # 2. Load user ratings and provider scores
    rating_rows = await fetch_ratings_with_provider_scores(session, user_id)

    title_ratings_by_media: dict[str, int] = {}
    for r_row in rating_rows:
        if r_row["season_number"] is None and r_row["episode_number"] is None:
            title_ratings_by_media[str(r_row["media_id"])] = int(r_row["rating"])

    # 3. Aggregate Watch Time, Periods, Streaks, Breakdowns & People
    section_minutes: dict[StatsSectionLiteral, int] = {"movie": 0, "tv": 0, "anime": 0}
    section_events: dict[StatsSectionLiteral, int] = {"movie": 0, "tv": 0, "anime": 0}
    section_titles: dict[StatsSectionLiteral, set[str]] = {
        "movie": set(),
        "tv": set(),
        "anime": set(),
    }

    week_buckets: dict[str, dict[str, int]] = defaultdict(
        lambda: {"movie": 0, "tv": 0, "anime": 0, "events": 0}
    )
    month_buckets: dict[str, dict[str, int]] = defaultdict(
        lambda: {"movie": 0, "tv": 0, "anime": 0, "events": 0}
    )
    year_buckets: dict[str, dict[str, int]] = defaultdict(
        lambda: {"movie": 0, "tv": 0, "anime": 0, "events": 0}
    )

    daily_activity: dict[date, dict[str, int]] = defaultdict(
        lambda: {"events": 0, "minutes": 0}
    )
    dated_events: list[tuple[date, int, int]] = []
    this_month_minutes = 0
    this_month_plays = 0
    this_month_episodes = 0
    this_month_titles: dict[StatsSectionLiteral, set[str]] = {
        "movie": set(),
        "tv": set(),
        "anime": set(),
    }
    available_years_set: set[int] = {today_local.year}

    genre_acc: dict[str, BreakdownAccumulator] = defaultdict(BreakdownAccumulator)
    studio_acc: dict[str, BreakdownAccumulator] = defaultdict(BreakdownAccumulator)
    network_acc: dict[str, BreakdownAccumulator] = defaultdict(BreakdownAccumulator)
    decade_acc: dict[str, BreakdownAccumulator] = defaultdict(BreakdownAccumulator)
    country_acc: dict[str, BreakdownAccumulator] = defaultdict(BreakdownAccumulator)

    actor_acc: dict[str, PersonAccumulator] = defaultdict(PersonAccumulator)
    director_acc: dict[str, PersonAccumulator] = defaultdict(PersonAccumulator)

    screen_media_stats: dict[uuid.UUID, list[int]] = defaultdict(lambda: [0, 0])
    parsed_credits_cache: dict[
        str,
        tuple[
            list[tuple[str, str | None, int | None]],
            list[tuple[str, str | None, int | None]],
        ],
    ] = {}

    for row in watch_rows:
        kind = str(row["kind"])
        if kind not in ("movie", "tv", "anime"):
            continue
        sec: StatsSectionLiteral = kind  # type: ignore[assignment]
        mid_str = str(row["media_id"])
        dur = max(0, int(row["duration_min"] or 0))
        user_title_rating = title_ratings_by_media.get(mid_str)

        section_minutes[sec] += dur
        section_events[sec] += 1
        section_titles[sec].add(mid_str)

        watched_at: datetime | None = row["watched_at"]
        if watched_at is not None:
            w_utc = ensure_utc(watched_at)
            assert w_utc is not None
            local_dt = w_utc.astimezone(user_tz)
            local_date = local_dt.date()
            iso_yr, iso_wk, _ = local_date.isocalendar()
            wk_key = f"{iso_yr:04d}-W{iso_wk:02d}"
            mo_key = f"{local_date.year:04d}-{local_date.month:02d}"
            yr_key = f"{local_date.year:04d}"

            week_buckets[wk_key][sec] += dur
            week_buckets[wk_key]["events"] += 1
            month_buckets[mo_key][sec] += dur
            month_buckets[mo_key]["events"] += 1
            year_buckets[yr_key][sec] += dur
            year_buckets[yr_key]["events"] += 1

            daily_activity[local_date]["events"] += 1
            daily_activity[local_date]["minutes"] += dur
            dated_events.append((local_date, local_dt.hour, dur))
            available_years_set.add(local_date.year)

            if mo_key == current_month_key:
                this_month_minutes += dur
                this_month_plays += 1
                if sec in ("tv", "anime"):
                    this_month_episodes += 1
                this_month_titles[sec].add(mid_str)

        for g in row["genres"] or []:
            g_clean = str(g).strip()
            if g_clean:
                b = genre_acc[g_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        for st in row["studios"] or []:
            st_clean = str(st).strip()
            if st_clean:
                b = studio_acc[st_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        for net in row["networks"] or []:
            net_clean = str(net).strip()
            if net_clean:
                b = network_acc[net_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        rel_year = int(row["release_year"]) if row["release_year"] is not None else None
        decade_label = format_decade(rel_year)
        if decade_label:
            b = decade_acc[decade_label]
            b.titles.add(mid_str)
            b.event_count += 1
            b.minutes += dur
            if user_title_rating is not None:
                b.ratings[mid_str] = user_title_rating

        for c in row["countries"] or []:
            c_clean = str(c).strip().upper()
            if c_clean:
                b = country_acc[c_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        if sec in ("movie", "tv"):
            mid_uuid = row["media_id"]
            if isinstance(mid_uuid, str):
                mid_uuid = uuid.UUID(mid_uuid)
            screen_media_stats[mid_uuid][0] += 1
            screen_media_stats[mid_uuid][1] += dur

    if screen_media_stats:
        credits_rows = await fetch_screen_credits_for_stats(
            session, list(screen_media_stats.keys())
        )
        for c_row in credits_rows:
            mid_str = str(c_row["media_id"])
            actors, directors = extract_credits_people_with_ids(c_row["credits"])
            parsed_credits_cache[mid_str] = (actors, directors)
            ev_cnt, mins = screen_media_stats[c_row["media_id"]]
            for actor_name, actor_profile, actor_pid in actors:
                pa = actor_acc[actor_name]
                pa.titles.add(mid_str)
                pa.event_count += ev_cnt
                pa.minutes += mins
                if pa.profile_path is None and actor_profile is not None:
                    pa.profile_path = actor_profile
                if pa.person_id is None and actor_pid is not None:
                    pa.person_id = actor_pid
            for dir_name, dir_profile, dir_pid in directors:
                pd = director_acc[dir_name]
                pd.titles.add(mid_str)
                pd.event_count += ev_cnt
                pd.minutes += mins
                if pd.profile_path is None and dir_profile is not None:
                    pd.profile_path = dir_profile
                if pd.person_id is None and dir_pid is not None:
                    pd.person_id = dir_pid

    total_minutes = sum(section_minutes.values())
    total_events = sum(section_events.values())

    per_section_watch_time = [
        SectionWatchTime(
            section=sec,
            minutes=section_minutes[sec],
            hours=round_hours(section_minutes[sec]),
            event_count=section_events[sec],
            distinct_titles=len(section_titles[sec]),
        )
        for sec in SECTIONS
    ]

    this_week_mins = (
        week_buckets[current_week_key]["movie"]
        + week_buckets[current_week_key]["tv"]
        + week_buckets[current_week_key]["anime"]
        if current_week_key in week_buckets
        else 0
    )
    this_month_mins = (
        month_buckets[current_month_key]["movie"]
        + month_buckets[current_month_key]["tv"]
        + month_buckets[current_month_key]["anime"]
        if current_month_key in month_buckets
        else 0
    )
    this_year_mins = (
        year_buckets[current_year_key]["movie"]
        + year_buckets[current_year_key]["tv"]
        + year_buckets[current_year_key]["anime"]
        if current_year_key in year_buckets
        else 0
    )

    watch_time_totals = WatchTimeTotals(
        total_minutes=total_minutes,
        total_hours=round_hours(total_minutes),
        total_days=round(total_minutes / 1440.0, 2),
        total_events=total_events,
        this_week_minutes=this_week_mins,
        this_month_minutes=this_month_mins,
        this_year_minutes=this_year_mins,
        per_section=per_section_watch_time,
        by_week=build_period_series(week_buckets, max_items=52),
        by_month=build_period_series(month_buckets, max_items=36),
        by_year=build_period_series(year_buckets, max_items=20),
    )

    breakdowns = StatsBreakdowns(
        genres=finalize_breakdowns(genre_acc, limit=25),
        studios=finalize_breakdowns(studio_acc, limit=20),
        networks=finalize_breakdowns(network_acc, limit=20),
        decades=sorted(
            finalize_breakdowns(decade_acc, limit=20),
            key=lambda d: d.label,
        ),
        countries=finalize_breakdowns(country_acc, limit=20),
    )

    people_stats = PeopleStats(
        actors=finalize_people(actor_acc, limit=20),
        directors=finalize_people(director_acc, limit=20),
    )

    # 4. Rating Distribution & Provider Comparisons
    dist_map: dict[int, dict[str, int]] = {
        score: {"all": 0, "movie": 0, "tv": 0, "anime": 0}
        for score in range(1, 11)
    }
    title_r_count = 0
    season_r_count = 0
    episode_r_count = 0
    this_month_ratings = 0
    all_scores: list[int] = []

    comp_pairs: dict[str, list[tuple[float, float]]] = {
        "mal": [],
        "anilist": [],
        "tmdb": [],
        "imdb": [],
    }

    for r_row in rating_rows:
        score = int(r_row["rating"])
        if score < 1 or score > 10:
            continue
        kind = str(r_row["kind"])
        all_scores.append(score)
        dist_map[score]["all"] += 1
        if kind in ("movie", "tv", "anime"):
            dist_map[score][kind] += 1

        s_num = r_row["season_number"]
        e_num = r_row["episode_number"]
        is_title_level = s_num is None and e_num is None
        is_episode_level = e_num is not None

        if is_title_level:
            title_r_count += 1
        elif s_num is not None and e_num is None:
            season_r_count += 1
        else:
            episode_r_count += 1

        rated_at: datetime | None = r_row["rated_at"]
        if rated_at is not None:
            r_utc = ensure_utc(rated_at)
            assert r_utc is not None
            r_local_date = r_utc.astimezone(user_tz).date()
            if (
                r_local_date.year == today_local.year
                and r_local_date.month == today_local.month
            ):
                this_month_ratings += 1

        if kind == "anime" and is_title_level:
            if r_row["mal_score"] is not None:
                mal_val = float(r_row["mal_score"])
                if mal_val > 0:
                    comp_pairs["mal"].append((float(score), mal_val))
            if r_row["anilist_score"] is not None:
                al_val = float(r_row["anilist_score"]) / 10.0
                if al_val > 0:
                    comp_pairs["anilist"].append((float(score), al_val))
        elif kind in ("movie", "tv"):
            if is_title_level:
                tmdb_raw = (
                    r_row["movie_tmdb_score"]
                    if kind == "movie"
                    else r_row["show_tmdb_score"]
                )
                if tmdb_raw is not None and float(tmdb_raw) > 0:
                    comp_pairs["tmdb"].append((float(score), float(tmdb_raw)))
                if r_row["title_imdb_score"] is not None and float(r_row["title_imdb_score"]) > 0:
                    comp_pairs["imdb"].append(
                        (float(score), float(r_row["title_imdb_score"]))
                    )
            elif is_episode_level and kind == "tv":
                if r_row["ep_tmdb_score"] is not None and float(r_row["ep_tmdb_score"]) > 0:
                    comp_pairs["tmdb"].append((float(score), float(r_row["ep_tmdb_score"])))
                if r_row["ep_imdb_score"] is not None and float(r_row["ep_imdb_score"]) > 0:
                    comp_pairs["imdb"].append((float(score), float(r_row["ep_imdb_score"])))

    provider_labels: list[tuple[Literal["mal", "anilist", "tmdb", "imdb"], str]] = [
        ("mal", "MyAnimeList"),
        ("anilist", "AniList (10-pt scale)"),
        ("tmdb", "TMDB"),
        ("imdb", "IMDb"),
    ]
    provider_comparisons: list[ProviderRatingComparison] = []
    for prov_key, prov_label in provider_labels:
        pairs = comp_pairs[prov_key]
        if not pairs:
            provider_comparisons.append(
                ProviderRatingComparison(
                    provider=prov_key,
                    label=prov_label,
                    shared_count=0,
                )
            )
        else:
            u_avg = round(sum(u for u, _ in pairs) / len(pairs), 2)
            p_avg = round(sum(p for _, p in pairs) / len(pairs), 2)
            provider_comparisons.append(
                ProviderRatingComparison(
                    provider=prov_key,
                    label=prov_label,
                    shared_count=len(pairs),
                    user_average=u_avg,
                    provider_average=p_avg,
                    difference=round(u_avg - p_avg, 2),
                )
            )

    ratings_stats = RatingsStats(
        total_ratings=len(all_scores),
        title_ratings_count=title_r_count,
        season_ratings_count=season_r_count,
        episode_ratings_count=episode_r_count,
        overall_average=round(sum(all_scores) / len(all_scores), 2) if all_scores else None,
        distribution=[
            RatingBucketItem(
                rating=score,
                count=dist_map[score]["all"],
                movie_count=dist_map[score]["movie"],
                tv_count=dist_map[score]["tv"],
                anime_count=dist_map[score]["anime"],
            )
            for score in range(1, 11)
        ],
        provider_comparisons=provider_comparisons,
    )

    # 5. Completion & Drop Rates
    lib_rows = await fetch_library_completion_counts(session, user_id)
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

    # 6. Streaks & Heatmap
    active_dates = set(daily_activity.keys())
    cur_streak, max_streak, max_start, max_end = compute_streaks(active_dates, today_local)

    heatmap_start = today_local - timedelta(days=364)
    heatmap_days: list[HeatmapDayItem] = []
    cursor_d = heatmap_start
    while cursor_d <= today_local:
        day_info = daily_activity.get(cursor_d)
        heatmap_days.append(
            HeatmapDayItem(
                date=cursor_d,
                event_count=day_info["events"] if day_info else 0,
                minutes=day_info["minutes"] if day_info else 0,
            )
        )
        cursor_d += timedelta(days=1)

    streaks_stats = StreakAndHeatmapStats(
        current_streak_days=cur_streak,
        longest_streak_days=max_streak,
        longest_streak_start=max_start,
        longest_streak_end=max_end,
        total_active_days=len(active_dates),
        heatmap=heatmap_days,
    )

    # 7. Yearly Recap
    recap_stats = compute_yearly_recap(
        watch_rows=watch_rows,
        parsed_credits_cache=parsed_credits_cache,
        title_ratings_by_media=title_ratings_by_media,
        available_years_set=available_years_set,
        recap_year=recap_year,
        today_local=today_local,
        user_tz=user_tz,
    )

    # 8. Activity Summary (This Month vs All Time) & Screen Time
    activity_summary = ActivitySummaryStats(
        this_month=PeriodActivitySummary(
            minutes=this_month_minutes,
            hours=round_hours(this_month_minutes),
            plays=this_month_plays,
            movies=len(this_month_titles["movie"]),
            shows=len(this_month_titles["tv"]),
            anime=len(this_month_titles["anime"]),
            episodes=this_month_episodes,
            ratings=this_month_ratings,
        ),
        all_time=PeriodActivitySummary(
            minutes=total_minutes,
            hours=round_hours(total_minutes),
            plays=total_events,
            movies=len(section_titles["movie"]),
            shows=len(section_titles["tv"]),
            anime=len(section_titles["anime"]),
            episodes=section_events["tv"] + section_events["anime"],
            ratings=len(all_scores),
        ),
    )

    screen_time = ScreenTimeStats(
        last_7_days=compute_screen_time_period(
            daily_activity, dated_events, today_local, days=7
        ),
        last_30_days=compute_screen_time_period(
            daily_activity, dated_events, today_local, days=30
        ),
    )

    return StatsResponse(
        timezone=canonical_tz,
        watch_time=watch_time_totals,
        breakdowns=breakdowns,
        ratings=ratings_stats,
        completion=completion_items,
        streaks=streaks_stats,
        people=people_stats,
        recap=recap_stats,
        activity_summary=activity_summary,
        screen_time=screen_time,
    )


__all__ = [
    "SECTIONS",
    "_compute_streaks",
    "_extract_credits_people_with_ids",
    "_finalize_breakdowns",
    "_finalize_people",
    "_format_decade",
    "_resolve_timezone",
    "_round_hours",
    "get_user_stats",
]
