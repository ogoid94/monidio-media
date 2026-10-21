"""Pydantic v2 schemas for the Anime catalog and Season-First AniBridge comparison."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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


class AnimeCardItem(BaseModel):
    """Card representation of an anime entry in catalog/trending lists."""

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
    mal_score: float | None = None
    mal_members: int | None = None
    anilist_url: str
    mal_url: str | None = None
    in_library: bool = False
    library_status: str | None = None


class AnimeCatalogResponse(BaseModel):
    """Keyset-paginated response for anime catalog and trending endpoints."""

    items: list[AnimeCardItem]
    next_cursor: str | None = None
    season: str | None = None
    season_year: int | None = None


class AnimeTagItem(BaseModel):
    """Tag entry attached to an anime detail response."""

    model_config = ConfigDict(from_attributes=True)

    tag: str
    category: str | None = None
    rank: int | None = None
    is_spoiler: bool = False


class RelatedAnimeItem(BaseModel):
    """Related anime entry linked via anime_relations."""

    model_config = ConfigDict(from_attributes=True)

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
    anilist_average_score: int | None = None
    mal_score: float | None = None
    is_adult: bool = False


class AnimeDetailResponse(AnimeCardItem):
    """Full anime entry detail representation."""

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
    similar: list[AnimeCardItem] = Field(default_factory=list)
    trailer_url: str | None = None


# ---------------------------------------------------------------------------
# AniBridge Season-First Comparison Schemas
# ---------------------------------------------------------------------------
class EpisodeRangeSpan(BaseModel):
    """Inclusive 1-based episode span (`end=None` indicates open-ended range)."""

    start: int
    end: int | None = None


class MappedEpisodeRef(BaseModel):
    """Canonical AniList episode reference (or TMDB season/episode coordinate fallback)."""

    anilist_id: int
    season_number: int | None = None
    episode_number: int
    media_id: uuid.UUID | None = None
    display_title: str | None = None


class TmdbEpisodeComparisonItem(BaseModel):
    """Single TMDB episode with community ratings and mapped AniList episode refs."""

    season_number: int | None = None
    episode_number: int
    name: str
    overview: str | None = None
    air_date: str | None = None
    runtime: int | None = None
    still_path: str | None = None
    vote_average: float | None = None
    tmdb_vote_average: float | None = None
    imdb_rating: float | None = None
    imdb_votes: int | None = None
    is_mapped: bool = False
    is_conflicting: bool = False
    fallback_media_id: uuid.UUID | None = None
    mapped_anilist_episodes: list[MappedEpisodeRef] = Field(default_factory=list)


class TmdbSeasonComparisonItem(BaseModel):
    """TMDB season summary and episode list for comparison."""

    tmdb_id: int
    season_number: int
    scope: str
    name: str
    air_date: str | None = None
    episode_count: int = 0
    poster_path: str | None = None
    tmdb_score: float | None = None
    imdb_score: float | None = None
    mapping_status: MappingCompletenessStatus = "unmapped"
    mapped_episode_count: int = 0
    unmapped_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    episodes: list[TmdbEpisodeComparisonItem] = Field(default_factory=list)


class TmdbShowComparisonItem(BaseModel):
    """TMDB show item with all seasons for comparison."""

    tmdb_id: int
    name: str
    poster_path: str | None = None
    first_air_date: str | None = None
    tmdb_url: str
    seasons: list[TmdbSeasonComparisonItem] = Field(default_factory=list)


class NormalizedMappingRule(BaseModel):
    """Consolidated episode range mapping between an AniList entry and a TMDB season."""

    anilist_id: int
    tmdb_id: int
    season_number: int
    season_scope: str
    direction: Literal["anilist_to_tmdb", "tmdb_to_anilist", "bidirectional"]
    source_range_raw: str
    target_range_raw: str
    anilist_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    tmdb_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    ratio: int | None = None
    ratio_label: str = "1:1"
    is_open_ended: bool = False
    is_non_contiguous: bool = False


class AnimeComparisonEntryItem(BaseModel):
    """AniList entry with MAL scores and normalized mapping rules."""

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
    relation_type: str = "MAPPED"
    is_focal: bool = False
    mapping_status: MappingCompletenessStatus = "unmapped"
    mapped_rules: list[NormalizedMappingRule] = Field(default_factory=list)
    unmapped_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)


class AlignmentTmdbBlock(BaseModel):
    """TMDB block in a comparison alignment row."""

    tmdb_id: int
    season_number: int
    season_scope: str
    season_name: str
    episode_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    episode_numbers: list[int] = Field(default_factory=list)
    episode_count: int = 0
    is_mapped: bool = True


class AlignmentAnimeBlock(BaseModel):
    """AniList block in a comparison alignment row."""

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
    """Contiguous alignment slice between TMDB and AniList."""

    row_id: str
    kind: Literal["mapped", "unmapped_tmdb", "unmapped_anime", "conflict"]
    tmdb_block: AlignmentTmdbBlock | None = None
    anime_blocks: list[AlignmentAnimeBlock] = Field(default_factory=list)
    ratio_label: str = "1:1"
    is_conflicting: bool = False
    conflict_reason: str | None = None


class DatasetStatusInfo(BaseModel):
    """Operational state of the local AniBridge dataset."""

    state: Literal["ready", "degraded", "unavailable"]
    schema_version: str | None = None
    dataset_version: str | None = None
    last_updated_at: datetime | None = None
    last_refresh_status: str | None = None
    last_refresh_error: str | None = None


class ComparisonShowMetadata(BaseModel):
    """Show-level TMDB and IMDb metadata for the anime detail hero badges."""

    tmdb_id: int
    name: str
    poster_path: str | None = None
    backdrop_path: str | None = None
    first_air_date: str | None = None
    tmdb_url: str
    tmdb_vote_average: float | None = None
    tmdb_vote_count: int | None = None
    imdb_id: str | None = None
    imdb_rating: float | None = None
    imdb_votes: int | None = None
    imdb_url: str | None = None
    trailer_url: str | None = None


class ComparisonSeasonPartItem(BaseModel):
    """Single anime part/cour mapped within a TMDB season or Season 0 drawer."""

    anilist_id: int
    media_id: uuid.UUID | None = None
    part_label: str
    display_title: str = ""
    tmdb_episode_spans: list[EpisodeRangeSpan] = Field(default_factory=list)
    anilist_episode_spans: list[EpisodeRangeSpan] = Field(default_factory=list)
    episode_count: int = 0
    episodes_watched: int = 0
    library_status: str | None = None
    mal_score: float | None = None
    anilist_score: int | None = None
    mal_url: str | None = None
    anilist_url: str | None = None
    is_focal: bool = False
    is_conflicting: bool = False


class ComparisonMainSeasonItem(BaseModel):
    """Cohesive parent row for a main TMDB TV season (S1..Sn)."""

    season_number: int
    scope: str
    name: str
    poster_path: str | None = None
    air_date: str | None = None
    episode_count: int = 0
    episodes_watched: int = 0
    tmdb_score: float | None = None
    imdb_score: float | None = None
    mal_score: float | None = None
    anilist_score: int | None = None
    is_multi_part: bool = False
    is_conflicting: bool = False
    status_note: str | None = None
    unmapped_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    parts: list[ComparisonSeasonPartItem] = Field(default_factory=list)
    episodes: list[TmdbEpisodeComparisonItem] = Field(default_factory=list)


ComparisonSeasonItem = ComparisonMainSeasonItem


class ComparisonSpecialsSeason(BaseModel):
    """Consolidated Season 0 (Specials & OVAs) collapsible drawer payload."""

    season_number: int = 0
    scope: str = "s0"
    name: str = "Specials & OVAs (Season 0)"
    poster_path: str | None = None
    total_episodes: int = 0
    mapped_anime_count: int = 0
    auto_expand: bool = False
    unmapped_ranges: list[EpisodeRangeSpan] = Field(default_factory=list)
    parts: list[ComparisonSeasonPartItem] = Field(default_factory=list)
    episodes: list[TmdbEpisodeComparisonItem] = Field(default_factory=list)


class OtherRelatedAnimeEntry(BaseModel):
    """Related anime entry not already represented in main_seasons or specials_season."""

    anilist_id: int
    media_id: uuid.UUID | None = None
    display_title: str
    format: str | None = None
    season_year: int | None = None
    start_date: str | None = None
    episodes: int | None = None
    cover_image: str | None = None
    mal_score: float | None = None
    anilist_score: int | None = None
    relation_type: str
    is_current: bool = False


class AnimeFranchisePartItem(BaseModel):
    """Single entry in a chronological Anime Franchise Collection grid."""

    anilist_id: int
    media_id: uuid.UUID | None = None
    display_title: str
    format: str | None = None
    season_year: int | None = None
    start_date: str | None = None
    episodes: int | None = None
    episodes_watched: int = 0
    library_status: str | None = None
    cover_image: str | None = None
    mal_score: float | None = None
    anilist_score: int | None = None
    relation_type: str = "RELATED"
    is_current: bool = False


FranchisePartItem = AnimeFranchisePartItem


class AnimeFranchiseCollection(BaseModel):
    """Connected anime franchise collection (Main Series, Movies, OVAs, Spin-offs)."""

    name: str
    parts: list[AnimeFranchisePartItem] = Field(default_factory=list)


class AnimeTmdbComparisonResponse(BaseModel):
    """Full response for /api/v1/anime/{anilist_id}/tmdb-comparison."""

    focal_anilist_id: int
    focal_format: str | None = None
    is_standalone_movie: bool = False
    selected_tmdb_id: int | None = None
    candidate_tmdb_ids: list[int] = Field(default_factory=list)
    has_conflicting_tmdb_shows: bool = False
    show_metadata: ComparisonShowMetadata | None = None
    dataset_status: DatasetStatusInfo
    main_seasons: list[ComparisonMainSeasonItem] = Field(default_factory=list)
    specials_season: ComparisonSpecialsSeason | None = None
    other_related_entries: list[OtherRelatedAnimeEntry] = Field(default_factory=list)
    franchise_collection: AnimeFranchiseCollection | None = None
    tmdb_shows: list[TmdbShowComparisonItem] = Field(default_factory=list)
    anime_entries: list[AnimeComparisonEntryItem] = Field(default_factory=list)
    alignment_rows: list[ComparisonAlignmentRow] = Field(default_factory=list)
