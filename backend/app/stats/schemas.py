"""Pydantic v2 response schemas for user statistics and yearly recap (M8, PRD §9)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.catalog.kinds import TitleKind

StatsSectionLiteral = Literal["movie", "tv", "anime"]


class SectionWatchTime(BaseModel):
    """Watch time and play counts for a single media section."""

    section: StatsSectionLiteral
    minutes: int = 0
    hours: float = 0.0
    event_count: int = 0
    distinct_titles: int = 0


class TimePeriodBucket(BaseModel):
    """Aggregated watch time for a week, month, or year bucket."""

    period: str = Field(..., description="ISO period label (e.g. '2026-W42', '2026-10', '2026')")
    movie_minutes: int = 0
    tv_minutes: int = 0
    anime_minutes: int = 0
    total_minutes: int = 0
    event_count: int = 0


class WatchTimeTotals(BaseModel):
    """Overall watch time summary and temporal series (PRD §9, DATA_MODEL §7)."""

    total_minutes: int = 0
    total_hours: float = 0.0
    total_days: float = 0.0
    total_events: int = 0
    this_week_minutes: int = 0
    this_month_minutes: int = 0
    this_year_minutes: int = 0
    per_section: list[SectionWatchTime] = Field(default_factory=list)
    by_week: list[TimePeriodBucket] = Field(default_factory=list)
    by_month: list[TimePeriodBucket] = Field(default_factory=list)
    by_year: list[TimePeriodBucket] = Field(default_factory=list)


class BreakdownItem(BaseModel):
    """Single bucket in a genre, studio, network, decade, or country breakdown."""

    label: str
    title_count: int = 0
    event_count: int = 0
    minutes: int = 0
    hours: float = 0.0
    average_user_rating: float | None = None


class StatsBreakdowns(BaseModel):
    """Categorical breakdowns across watched and tracked media (PRD §9)."""

    genres: list[BreakdownItem] = Field(default_factory=list)
    studios: list[BreakdownItem] = Field(default_factory=list)
    networks: list[BreakdownItem] = Field(default_factory=list)
    decades: list[BreakdownItem] = Field(default_factory=list)
    countries: list[BreakdownItem] = Field(default_factory=list)


class RatingBucketItem(BaseModel):
    """Count of user ratings for a specific 1..10 score."""

    rating: int = Field(..., ge=1, le=10)
    count: int = 0
    movie_count: int = 0
    tv_count: int = 0
    anime_count: int = 0


class ProviderRatingComparison(BaseModel):
    """Comparison of the user's average score against an external rating provider."""

    provider: Literal["mal", "anilist", "tmdb", "imdb"]
    label: str
    shared_count: int = 0
    user_average: float | None = None
    provider_average: float | None = None
    difference: float | None = None


class RatingsStats(BaseModel):
    """User rating distribution (1..10) and external provider comparisons (PRD §9)."""

    total_ratings: int = 0
    title_ratings_count: int = 0
    season_ratings_count: int = 0
    episode_ratings_count: int = 0
    overall_average: float | None = None
    distribution: list[RatingBucketItem] = Field(default_factory=list)
    provider_comparisons: list[ProviderRatingComparison] = Field(default_factory=list)


class SectionCompletionItem(BaseModel):
    """Status counts, completion rate, and drop rate for a section or overall library."""

    scope: Literal["all", "movie", "tv", "anime"]
    watching: int = 0
    completed: int = 0
    plan_to_watch: int = 0
    dropped: int = 0
    total: int = 0
    completion_rate: float = 0.0
    drop_rate: float = 0.0


class HeatmapDayItem(BaseModel):
    """Single day entry in the user's activity heatmap."""

    date: date
    event_count: int = 0
    minutes: int = 0


class StreakAndHeatmapStats(BaseModel):
    """Daily watch streaks and 365-day activity heatmap in user timezone (PRD §9)."""

    current_streak_days: int = 0
    longest_streak_days: int = 0
    longest_streak_start: date | None = None
    longest_streak_end: date | None = None
    total_active_days: int = 0
    heatmap: list[HeatmapDayItem] = Field(default_factory=list)


class PersonStatItem(BaseModel):
    """Most-watched actor or director from Movies and TV shows (PRD §9)."""

    person_id: int | None = None
    name: str
    title_count: int = 0
    event_count: int = 0
    minutes: int = 0
    hours: float = 0.0
    profile_path: str | None = None


class PeopleStats(BaseModel):
    """Most-watched actors and directors across Movies and TV (PRD §9)."""

    actors: list[PersonStatItem] = Field(default_factory=list)
    directors: list[PersonStatItem] = Field(default_factory=list)


