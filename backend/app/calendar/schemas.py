"""Pydantic v2 schemas for the release calendar (M7, PRD §8)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.tracking.schemas import LibraryStatus

CalendarViewLiteral = Literal["month", "week", "list"]
CalendarMediaKindLiteral = Literal["movie", "tv", "anime", "game"]


class CalendarReleaseItem(BaseModel):
    """Single upcoming episode, movie or video game release on the user's calendar."""

    id: str
    media_id: uuid.UUID
    kind: CalendarMediaKindLiteral
    tmdb_id: int | None = None
    anilist_id: int | None = None
    external_id: str | None = None
    title: str
    poster_path: str | None = None
    release_date: date
    season_number: int | None = None
    episode_number: int | None = None
    episode_title: str | None = None
    library_status: LibraryStatus | None = None
    is_watched: bool = False
    can_mark_watched: bool = True


class CalendarDayBucket(BaseModel):
    """Grouped calendar releases for a single calendar date in the user's timezone."""

    date: date
    is_today: bool = False
    is_current_month: bool = True
    items: list[CalendarReleaseItem] = Field(default_factory=list)


class CalendarResponse(BaseModel):
    """Response payload for GET /api/v1/calendar."""

    view: CalendarViewLiteral
    timezone: str
    reference_date: date
    today: date
    start_date: date
    end_date: date
    items: list[CalendarReleaseItem] = Field(default_factory=list)
    days: list[CalendarDayBucket] = Field(default_factory=list)
