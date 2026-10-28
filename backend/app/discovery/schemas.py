"""Pydantic v2 schemas for IMDb Discover (M5)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.tracking.schemas import LibraryStatus

ImdbSectionLiteral = Literal["movie", "tv"]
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
    tmdb_vote_average: float | None = None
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
    tmdb_vote_average: float | None = None


class ImdbPostersResponse(BaseModel):
    """Batch response for /api/v1/imdb/posters."""

    posters: dict[str, ImdbPosterItem]


class ImdbAddToLibraryRequest(BaseModel):
    """Request body for adding an IMDb Discover item to the user's library via TMDB mapping."""

    model_config = ConfigDict(extra="forbid")

    status: LibraryStatus = "plan_to_watch"
    section: ImdbSectionLiteral | None = None



