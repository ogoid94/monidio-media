"""Pydantic v2 schemas for IMDb Discover (M5)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

ImdbSectionLiteral = Literal["movie", "tv"]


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
