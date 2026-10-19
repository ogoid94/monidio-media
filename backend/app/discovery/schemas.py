"""Pydantic v2 schemas for IMDb Discover, For You recommendations, and dismissals (M5, M6)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.tracking.schemas import LibraryStatus

ImdbSectionLiteral = Literal["movie", "tv"]
RecSectionLiteral = Literal["movie", "tv", "anime"]
ImdbSortField = Literal["wr", "votes", "rating", "year", "title", "runtime"]
SortDirection = Literal["asc", "desc"]

MOVIE_IMDB_TYPES = ("movie", "tvMovie", "short", "tvSpecial")
TV_IMDB_TYPES = ("tvSeries", "tvMiniSeries")


class ImdbDiscoverCardItem(BaseModel):
    """Single item in IMDb Discover results (PRD D-8, D-9, D-10)."""

    tconst: str
    section: ImdbSectionLiteral
    title_type: str
    primary_title: str
    original_title: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    runtime_min: int | None = None
    genres: list[str] = Field(default_factory=list)
    is_adult: bool = False
    rating: float
    votes: int
    wr: float | None = None
    imdb_url: str
    poster_path: str | None = None
    tmdb_id: int | None = None
    in_library: bool = False
    library_status: LibraryStatus | None = None
    is_dismissed: bool = False


class ImdbDiscoverPageResponse(BaseModel):
    """Keyset-paginated IMDb Discover response."""

    items: list[ImdbDiscoverCardItem]
    next_cursor: str | None = None


class ImdbPosterItem(BaseModel):
    """Resolved TMDB poster and mapping metadata for a single IMDb tconst."""

    tconst: str
    tmdb_id: int | None = None
    tmdb_kind: ImdbSectionLiteral | None = None
    poster_path: str | None = None
    is_anime: bool = False


class ImdbPostersResponse(BaseModel):
    """Batch response for /api/v1/imdb/posters."""

    posters: dict[str, ImdbPosterItem]


class ImdbAddToLibraryRequest(BaseModel):
    """Request body for adding an IMDb Discover item to the user's library via TMDB mapping."""

    model_config = ConfigDict(extra="forbid")

    status: LibraryStatus = "plan_to_watch"
    section: ImdbSectionLiteral | None = None


class ForYouItem(BaseModel):
    """Recommended media card returned by GET /api/v1/{section}/for-you (M6)."""

    media_id: uuid.UUID | None = None
    kind: RecSectionLiteral
    tmdb_id: int | None = None
    anilist_id: int | None = None
    title: str
    release_year: int | None = None
    poster_path: str | None = None
    genres: list[str] = Field(default_factory=list)
    is_adult: bool = False
    score: float = 0.0
    tmdb_vote_average: float | None = None
    tmdb_vote_count: int | None = None
    imdb_rating: float | None = None
    imdb_votes: int | None = None
    anilist_average_score: int | None = None
    mal_score: float | None = None
    mal_members: int | None = None
    replaced_from_anilist_id: int | None = None


class ForYouResponse(BaseModel):
    """Response payload for GET /api/v1/{section}/for-you (ARCHITECTURE §8)."""

    section: RecSectionLiteral
    mode: Literal["personal", "starter"]
    degraded: bool = False
    seeds_used: int = 0
    items: list[ForYouItem] = Field(default_factory=list)


class DismissalCreateRequest(BaseModel):
    """Request payload to mark a title as 'Not interested' (D-7, R3)."""

    model_config = ConfigDict(extra="forbid")

    media_id: uuid.UUID | None = None
    kind: RecSectionLiteral | None = None
    tmdb_id: int | None = Field(default=None, gt=0)
    anilist_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_target(self) -> DismissalCreateRequest:
        if self.media_id is not None:
            return self
        if self.kind == "anime" and self.anilist_id is not None:
            return self
        if self.kind in ("movie", "tv") and self.tmdb_id is not None:
            return self
        raise ValueError(
            "Provide either media_id, (kind='anime' and anilist_id), "
            "or (kind in ('movie', 'tv') and tmdb_id)."
        )


class DismissalItemResponse(BaseModel):
    """Hydrated dismissed item for Settings undo view (D-7)."""

    media_id: uuid.UUID
    kind: RecSectionLiteral
    tmdb_id: int | None = None
    anilist_id: int | None = None
    title: str
    release_year: int | None = None
    poster_path: str | None = None
    dismissed_at: datetime


class DismissalsListResponse(BaseModel):
    """List of dismissed items for the current user."""

    items: list[DismissalItemResponse] = Field(default_factory=list)
