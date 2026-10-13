"""Catalog Pydantic transfer schemas and domain DTOs."""

from __future__ import annotations

import enum
import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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


class MediaCreate(BaseModel):
    """Payload for resolving or creating canonical media identity."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["movie", "tv", "anime"]
    title: str | None = Field(default=None, max_length=1000)
    release_year: int | None = Field(default=None, ge=1888, le=2100)
    tmdb_id: int | None = Field(default=None, gt=0)
    imdb_id: str | None = Field(default=None, max_length=20)
    anilist_id: int | None = Field(default=None, gt=0)
    mal_id: int | None = Field(default=None, gt=0)

    @field_validator("imdb_id")
    @classmethod
    def validate_imdb_id(cls, v: str | None) -> str | None:
        if v is not None:
            v = v.strip()
            if not re.match(r"^(tt|ev)\d{7,10}$", v):
                raise ValueError(f"Invalid IMDb ID format: '{v}'")
        return v

    @model_validator(mode="after")
    def validate_mutual_exclusivity(self) -> MediaCreate:
        if self.kind == "anime":
            if self.anilist_id is None:
                raise ValueError("kind='anime' requires a non-null anilist_id")
            if self.tmdb_id is not None:
                raise ValueError("kind='anime' forbids tmdb_id (must be None)")
        else:
            if self.tmdb_id is None:
                raise ValueError(f"kind='{self.kind}' requires a non-null tmdb_id")
            if self.anilist_id is not None:
                raise ValueError(f"kind='{self.kind}' forbids anilist_id (must be None)")
        return self


class MediaUpdate(BaseModel):
    """Payload for enriching existing media metadata."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=1000)
    release_year: int | None = Field(default=None, ge=1888, le=2100)
    imdb_id: str | None = Field(default=None, max_length=20)
    mal_id: int | None = Field(default=None, gt=0)

    @field_validator("imdb_id")
    @classmethod
    def validate_imdb_id(cls, v: str | None) -> str | None:
        if v is not None:
            v = v.strip()
            if not re.match(r"^(tt|ev)\d{7,10}$", v):
                raise ValueError(f"Invalid IMDb ID format: '{v}'")
        return v


class MediaResponse(BaseModel):
    """Serialized canonical media record representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: Literal["movie", "tv", "anime"]
    title: str | None = None
    release_year: int | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None
    anilist_id: int | None = None
    mal_id: int | None = None
    data_version: int = 1
    created_at: datetime | None = None


class MediaLookupQuery(BaseModel):
    """Filter parameters for querying media identity."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["movie", "tv", "anime"] | None = None
    tmdb_id: int | None = Field(default=None, gt=0)
    anilist_id: int | None = Field(default=None, gt=0)
    imdb_id: str | None = Field(default=None, max_length=20)
    mal_id: int | None = Field(default=None, gt=0)
