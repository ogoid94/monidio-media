"""Statistics aggregation service (M8, PRD §9, DATA_MODEL §7)."""

from __future__ import annotations

import itertools
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.stats.schemas import (
    BreakdownItem,
    HeatmapDayItem,
    PeopleStats,
    PersonStatItem,
    ProviderRatingComparison,
    RatingBucketItem,
    RatingsStats,
    RecapTopTitleItem,
    SectionCompletionItem,
    SectionWatchTime,
    StatsBreakdowns,
    StatsResponse,
    StatsSectionLiteral,
    StreakAndHeatmapStats,
    TimePeriodBucket,
    WatchTimeTotals,
    YearlyRecapStats,
)

DEFAULT_TIMEZONE = "Europe/Zurich"
SECTIONS: tuple[StatsSectionLiteral, ...] = ("movie", "tv", "anime")


def _resolve_timezone(tz_name: str | None) -> tuple[ZoneInfo, str]:
    """Return a valid (ZoneInfo, canonical_name), falling back to Europe/Zurich."""
    cleaned = (tz_name or "").strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(cleaned), cleaned
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE), DEFAULT_TIMEZONE


def _round_hours(minutes: int) -> float:
    return round(minutes / 60.0, 1)


def _format_decade(year: int | None) -> str | None:
    if year is None or year < 1880 or year > 2100:
        return None
    decade_start = (year // 10) * 10
    return f"{decade_start}s"


def _extract_credits_people_with_ids(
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


def _extract_credits_people(
    credits: Any,
) -> tuple[list[tuple[str, str | None]], list[tuple[str, str | None]]]:
    """Extract (actors, directors) as [(name, profile_path)] from stored credits JSONB."""
    actors, directors = _extract_credits_people_with_ids(credits)
    return (
        [(n, p) for n, p, _ in actors],
        [(n, p) for n, p, _ in directors],
    )


@dataclass(slots=True)
class _BreakdownAccumulator:
    titles: set[str] = field(default_factory=set)
    event_count: int = 0
    minutes: int = 0
    ratings: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class _PersonAccumulator:
    titles: set[str] = field(default_factory=set)
    event_count: int = 0
    minutes: int = 0
    profile_path: str | None = None
    person_id: int | None = None


def _finalize_breakdowns(
    acc_map: dict[str, _BreakdownAccumulator],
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
                hours=_round_hours(acc.minutes),
                average_user_rating=avg_rating,
            )
        )
    items.sort(key=lambda x: (-x.minutes, -x.title_count, -x.event_count, x.label.lower()))
    return items[:limit]


def _finalize_people(
    acc_map: dict[str, _PersonAccumulator],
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
            hours=_round_hours(acc.minutes),
            profile_path=acc.profile_path,
        )
        for name, acc in acc_map.items()
        if name
    ]
    items.sort(key=lambda x: (-x.minutes, -x.event_count, -x.title_count, x.name.lower()))
    return items[:limit]


