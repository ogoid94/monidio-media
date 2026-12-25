"""API schemas for board games."""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from app.boardgames.subdomains import Subdomain

type BoardGameSort = Literal["geek_rating", "rank", "votes", "year", "title"]

_BGG_PATH = re.compile(r"/boardgame/(\d{1,9})(?:/|$)")
_MAX_YEAR = 2100


def parse_bgg_link(value: str) -> int:
    """Return the BGG ID from a game link such as https://boardgamegeek.com/boardgame/13/catan."""
    text = value.strip()
    if "://" not in text:
        text = f"https://{text}"
    url = urlsplit(text)
    match = _BGG_PATH.match(url.path)
    if (url.hostname or "").removeprefix("www.") != "boardgamegeek.com" or not match:
        raise ValueError("Enter a link like https://boardgamegeek.com/boardgame/13/catan")
    return int(match.group(1))


class BoardGameCreate(BaseModel):
    """A game added by hand (S-10)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    bgg_link: str = Field(max_length=300)
    title: str = Field(min_length=1, max_length=300)
    release_year: int | None = Field(default=None, ge=-4000, le=_MAX_YEAR)
    min_players: int | None = Field(default=None, ge=1, le=999)
    max_players: int | None = Field(default=None, ge=1, le=999)
    min_playtime: int | None = Field(default=None, ge=1, le=100_000)
    max_playtime: int | None = Field(default=None, ge=1, le=100_000)
    image_url: HttpUrl | None = None
    description: str | None = Field(default=None, max_length=10_000)

    @field_validator("bgg_link")
    @classmethod
    def _valid_link(cls, value: str) -> str:
        parse_bgg_link(value)
        return value

    @field_validator("release_year")
    @classmethod
    def _known_year(cls, value: int | None) -> int | None:
        return value or None  # BoardGameGeek writes 0 for an unknown year

    @model_validator(mode="after")
    def _ordered_ranges(self) -> Self:
        for low, high, name in (
            (self.min_players, self.max_players, "players"),
            (self.min_playtime, self.max_playtime, "play time"),
        ):
            if low is not None and high is not None and low > high:
                raise ValueError(f"The minimum {name} can't be higher than the maximum.")
        return self


class BoardGameCreateResponse(BaseModel):
    """Result of adding a game by hand."""

    external_id: str
    created: bool


class SubdomainRank(BaseModel):
    """A BGG subdomain of a game, with its rank there if the file had one."""

    id: Subdomain
    name: str
    rank: int | None = None


class BoardGameDetailResponse(BaseModel):
    """Detail page of a board game."""

    media_id: uuid.UUID
    external_id: str
    title: str
    release_year: int | None = None
    #: Position among the stored games of the same year, by geek rating
    year_rank: int | None = None
    overall_rank: int | None = None
    subdomains: list[SubdomainRank] = Field(default_factory=list)
    geek_rating: float | None = None
    average_rating: float | None = None
    users_rated: int | None = None
    min_players: int | None = None
    max_players: int | None = None
    best_players: str | None = None
    min_playtime: int | None = None
    max_playtime: int | None = None
    min_age: int | None = None
    weight: float | None = None
    designers: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    mechanics: list[str] = Field(default_factory=list)
    short_description: str | None = None
    description: str | None = None
    poster_path: str | None = None
    source_url: str
    updated_at: datetime


class BoardGameUploadResponse(BaseModel):
    """An accepted CSV upload; the job writes its report to the run history."""

    job_id: uuid.UUID
    file_name: str
