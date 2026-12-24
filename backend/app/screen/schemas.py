"""Pydantic v2 schemas for Movies, TV Shows, Seasons, Episodes, and Admin Overrides."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ScreenCardItem(BaseModel):
    """Finalized Movie or TV card item after server-side anime segregation and IMDb enrichment."""

    kind: Literal["movie", "tv"]
    tmdb_id: int
    imdb_id: str | None = None
    title: str
    release_year: int | None = None
    release_date: str | None = None
    is_unreleased: bool = False
    overview: str | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    genres: list[str] = Field(default_factory=list)
    tmdb_vote_average: float | None = None
    tmdb_vote_count: int | None = None
    imdb_rating: float | None = None
    imdb_votes: int | None = None
    in_library: bool = False
    library_status: str | None = None


class ScreenPageResponse(BaseModel):
    """Server-assembled page of up to 20 non-anime Movies or TV Shows."""

    items: list[ScreenCardItem]
    next_cursor: str | None = None


class ScreenRecommendationItem(ScreenCardItem):
    """Recommended Movie or TV card with a short human-readable reason."""

    reason: str


class ScreenRecommendationsResponse(BaseModel):
    """Response for GET /api/v1/movies/for-you and GET /api/v1/tv/for-you."""

    items: list[ScreenRecommendationItem] = Field(default_factory=list)
    insufficient_history: bool = False
    min_required: int = 3
    current_count: int = 0


class CastMemberItem(BaseModel):
    """Cast member summary."""

    id: int | None = None
    name: str
    character: str | None = None
    profile_path: str | None = None


class CrewMemberItem(BaseModel):
    """Director or key crew member summary."""

    id: int | None = None
    name: str
    job: str | None = None


class ProductionCompanyItem(BaseModel):
    """Production company summary with logo."""

    id: int | None = None
    name: str
    logo_path: str | None = None
    origin_country: str | None = None


class CollectionMovieItem(BaseModel):
    """Summary of a movie belonging to a collection/franchise."""

    tmdb_id: int
    title: str
    release_date: str | None = None
    release_year: int | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    overview: str | None = None
    tmdb_vote_average: float | None = None
    imdb_rating: float | None = None


class MovieCollectionItem(BaseModel):
    """Movie collection/franchise details and member movies."""

    id: int
    name: str
    overview: str | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    parts: list[CollectionMovieItem] = Field(default_factory=list)


class ExternalRatingItem(BaseModel):
    """Normalized external rating badge sourced from MDBList."""

    source: str
    label: str
    value: float
    votes: int | None = None
    url: str | None = None


class WatchProviderItem(BaseModel):
    """One service that offers a title."""

    id: int
    name: str
    logo_path: str | None = None


class WatchProvidersResponse(BaseModel):
    """Where to watch a title in one country (T-17)."""

    region: str
    link: str | None = None
    stream: list[WatchProviderItem] = Field(default_factory=list)
    free: list[WatchProviderItem] = Field(default_factory=list)
    rent_or_buy: list[WatchProviderItem] = Field(default_factory=list)


class MovieDetailResponse(BaseModel):
    """Full Movie detail response combining TMDB and IMDb community ratings (T-13)."""

    kind: Literal["movie"] = "movie"
    media_id: UUID
    tmdb_id: int
    imdb_id: str | None = None
    title: str
    original_title: str | None = None
    tagline: str | None = None
    status: str | None = None
    original_language: str | None = None
    overview: str | None = None
    release_date: str | None = None
    release_year: int | None = None
    runtime: int | None = None
    budget: int | None = None
    revenue: int | None = None
    homepage: str | None = None
    genres: list[str] = Field(default_factory=list)
    countries: list[str] = Field(default_factory=list)
    production_companies: list[ProductionCompanyItem] = Field(default_factory=list)
    production_countries: list[str] = Field(default_factory=list)
    spoken_languages: list[str] = Field(default_factory=list)
    has_after_credits: bool = False
    has_during_credits: bool = False
    collection: MovieCollectionItem | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    tmdb_vote_average: float | None = None
    tmdb_vote_count: int | None = None
    imdb_rating: float | None = None
    imdb_votes: int | None = None
    tmdb_url: str
    imdb_url: str | None = None
    external_ratings: list[ExternalRatingItem] = Field(default_factory=list)
    trailer_url: str | None = None
    cast: list[CastMemberItem] = Field(default_factory=list)
    directors: list[CrewMemberItem] = Field(default_factory=list)
    similar: list[ScreenCardItem] = Field(default_factory=list)


class SeasonSummaryItem(BaseModel):
    """Season summary item on a TV Show detail page."""

    season_number: int
    name: str
    air_date: str | None = None
    episode_count: int = 0
    poster_path: str | None = None
    tmdb_vote_average: float | None = None
    imdb_rating: float | None = None


class EpisodeItem(BaseModel):
    """TV Episode item with both TMDB and IMDb rating & votes (T-13)."""

    season_number: int
    episode_number: int
    name: str
    air_date: str | None = None
    runtime: int | None = None
    overview: str | None = None
    still_path: str | None = None
    tmdb_vote_average: float | None = None
    imdb_tconst: str | None = None
    imdb_rating: float | None = None
    imdb_votes: int | None = None


class ShowDetailResponse(BaseModel):
    """Full TV Show detail response combining TMDB and IMDb ratings."""

    kind: Literal["tv"] = "tv"
    media_id: UUID
    tmdb_id: int
    imdb_id: str | None = None
    tvdb_id: int | None = None
    name: str
    original_name: str | None = None
    tagline: str | None = None
    type: str | None = None
    original_language: str | None = None
    origin_country: list[str] = Field(default_factory=list)
    overview: str | None = None
    first_air_date: str | None = None
    last_air_date: str | None = None
    release_year: int | None = None
    status: str | None = None
    number_of_seasons: int | None = None
    number_of_episodes: int | None = None
    episode_run_time: list[int] = Field(default_factory=list)
    homepage: str | None = None
    networks: list[str] = Field(default_factory=list)
    genres: list[str] = Field(default_factory=list)
    production_companies: list[ProductionCompanyItem] = Field(default_factory=list)
    production_countries: list[str] = Field(default_factory=list)
    spoken_languages: list[str] = Field(default_factory=list)
    poster_path: str | None = None
    backdrop_path: str | None = None
    tmdb_vote_average: float | None = None
    tmdb_vote_count: int | None = None
    imdb_rating: float | None = None
    imdb_votes: int | None = None
    next_episode_air_date: str | None = None
    tmdb_url: str
    imdb_url: str | None = None
    external_ratings: list[ExternalRatingItem] = Field(default_factory=list)
    trailer_url: str | None = None
    seasons: list[SeasonSummaryItem] = Field(default_factory=list)
    cast: list[CastMemberItem] = Field(default_factory=list)
    creators: list[CrewMemberItem] = Field(default_factory=list)
    similar: list[ScreenCardItem] = Field(default_factory=list)


class ActorCreditItem(BaseModel):
    """Movie or TV credit for a person/actor."""

    kind: Literal["movie", "tv"]
    tmdb_id: int
    imdb_id: str | None = None
    title: str
    character: str | None = None
    release_year: int | None = None
    release_date: str | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    genres: list[str] = Field(default_factory=list)
    episode_count: int | None = None
    popularity: float = 0.0
    tmdb_vote_average: float | None = None
    tmdb_vote_count: int | None = None
    imdb_rating: float | None = None
    imdb_votes: int | None = None
    in_library: bool = False
    library_status: str | None = None


class PersonDetailResponse(BaseModel):
    """Actor / person biography, metadata, and starred media credits."""

    id: int
    name: str
    biography: str | None = None
    birthday: str | None = None
    deathday: str | None = None
    place_of_birth: str | None = None
    known_for_department: str | None = None
    profile_path: str | None = None
    also_known_as: list[str] = Field(default_factory=list)
    imdb_id: str | None = None
    tmdb_url: str
    imdb_url: str | None = None
    credits: list[ActorCreditItem] = Field(default_factory=list)


class SeasonDetailResponse(BaseModel):
    """TV Season detail response with episode-level TMDB and IMDb ratings."""

    media_id: UUID
    tmdb_id: int
    show_name: str
    imdb_id: str | None = None
    season_number: int
    name: str
    air_date: str | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    overview: str | None = None
    episodes: list[EpisodeItem] = Field(default_factory=list)


class TmdbOverrideCreate(BaseModel):
    """Request schema to create or update a TMDB anime override (AN-SEG-3)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["movie", "tv"]
    tmdb_id: int = Field(gt=0)
    action: Literal["force_show", "force_hide"]
    note: str | None = None


class TmdbOverrideItem(BaseModel):
    """Response item for a TMDB anime override."""

    model_config = ConfigDict(from_attributes=True)

    kind: Literal["movie", "tv"]
    tmdb_id: int
    action: Literal["force_show", "force_hide"]
    note: str | None = None
    updated_at: datetime


class TmdbOverridesResponse(BaseModel):
    """List of TMDB anime overrides."""

    items: list[TmdbOverrideItem]


ImdbSectionLiteral = Literal["movie", "tv"]


class ImdbPosterItem(BaseModel):
    """Resolved TMDB poster and mapping metadata for a single IMDb tconst."""

    tconst: str
    tmdb_id: int | None = None
    tmdb_kind: ImdbSectionLiteral | None = None
    poster_path: str | None = None
    is_anime: bool = False
    tmdb_vote_average: float | None = None


class ImdbPostersResponse(BaseModel):
    """Batch response for /api/v1/imdb/posters."""

    posters: dict[str, ImdbPosterItem]