def _compute_streaks(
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
        tz_row = (
            await session.execute(
                text("SELECT timezone FROM user_settings WHERE user_id = :uid"),
                {"uid": user_id},
            )
        ).first()
        if tz_row is not None and tz_row[0]:
            user_timezone = str(tz_row[0])

    user_tz, canonical_tz = _resolve_timezone(user_timezone)
    today_local = current_utc.astimezone(user_tz).date()
    current_iso_year, current_iso_week, _ = today_local.isocalendar()
    current_week_key = f"{current_iso_year:04d}-W{current_iso_week:02d}"
    current_month_key = f"{today_local.year:04d}-{today_local.month:02d}"
    current_year_key = f"{today_local.year:04d}"

    # -------------------------------------------------------------------------
    # 1. Load all WatchEvents with resolved duration & metadata (DATA_MODEL §7)
    # -------------------------------------------------------------------------
    watch_rows = (
        await session.execute(
            text(
                """
                WITH show_avg_runtime AS (
                    SELECT
                        show_media_id,
                        ROUND(AVG(runtime))::int AS avg_runtime
                    FROM episodes
                    WHERE runtime IS NOT NULL AND runtime > 0
                    GROUP BY show_media_id
                )
                SELECT
                    we.id AS event_id,
                    we.media_id,
                    we.season_number,
                    we.episode_number,
                    we.watched_at,
                    m.kind,
                    m.tmdb_id,
                    m.anilist_id,
                    COALESCE(
                        mv.title,
                        sh.name,
                        ae.title_english,
                        ae.title_romaji,
                        ae.title_native,
                        m.title,
                        'Untitled'
                    ) AS display_title,
                    COALESCE(mv.poster_path, sh.poster_path, ae.cover_image) AS poster_path,
                    COALESCE(
                        EXTRACT(YEAR FROM mv.release_date)::int,
                        EXTRACT(YEAR FROM sh.first_air_date)::int,
                        ae.season_year,
                        m.release_year
                    ) AS release_year,
                    CASE
                        WHEN m.kind = 'movie' THEN COALESCE(mv.runtime, 0)
                        WHEN m.kind = 'tv' THEN COALESCE(ep.runtime, sar.avg_runtime, 0)
                        WHEN m.kind = 'anime' THEN COALESCE(ae.duration_min, 0)
                        ELSE 0
                    END AS duration_min,
                    COALESCE(mv.genres, sh.genres, ae.genres) AS genres,
                    ae.studios AS studios,
                    sh.networks AS networks,
                    CASE
                        WHEN m.kind = 'movie' THEN mv.countries
                        WHEN m.kind = 'tv' THEN sh.origin_country
                        WHEN m.kind = 'anime' AND ae.country_of_origin IS NOT NULL
                            THEN ARRAY[ae.country_of_origin]::text[]
                        ELSE NULL
                    END AS countries,
                    COALESCE(mv.credits, sh.credits) AS credits
                FROM watch_events we
                JOIN media m ON m.id = we.media_id
                LEFT JOIN movies mv ON mv.media_id = m.id
                LEFT JOIN shows sh ON sh.media_id = m.id
                LEFT JOIN episodes ep
                    ON ep.show_media_id = m.id
                   AND ep.season_number = we.season_number
                   AND ep.episode_number = we.episode_number
                LEFT JOIN show_avg_runtime sar ON sar.show_media_id = m.id
                LEFT JOIN anime_entries ae ON ae.media_id = m.id
                WHERE we.user_id = :uid
                ORDER BY we.watched_at ASC NULLS FIRST, we.created_at ASC
                """
            ),
            {"uid": user_id},
        )
    ).mappings().all()

    # -------------------------------------------------------------------------
    # 2. Load User Ratings & External Provider Scores (PRD §9)
    # -------------------------------------------------------------------------
    rating_rows = (
        await session.execute(
            text(
                """
                SELECT
                    r.media_id,
                    r.season_number,
                    r.episode_number,
                    r.rating,
                    m.kind,
                    mv.vote_average AS movie_tmdb_score,
                    sh.vote_average AS show_tmdb_score,
                    ep.vote_average AS ep_tmdb_score,
                    ir_title.rating AS title_imdb_score,
                    ir_ep.rating AS ep_imdb_score,
                    ae.anilist_average_score AS anilist_score,
                    ms.score AS mal_score
                FROM ratings r
                JOIN media m ON m.id = r.media_id
                LEFT JOIN movies mv ON mv.media_id = m.id
                LEFT JOIN shows sh ON sh.media_id = m.id
                LEFT JOIN episodes ep
                    ON ep.show_media_id = m.id
                   AND ep.season_number = r.season_number
                   AND ep.episode_number = r.episode_number
                LEFT JOIN imdb_ratings ir_title
                    ON ir_title.tconst = COALESCE(mv.imdb_id, sh.imdb_id, m.imdb_id)
                LEFT JOIN imdb_episodes ie
                    ON ie.parent_tconst = COALESCE(sh.imdb_id, m.imdb_id)
                   AND ie.season = r.season_number
                   AND ie.episode = r.episode_number
                LEFT JOIN imdb_ratings ir_ep ON ir_ep.tconst = ie.tconst
                LEFT JOIN anime_entries ae ON ae.media_id = m.id
                LEFT JOIN mal_stats ms ON ms.mal_id = COALESCE(ae.mal_id, m.mal_id)
                WHERE r.user_id = :uid
                """
            ),
            {"uid": user_id},
        )
    ).mappings().all()

    title_ratings_by_media: dict[str, int] = {}
    for r_row in rating_rows:
        if r_row["season_number"] is None and r_row["episode_number"] is None:
            title_ratings_by_media[str(r_row["media_id"])] = int(r_row["rating"])

    # -------------------------------------------------------------------------
    # 3. Aggregate Watch Time, Periods, Streaks, Breakdowns & People
    # -------------------------------------------------------------------------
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
    available_years_set: set[int] = {today_local.year}

    genre_acc: dict[str, _BreakdownAccumulator] = defaultdict(_BreakdownAccumulator)
    studio_acc: dict[str, _BreakdownAccumulator] = defaultdict(_BreakdownAccumulator)
    network_acc: dict[str, _BreakdownAccumulator] = defaultdict(_BreakdownAccumulator)
    decade_acc: dict[str, _BreakdownAccumulator] = defaultdict(_BreakdownAccumulator)
    country_acc: dict[str, _BreakdownAccumulator] = defaultdict(_BreakdownAccumulator)

    actor_acc: dict[str, _PersonAccumulator] = defaultdict(_PersonAccumulator)
    director_acc: dict[str, _PersonAccumulator] = defaultdict(_PersonAccumulator)

    # Cache parsed credits per media_id to avoid re-parsing for multi-episode shows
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
            w_utc = (
                watched_at.replace(tzinfo=UTC)
                if watched_at.tzinfo is None
                else watched_at.astimezone(UTC)
            )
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
            available_years_set.add(local_date.year)

        # Breakdowns: genres
        for g in row["genres"] or []:
            g_clean = str(g).strip()
            if g_clean:
                b = genre_acc[g_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        # Breakdowns: studios (Anime)
        for st in row["studios"] or []:
            st_clean = str(st).strip()
            if st_clean:
                b = studio_acc[st_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        # Breakdowns: networks (TV)
        for net in row["networks"] or []:
            net_clean = str(net).strip()
            if net_clean:
                b = network_acc[net_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        # Breakdowns: decade
        rel_year = int(row["release_year"]) if row["release_year"] is not None else None
        decade_label = _format_decade(rel_year)
        if decade_label:
            b = decade_acc[decade_label]
            b.titles.add(mid_str)
            b.event_count += 1
            b.minutes += dur
            if user_title_rating is not None:
                b.ratings[mid_str] = user_title_rating

        # Breakdowns: country
        for c in row["countries"] or []:
            c_clean = str(c).strip().upper()
            if c_clean:
                b = country_acc[c_clean]
                b.titles.add(mid_str)
                b.event_count += 1
                b.minutes += dur
                if user_title_rating is not None:
                    b.ratings[mid_str] = user_title_rating

        # Actors & Directors (Movies / TV)
        if sec in ("movie", "tv") and row["credits"]:
            if mid_str not in parsed_credits_cache:
                parsed_credits_cache[mid_str] = _extract_credits_people_with_ids(row["credits"])
            actors, directors = parsed_credits_cache[mid_str]
            for actor_name, actor_profile, actor_pid in actors:
                pa = actor_acc[actor_name]
                pa.titles.add(mid_str)
                pa.event_count += 1
                pa.minutes += dur
                if pa.profile_path is None and actor_profile is not None:
                    pa.profile_path = actor_profile
                if pa.person_id is None and actor_pid is not None:
                    pa.person_id = actor_pid
            for dir_name, dir_profile, dir_pid in directors:
                pd = director_acc[dir_name]
                pd.titles.add(mid_str)
                pd.event_count += 1
                pd.minutes += dur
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
            hours=_round_hours(section_minutes[sec]),
            event_count=section_events[sec],
            distinct_titles=len(section_titles[sec]),
        )
        for sec in SECTIONS
    ]

    def _build_period_series(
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
        total_hours=_round_hours(total_minutes),
        total_days=round(total_minutes / 1440.0, 2),
        total_events=total_events,
        this_week_minutes=this_week_mins,
        this_month_minutes=this_month_mins,
        this_year_minutes=this_year_mins,
        per_section=per_section_watch_time,
        by_week=_build_period_series(week_buckets, max_items=52),
        by_month=_build_period_series(month_buckets, max_items=36),
        by_year=_build_period_series(year_buckets, max_items=20),
    )

    breakdowns = StatsBreakdowns(
        genres=_finalize_breakdowns(genre_acc, limit=25),
        studios=_finalize_breakdowns(studio_acc, limit=20),
        networks=_finalize_breakdowns(network_acc, limit=20),
        decades=sorted(
            _finalize_breakdowns(decade_acc, limit=20),
            key=lambda d: d.label,
        ),
        countries=_finalize_breakdowns(country_acc, limit=20),
    )

    people_stats = PeopleStats(
        actors=_finalize_people(actor_acc, limit=20),
        directors=_finalize_people(director_acc, limit=20),
    )

    # -------------------------------------------------------------------------
    # 4. Rating Distribution & Provider Comparisons (MAL, AniList, TMDB, IMDb)
    # -------------------------------------------------------------------------
    dist_map: dict[int, dict[str, int]] = {
        score: {"all": 0, "movie": 0, "tv": 0, "anime": 0}
        for score in range(1, 11)
    }
    title_r_count = 0
    season_r_count = 0
    episode_r_count = 0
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

        # Compare user score vs external provider on 1..10 scale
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

    # -------------------------------------------------------------------------
    # 5. Completion & Drop Rates (PRD §9)
    # -------------------------------------------------------------------------
    lib_rows = (
        await session.execute(
            text(
                """
                SELECT m.kind, le.status, COUNT(*)::int AS cnt
                FROM library_entries le
                JOIN media m ON m.id = le.media_id
                WHERE le.user_id = :uid
                GROUP BY m.kind, le.status
                """
            ),
            {"uid": user_id},
        )
    ).mappings().all()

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

    # -------------------------------------------------------------------------
    # 6. Streaks & 365-Day Activity Heatmap (PRD §9)
    # -------------------------------------------------------------------------
    active_dates = set(daily_activity.keys())
    cur_streak, max_streak, max_start, max_end = _compute_streaks(active_dates, today_local)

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

    # -------------------------------------------------------------------------
    # 7. Yearly Recap (PRD §9)
    # -------------------------------------------------------------------------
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
    recap_genres: dict[str, _BreakdownAccumulator] = defaultdict(_BreakdownAccumulator)
    recap_studios: dict[str, _BreakdownAccumulator] = defaultdict(_BreakdownAccumulator)
    recap_networks: dict[str, _BreakdownAccumulator] = defaultdict(_BreakdownAccumulator)
    recap_actors: dict[str, _PersonAccumulator] = defaultdict(_PersonAccumulator)
    recap_directors: dict[str, _PersonAccumulator] = defaultdict(_PersonAccumulator)
    recap_active_dates: set[date] = set()
    recap_titles_map: dict[str, dict[str, Any]] = {}

    for row in watch_rows:
        watched_at = row["watched_at"]
        if watched_at is None:
            continue
        w_utc = (
            watched_at.replace(tzinfo=UTC)
            if watched_at.tzinfo is None
            else watched_at.astimezone(UTC)
        )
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

    _, recap_longest_streak, _, _ = _compute_streaks(recap_active_dates, today_local)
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

    recap_stats = YearlyRecapStats(
        year=target_year,
        available_years=available_years,
        total_minutes=recap_total_mins,
        total_hours=_round_hours(recap_total_mins),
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
                hours=_round_hours(recap_sec_mins[sec]),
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
        top_genres=_finalize_breakdowns(recap_genres, limit=10),
        top_studios=_finalize_breakdowns(recap_studios, limit=10),
        top_networks=_finalize_breakdowns(recap_networks, limit=10),
        top_actors=_finalize_people(recap_actors, limit=10),
        top_directors=_finalize_people(recap_directors, limit=10),
        top_titles=[RecapTopTitleItem(**t) for t in top_recap_titles],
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
    )
