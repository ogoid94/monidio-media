"""API schemas for video games."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

#: "relevance" (the best match first) is only for a search
type GameSort = Literal[
    "relevance", "popularity", "rating", "release_date", "title", "anticipated"
]

type SortDirection = Literal["asc", "desc"]


class GameScreenshot(BaseModel):
    """A picture of the game on IGDB."""

    thumbnail_url: str
    url: str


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
    backdrop_path: str | None = None
    #: IGDB rating on a 0-10 scale (users and critics)
    score: float | None = None
    rating_count: int | None = None
    critic_score: float | None = None
    critic_count: int | None = None
    player_score: float | None = None
    player_count: int | None = None
    #: Remake, remaster, expansion, ...; empty for a normal game
    game_type: str | None = None
    publishers: list[str] = Field(default_factory=list)
    series: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    game_modes: list[str] = Field(default_factory=list)
    perspectives: list[str] = Field(default_factory=list)
    screenshots: list[GameScreenshot] = Field(default_factory=list)
    trailer_url: str | None = None
    source_url: str | None = None


class GameTimeToBeatResponse(BaseModel):
    """Average completion times from IGDB users, in minutes."""

    hastily: int | None = None
    normally: int | None = None
    completely: int | None = None
    count: int = 0


class GameFilterOption(BaseModel):
    """One value of the Discover filter."""

    id: int
    name: str


class GameFiltersResponse(BaseModel):
    """Values offered in Discover."""

    genres: list[GameFilterOption] = Field(default_factory=list)
    themes: list[GameFilterOption] = Field(default_factory=list)
    game_modes: list[GameFilterOption] = Field(default_factory=list)
    platforms: list[GameFilterOption] = Field(default_factory=list)
