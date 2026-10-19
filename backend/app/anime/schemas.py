"""Pydantic schemas for anime catalog and detail endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AnimeTagItem(BaseModel):
    """Tag metadata attached to an anime entry."""

    model_config = ConfigDict(from_attributes=True)

    tag: str
    category: str | None = None
    rank: int | None = None
    is_spoiler: bool = False


class RelatedAnimeItem(BaseModel):
    """Related anime entry link representation (T-3)."""

    anilist_id: int
    relation_type: str
    media_id: uuid.UUID | None = None
    display_title: str | None = None
    title_english: str | None = None
    title_romaji: str | None = None
    format: str | None = None
    status: str | None = None
    season_year: int | None = None
    cover_image: str | None = None
    is_adult: bool = False


class AnimeCardItem(BaseModel):
    """Summary card representation of an anime entry from anime_view."""

    media_id: uuid.UUID
    anilist_id: int
    mal_id: int | None = None
    display_title: str
    title_english: str | None = None
    title_romaji: str | None = None
    format: str | None = None
    status: str | None = None
    season: str | None = None
    season_year: int | None = None
    episodes: int | None = None
    genres: list[str] = Field(default_factory=list)
    studios: list[str] = Field(default_factory=list)
    cover_image: str | None = None
    cover_color: str | None = None
    is_adult: bool = False
    anilist_average_score: int | None = None
    anilist_popularity: int | None = None
    anilist_url: str
    mal_score: float | None = None
    mal_members: int | None = None
    mal_url: str | None = None
    in_library: bool = False
    library_status: str | None = None


class AnimeCatalogResponse(BaseModel):
    """Keyset-paginated anime catalog or trending response."""

    items: list[AnimeCardItem]
    next_cursor: str | None = None
    season: str | None = None
    season_year: int | None = None


class AnimeDetailResponse(AnimeCardItem):
    """Full standalone anime entry detail representation."""

    title_native: str | None = None
    synonyms: list[str] = Field(default_factory=list)
    source: str | None = None
    country_of_origin: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    duration_min: int | None = None
    synopsis: str | None = None
    banner_image: str | None = None
    next_airing_episode: int | None = None
    next_airing_at: datetime | None = None
    tags: list[AnimeTagItem] = Field(default_factory=list)
    relations: list[RelatedAnimeItem] = Field(default_factory=list)


AnimeSortField = Literal[
    "popularity",
    "anilist_score",
    "mal_score",
    "mal_members",
    "season_year",
    "title",
]

SortDirection = Literal["asc", "desc"]

MappingCompletenessStatus = Literal["complete", "partial", "unmapped", "conflicting"]
DatasetAvailabilityState = Literal["ready", "degraded", "unavailable"]


class EpisodeRangeSpan(BaseModel):
    """Normalized 1-based inclusive episode range (`end=None` when open-ended)."""

    start: int = Field(..., ge=1)
    end: int | None = Field(default=None, ge=1)


class NormalizedMappingRule(BaseModel):
    """Normalized representation of a cross-provider episode mapping rule."""

    anilist_id: int
    tmdb_id: int
    season_number: int
    season_scope: str
    direction: Literal["anilist_to_tmdb", "tmdb_to_anilist", "bidirectional"]
    source_range_raw: str = ""
    target_range_raw: str = ""
    anilist_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    tmdb_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    ratio: int | None = None
    ratio_label: str = "1:1"
    is_open_ended: bool = False
    is_non_contiguous: bool = False


class TmdbEpisodeComparisonItem(BaseModel):
    """Single TMDB episode inside a season with mapped AniList episode coordinates."""

    episode_number: int
    name: str
    air_date: str | None = None
    runtime: int | None = None
    vote_average: float | None = None
    is_mapped: bool = False
    is_conflicting: bool = False
    mapped_anilist_episodes: list[dict[str, int]] = Field(default_factory=list)


class TmdbSeasonComparisonItem(BaseModel):
    """TMDB season in Main View with episode coverage and unmapped ranges."""

    tmdb_id: int
    season_number: int
    scope: str
    name: str
    air_date: str | None = None
    episode_count: int = 0
    poster_path: str | None = None
    mapping_status: MappingCompletenessStatus = "unmapped"
    mapped_episode_count: int = 0
    unmapped_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    episodes: list[TmdbEpisodeComparisonItem] = Field(default_factory=list)


class TmdbShowComparisonItem(BaseModel):
    """Resolved TMDB show and its season structure for Main View."""

    tmdb_id: int
    name: str
    poster_path: str | None = None
    first_air_date: str | None = None
    tmdb_url: str
    seasons: list[TmdbSeasonComparisonItem] = Field(default_factory=list)


class AnimeComparisonEntryItem(BaseModel):
    """Related or focal AniList entry in Anime View with retained MAL associations."""

    media_id: uuid.UUID | None = None
    anilist_id: int
    mal_id: int | None = None
    display_title: str
    title_english: str | None = None
    title_romaji: str | None = None
    format: str | None = None
    status: str | None = None
    season: str | None = None
    season_year: int | None = None
    episodes: int | None = None
    cover_image: str | None = None
    anilist_average_score: int | None = None
    anilist_url: str
    mal_score: float | None = None
    mal_members: int | None = None
    mal_url: str | None = None
    relation_type: str | None = None
    is_focal: bool = False
    mapping_status: MappingCompletenessStatus = "unmapped"
    mapped_rules: list[NormalizedMappingRule] = Field(default_factory=list)
    unmapped_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)


class AlignmentTmdbBlock(BaseModel):
    """Left-hand (Main View) cell in a comparison alignment row."""

    tmdb_id: int
    season_number: int
    season_scope: str
    season_name: str
    episode_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    episode_numbers: list[int] = Field(default_factory=list)
    episode_count: int = 0
    is_mapped: bool = True


class AlignmentAnimeBlock(BaseModel):
    """Right-hand (Anime View) cell in a comparison alignment row."""

    anilist_id: int
    media_id: uuid.UUID | None = None
    display_title: str
    format: str | None = None
    episodes_total: int | None = None
    cover_image: str | None = None
    anilist_score: int | None = None
    mal_id: int | None = None
    mal_score: float | None = None
    mal_url: str | None = None
    anilist_url: str
    is_focal: bool = False
    mapping_status: MappingCompletenessStatus = "complete"
    episode_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    episode_numbers: list[int] = Field(default_factory=list)
    episode_count: int = 0
    ratio: int | None = None
    ratio_label: str = "1:1"


class ComparisonAlignmentRow(BaseModel):
    """Aligned row pairing TMDB season episode spans with AniList entry episode spans."""

    row_id: str
    kind: Literal["mapped", "unmapped_tmdb", "unmapped_anime", "conflict"]
    tmdb_block: AlignmentTmdbBlock | None = None
    anime_blocks: list[AlignmentAnimeBlock] = Field(default_factory=list)
    ratio_label: str = "1:1"
    is_conflicting: bool = False
    conflict_reason: str | None = None


class DatasetStatusInfo(BaseModel):
    """Operational state of the AniBridge dataset."""

    state: DatasetAvailabilityState
    schema_version: str | None = None
    dataset_version: str | None = None
    last_updated_at: datetime | None = None
    last_refresh_status: str | None = None
    last_refresh_error: str | None = None


class AnimeTmdbComparisonResponse(BaseModel):
    """Stable normalized API response for the Anime component comparison view."""

    focal_anilist_id: int
    selected_tmdb_id: int | None = None
    candidate_tmdb_ids: list[int] = Field(default_factory=list)
    has_conflicting_tmdb_shows: bool = False
    dataset_status: DatasetStatusInfo
    tmdb_shows: list[TmdbShowComparisonItem] = Field(default_factory=list)
    anime_entries: list[AnimeComparisonEntryItem] = Field(default_factory=list)
    alignment_rows: list[ComparisonAlignmentRow] = Field(default_factory=list)
