"""API schemas for books."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class BookDetailResponse(BaseModel):
    """Detail page of a book."""

    media_id: uuid.UUID
    external_id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    release_year: int | None = None
    pages: int | None = None
    description: str | None = None
    poster_path: str | None = None
    source_url: str