class RecapTopTitleItem(BaseModel):
    """Highlighted title in the user's yearly recap."""

    media_id: str
    kind: StatsSectionLiteral
    tmdb_id: int | None = None
    anilist_id: int | None = None
    title: str
    poster_path: str | None = None
    user_rating: int | None = None
    minutes_watched: int = 0
    event_count: int = 0


class YearlyRecapStats(BaseModel):
    """Annual summary for a selected calendar year in the user's timezone (PRD §9)."""

    year: int
    available_years: list[int] = Field(default_factory=list)
    total_minutes: int = 0
    total_hours: float = 0.0
    total_events: int = 0
    distinct_titles: int = 0
    movies_watched: int = 0
    tv_episodes_watched: int = 0
    anime_episodes_watched: int = 0
    active_days: int = 0
    longest_streak_days: int = 0
    average_rating: float | None = None
    per_section: list[SectionWatchTime] = Field(default_factory=list)
    by_month: list[TimePeriodBucket] = Field(default_factory=list)
    top_genres: list[BreakdownItem] = Field(default_factory=list)
    top_studios: list[BreakdownItem] = Field(default_factory=list)
    top_networks: list[BreakdownItem] = Field(default_factory=list)
    top_actors: list[PersonStatItem] = Field(default_factory=list)
    top_directors: list[PersonStatItem] = Field(default_factory=list)
    top_titles: list[RecapTopTitleItem] = Field(default_factory=list)


class PeriodActivitySummary(BaseModel):
    """Activity counts and watch duration for a summary period (This Month or All Time)."""

    minutes: int = 0
    hours: float = 0.0
    plays: int = 0
    movies: int = 0
    shows: int = 0
    anime: int = 0
    episodes: int = 0
    ratings: int = 0


class ActivitySummaryStats(BaseModel):
    """This Month and All Time activity summary panels (PRD §9)."""

    this_month: PeriodActivitySummary
    all_time: PeriodActivitySummary


class ScreenTimeDayBucket(BaseModel):
    """Single day bucket for the Screen Time daily breakdown."""

    date: date
    weekday: str
    minutes: int = 0
    event_count: int = 0


class ScreenTimeHourBucket(BaseModel):
    """Single hour-of-day bucket (0..23) for Screen Time peak hours."""

    hour: int = Field(..., ge=0, le=23)
    minutes: int = 0
    event_count: int = 0


class ScreenTimePeriodStats(BaseModel):
    """Screen Time metrics and period-over-period comparisons for a rolling window."""

    days: int
    start_date: date
    end_date: date
    total_minutes: int = 0
    previous_total_minutes: int = 0
    total_change_pct: float | None = None
    daily_average_minutes: float = 0.0
    previous_daily_average_minutes: float = 0.0
    daily_average_change_pct: float | None = None
    waking_hours_pct: float = 0.0
    previous_waking_hours_pct: float = 0.0
    waking_hours_change_pct: float = 0.0
    peak_hour_start: int | None = None
    peak_hour_end: int | None = None
    daily_breakdown: list[ScreenTimeDayBucket] = Field(default_factory=list)
    hourly_breakdown: list[ScreenTimeHourBucket] = Field(default_factory=list)


class ScreenTimeStats(BaseModel):
    """Rolling 7-day and 30-day Screen Time analytics (PRD §9)."""

    last_7_days: ScreenTimePeriodStats
    last_30_days: ScreenTimePeriodStats


class YearCount(BaseModel):
    """History entries of one calendar year in the user's timezone."""

    year: int
    count: int


class TitleSectionStats(BaseModel):
    """Statistics of books, board games or video games (S-14)."""

    section: TitleKind
    #: Titles in the library
    titles: int = 0
    #: Titles marked Read, Played or Completed
    finished: int = 0
    #: Finished reads, plays or playthroughs, including undated ones
    events: int = 0
    events_this_year: int = 0
    by_year: list[YearCount] = Field(default_factory=list)
    average_rating: float | None = None
    #: Video games only
    hours_played: float | None = None


class StatsResponse(BaseModel):
    """Complete payload for GET /api/v1/stats (M8, PRD §9)."""

    timezone: str
    watch_time: WatchTimeTotals
    breakdowns: StatsBreakdowns
    ratings: RatingsStats
    completion: list[SectionCompletionItem] = Field(default_factory=list)
    streaks: StreakAndHeatmapStats
    people: PeopleStats
    recap: YearlyRecapStats
    activity_summary: ActivitySummaryStats
    screen_time: ScreenTimeStats
    title_sections: list[TitleSectionStats] = Field(default_factory=list)
