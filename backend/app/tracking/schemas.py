"""Pydantic v2 schemas for library entries, watch events, ratings, and lists."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.catalog.kinds import MediaKind

LibraryStatus = Literal["watching", "completed", "plan_to_watch", "dropped"]
Ownership = Literal["none", "owned", "wishlist"]
LibrarySortBy = Literal[
    "updated_at",
    "last_watched",
    "created_at",
    "rating",
    "title",
    "release_year",
]
SortDir = Literal["asc", "desc"]


def _plausible_date(value: datetime) -> datetime:
    # A half-typed year ("0002") would otherwise be saved; year 1 even breaks the statistics
    if not 1900 <= value.year <= 2100:
        raise ValueError("Enter a date between 1900 and 2100.")
    return value


WatchDate = Annotated[datetime, AfterValidator(_plausible_date)]


class EpisodePosition(BaseModel):
    """Next-episode coordinate for TV or Anime progress."""

    season_number: int | None = None
    episode_number: int


class LibraryEntryUpsertRequest(BaseModel):
    """Create or update a library entry by media_id."""

    model_config = ConfigDict(extra="forbid")

    media_id: uuid.UUID
    status: LibraryStatus | None = None
    is_followed: bool | None = None
    notes: str | None = Field(default=None, max_length=10000)
    # Video games only (S-6)
    hours_played: Decimal | None = Field(
        default=None, ge=0, le=99_999, max_digits=7, decimal_places=1
    )
    platform: str | None = Field(default=None, max_length=60)
    # Books, board games and video games only (S-18)
    ownership: Ownership | None = None


class LibraryEntryResponse(BaseModel):
    """Hydrated library entry returned to the client."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    media_id: uuid.UUID
    kind: MediaKind
    tmdb_id: int | None = None
    anilist_id: int | None = None
    external_id: str | None = None
    title: str
    release_year: int | None = None
    poster_path: str | None = None
    #: Wide picture: the TMDB backdrop or AniList banner. Other kinds have none.
    backdrop_path: str | None = None
    is_adult: bool = False
    status: LibraryStatus
    is_followed: bool
    notes: str | None = None
    title_rating: int | None = None
    episodes_watched: int = 0
    total_episodes: int | None = None
    next_episode: EpisodePosition | None = None
    #: History entries of the whole title: watches, finished reads, plays or playthroughs
    play_count: int = 0
    hours_played: float | None = None
    platform: str | None = None
    ownership: Ownership = "none"
    status_updated_at: datetime
    notes_updated_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class LibraryPageResponse(BaseModel):
    """Keyset-paginated library entries."""

    items: list[LibraryEntryResponse]
    next_cursor: str | None = None


class TimeLeftItem(BaseModel):
    """Released, unwatched episodes and minutes left on a Watching title."""

    media_id: uuid.UUID
    kind: MediaKind
    episodes: int
    minutes: int
    is_forgotten: bool


class TimeLeftTotal(BaseModel):
    """Summed time left across titles that still have something released to watch."""

    titles: int = 0
    episodes: int = 0
    minutes: int = 0


class LibraryStatusCover(BaseModel):
    """Cover of one of the titles with a status."""

    kind: MediaKind
    poster_path: str


class LibraryStatusSummary(BaseModel):
    """How many titles have a status, with the covers of those changed last."""

    status: LibraryStatus
    count: int
    covers: list[LibraryStatusCover]


class LibraryTimeLeftResponse(BaseModel):
    """Time left per Watching title plus totals per status."""

    items: list[TimeLeftItem]
    watching: TimeLeftTotal
    plan_to_watch: TimeLeftTotal


class WatchEventCreateRequest(BaseModel):
    """Log a watch event (supports rewatches and optional timestamps)."""

    model_config = ConfigDict(extra="forbid")

    media_id: uuid.UUID
    season_number: int | None = Field(default=None, ge=0)
    episode_number: int | None = Field(default=None, ge=1)
    watched_at: WatchDate | None = None
    unknown_date: bool | None = None


class WatchEventUpdateRequest(BaseModel):
    """Edit watch date on an existing watch event (PRD T-6)."""

    model_config = ConfigDict(extra="forbid")

    watched_at: WatchDate | None = None


class WatchEventBulkEpisodeItem(BaseModel):
    """Single episode entry for bulk season/part watch logging."""

    model_config = ConfigDict(extra="forbid")

    media_id: uuid.UUID
    season_number: int | None = Field(default=None, ge=0)
    episode_number: int = Field(..., ge=1)


class WatchEventBulkCreateRequest(BaseModel):
    """Bulk log watch events in a single atomic transaction."""

    model_config = ConfigDict(extra="forbid")

    items: list[WatchEventBulkEpisodeItem] = Field(..., min_length=1, max_length=2000)


class WatchEventPassRequest(BaseModel):
    """Mark all released episodes as watched, or log a full rewatch pass if already completed."""

    model_config = ConfigDict(extra="forbid")

    media_id: uuid.UUID


class WatchEventUnwatchRequest(BaseModel):
    """Remove watch events for a single episode or list of episodes in a season."""

    model_config = ConfigDict(extra="forbid")

    media_id: uuid.UUID
    season_number: int | None = Field(default=None, ge=0)
    episode_number: int | None = Field(default=None, ge=1)
    episode_numbers: list[int] | None = Field(default=None)


