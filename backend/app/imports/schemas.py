"""Pydantic v2 schemas for import runs and their reports."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ImportSourceLiteral = Literal["trakt", "mal", "hltb"]
ImportStatusLiteral = Literal["queued", "running", "done", "failed"]


class ImportCounts(BaseModel):
    """Summary counters for an import run."""

    model_config = ConfigDict(extra="allow")

    imported: int = 0
    updated: int = 0
    skipped: int = 0
    unmatched: int = 0
    ambiguous: int = 0
    anime_skipped: int = 0


class ImportDecisionEntry(BaseModel):
    """Single item decision logged in the import report."""

    title: str
    external_id: str | int | None = None
    field: str | None = None
    reason: str
    matching_anilist_ids: list[int] = Field(default_factory=list)


class ImportReport(BaseModel):
    """Structured report stored in `import_runs.report`."""

    model_config = ConfigDict(extra="allow")

    warnings: list[str] = Field(default_factory=list)
    anime_skipped_count: int = 0
    anime_skipped_titles: list[str] = Field(default_factory=list)
    #: Anime without a match: `field` lists the episodes, ratings or lists that were left out
    anime_skipped: list[ImportDecisionEntry] = Field(default_factory=list)
    ambiguous: list[ImportDecisionEntry] = Field(default_factory=list)
    unmatched: list[ImportDecisionEntry] = Field(default_factory=list)
    skipped: list[ImportDecisionEntry] = Field(default_factory=list)
    updated: list[ImportDecisionEntry] = Field(default_factory=list)
    imported: list[ImportDecisionEntry] = Field(default_factory=list)
    error: str | None = None


class ImportRunResponse(BaseModel):
    """Serialized representation of an `import_runs` row."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    source: ImportSourceLiteral
    file_name: str
    started_at: datetime
    finished_at: datetime | None = None
    status: ImportStatusLiteral
    counts: ImportCounts = Field(default_factory=ImportCounts)
    report: ImportReport = Field(default_factory=ImportReport)
    job_id: uuid.UUID | None = None


class ImportRunsListResponse(BaseModel):
    """List of import runs for the current user."""

    items: list[ImportRunResponse]
