"""Catalog Pydantic transfer schemas and domain DTOs."""

from __future__ import annotations

import enum

from pydantic import BaseModel, ConfigDict, Field


class MediaKind(enum.StrEnum):
    """Permitted canonical media classifications."""

    MOVIE = "movie"
    TV = "tv"
    ANIME = "anime"


class AnimeUpsertItem(BaseModel):
    """Item payload for bulk anime identity ingestion."""

    model_config = ConfigDict(extra="ignore")

    anilist_id: int = Field(..., gt=0, description="AniList unique integer identifier")
    title: str | None = Field(default=None, max_length=1000, description="Primary title")
    release_year: int | None = Field(
        default=None, ge=1888, le=2100, description="Release/Season start year"
    )
    mal_id: int | None = Field(
        default=None, gt=0, description="MyAnimeList cross-reference ID"
    )