class WatchEventResponse(BaseModel):
    """Serialized watch history event."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    media_id: uuid.UUID
    kind: MediaKind
    tmdb_id: int | None = None
    anilist_id: int | None = None
    external_id: str | None = None
    title: str
    poster_path: str | None = None
    #: Wide picture: the TMDB backdrop or AniList banner. Other kinds have none.
    backdrop_path: str | None = None
    season_number: int | None = None
    episode_number: int | None = None
    watched_at: datetime | None = None
    play_index: int
    source: Literal["app", "trakt", "mal", "hltb", "stremio", "nuvio"]
    created_at: datetime


class WatchEventsPageResponse(BaseModel):
    """Keyset-paginated watch history."""

    items: list[WatchEventResponse]
    next_cursor: str | None = None


class RatingUpsertRequest(BaseModel):
    """Create or update a 1..10 rating at title, season (TV), or episode level (PRD T-4)."""

    model_config = ConfigDict(extra="forbid")

    media_id: uuid.UUID
    season_number: int | None = Field(default=None, ge=0)
    episode_number: int | None = Field(default=None, ge=1)
    rating: int = Field(..., ge=1, le=10)


class RatingResponse(BaseModel):
    """Serialized rating row."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    media_id: uuid.UUID
    season_number: int | None = None
    episode_number: int | None = None
    rating: int
    rated_at: datetime
    source: Literal["app", "trakt", "mal", "hltb", "stremio", "nuvio"]
    created_at: datetime
    updated_at: datetime


class ListCreateRequest(BaseModel):
    """Create a custom list."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)


class ListUpdateRequest(BaseModel):
    """Update custom list name or description."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)


class ListItemAddRequest(BaseModel):
    """Add a media_id to a list or Favourites."""

    model_config = ConfigDict(extra="forbid")

    media_id: uuid.UUID
    position: int | None = Field(default=None, ge=0)


class ListReorderRequest(BaseModel):
    """Reorder media_ids in a custom list (PRD T-8)."""

    model_config = ConfigDict(extra="forbid")

    media_ids: list[uuid.UUID] = Field(..., min_length=1, max_length=1000)


class ListItemResponse(BaseModel):
    """Serialized item in a user list."""

    list_id: uuid.UUID
    media_id: uuid.UUID
    kind: MediaKind
    tmdb_id: int | None = None
    anilist_id: int | None = None
    external_id: str | None = None
    title: str
    release_year: int | None = None
    poster_path: str | None = None
    is_adult: bool = False
    position: int
    added_at: datetime


class ListItemsPageResponse(BaseModel):
    """Keyset-paginated list items."""

    items: list[ListItemResponse]
    next_cursor: str | None = None


class ListSummaryResponse(BaseModel):
    """Summary of a user list (custom or Favourites)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    description: str | None = None
    kind: Literal["custom", "favourites"]
    item_count: int = 0
    created_at: datetime
    updated_at: datetime


class PositionWatchCount(BaseModel):
    """Aggregated play count for a specific (season_number, episode_number) position."""

    season_number: int | None = None
    episode_number: int | None = None
    count: int


class MediaTrackingStateResponse(BaseModel):
    """Complete tracking state for a single media_id on detail pages."""

    media_id: uuid.UUID
    library_entry: LibraryEntryResponse | None = None
    is_favourite: bool = False
    title_rating: int | None = None
    season_ratings: list[RatingResponse] = Field(default_factory=list)
    episode_ratings: list[RatingResponse] = Field(default_factory=list)
    watch_events: list[WatchEventResponse] = Field(default_factory=list)
    watched_counts: list[PositionWatchCount] = Field(default_factory=list)
    list_ids: list[uuid.UUID] = Field(default_factory=list)


class LibraryQuickUpsertRequest(BaseModel):
    """Quick-add or status-update payload accepting media_id or external ID."""

    model_config = ConfigDict(extra="forbid")

    kind: MediaKind
    media_id: uuid.UUID | None = None
    tmdb_id: int | None = Field(default=None, gt=0)
    anilist_id: int | None = Field(default=None, gt=0)
    #: Books, board games and video games
    external_id: str | None = Field(default=None, max_length=20)
    status: LibraryStatus


class LibraryBulkActionRequest(BaseModel):
    """Batch mutation payload for multiple library entries."""

    model_config = ConfigDict(extra="forbid")

    media_ids: list[uuid.UUID] = Field(..., min_length=1, max_length=100)
    action: Literal["set_status", "delete", "add_to_list"]
    status: LibraryStatus | None = None
    list_id: uuid.UUID | None = None


class ListBulkRemoveRequest(BaseModel):
    """Batch removal payload for list items."""

    model_config = ConfigDict(extra="forbid")

    media_ids: list[uuid.UUID] = Field(..., min_length=1, max_length=100)


class BulkActionResponse(BaseModel):
    """Summary counts from a bulk library or list mutation."""

    updated: int
    failed: int = 0
    errors: list[str] = Field(default_factory=list)
