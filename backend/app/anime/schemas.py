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
    is_fallback: bool = False
    actual_season: str | None = None
    actual_year: int | None = None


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
