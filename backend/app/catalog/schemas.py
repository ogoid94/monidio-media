"""Catalog Pydantic transfer schemas and domain DTOs."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

from app.catalog.kinds import TitleKind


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


class BoardGameUpsertItem(BaseModel):
    """Item payload for bulk board game identity ingestion."""

    bgg_id: int
    title: str
    release_year: int | None = None


class TitleCardItem(BaseModel):
    """Card of a book, board game or video game in search and browse results."""

    kind: TitleKind
    external_id: str
    title: str
    subtitle: str | None = None
    #: Genres or subdomains
    tags: list[str] = Field(default_factory=list)
    #: One more line: platforms of a video game, ranks of a board game
    details: str | None = None
    release_year: int | None = None
    release_date: date | None = None
    poster_path: str | None = None
    #: Community score on a 0-10 scale, and how many people voted
    score: float | None = None
    votes: int | None = None
    is_unreleased: bool = False
    library_status: str | None = None


class TitlePageResponse(BaseModel):
    """One page of cards with an opaque cursor for the next one."""

    items: list[TitleCardItem] = Field(default_factory=list)
    next_cursor: str | None = None
