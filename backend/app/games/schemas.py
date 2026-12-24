"""API schemas for video games."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

type GameSort = Literal["popularity", "rating", "newest", "anticipated"]


class GameDetailResponse(BaseModel):
    """Detail page of a video game."""

    media_id: uuid.UUID
    external_id: str
    title: str
    summary: str | None = None
    release_date: date | None = None
    release_year: int | None = None
    is_unreleased: bool = False
    genres: list[str] = Field(default_factory=list)
    platforms: list[str] = Field(default_factory=list)
    developers: list[str] = Field(default_factory=list)
    poster_path: str | None = None
    #: IGDB rating on a 0-10 scale (users and critics)
    score: float | None = None
    rating_count: int | None = None
    source_url: str | None = None


class GameTimeToBeatResponse(BaseModel):
    """Average completion times from IGDB users, in minutes."""

    hastily: int | None = None
    normally: int | None = None
    completely: int | None = None
    count: int = 0


class GameFilterOption(BaseModel):
    """One genre or platform of the Discover filter."""

    id: int
    name: str


class GameFiltersResponse(BaseModel):
    """Genres and platforms offered in Discover."""

    genres: list[GameFilterOption] = Field(default_factory=list)
    platforms: list[GameFilterOption] = Field(default_factory=list)
