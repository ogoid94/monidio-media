"""Pydantic schemas for administrative API endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.upstream import KeyStatus


class EnqueueJobRequest(BaseModel):
    """Payload schema for administrative job enqueue trigger."""

    model_config = ConfigDict(extra="forbid")

    type: str
    payload: dict[str, Any] | None = None


class EnqueueJobResponse(BaseModel):
    """Response schema for administrative job enqueue trigger."""

    id: UUID
    type: str
    status: str
    lane: str
    attempts: int = 0
    created_at: datetime


class AdminSettingsUpdate(BaseModel):
    """Change of the settings of the whole installation."""

    model_config = ConfigDict(extra="forbid")

    #: Refresh AniList, AniBridge, MyAnimeList and IMDb every Sunday at 03:00
    weekly_refresh: bool


class AdminSettings(BaseModel):
    """Settings of the whole installation."""

    weekly_refresh: bool
    #: Time zone of that 03:00: of who switched it on, or of the admin asking while it is off
    weekly_refresh_timezone: str


class LaneJobItem(BaseModel):
    """Operational item representation for an active job in a lane."""

    id: UUID
    type: str
    lane: str
    status: str
    attempts: int
    created_at: datetime
    heartbeat_at: datetime | None = None
    heartbeat_age_seconds: float | None = None


class LaneStatusItem(BaseModel):
    """Operational status representation for a single concurrency lane."""

    capacity: int
    concurrency_limit: int
    running: int
    queued: int
    jobs: list[LaneJobItem] = Field(default_factory=list)


class LanesStatusResponse(BaseModel):
    """Response schema for lane status inspection."""

    bulk: LaneStatusItem
    other: LaneStatusItem


class BackupRunItem(BaseModel):
    """Item representation of a backup run audit entry."""

    id: UUID
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    file_name: str | None = None
    size_bytes: int | None = None
    duration_ms: int | None = None
    error_message: str | None = None
    created_at: datetime


class BackupSummary(BaseModel):
    """Aggregate summary statistics across backup runs."""

    total_runs: int
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    status_summary: dict[str, int] = Field(default_factory=dict)


class BackupHistoryResponse(BaseModel):
    """Response schema for backup run history inspection."""

    items: list[BackupRunItem]
    summary: BackupSummary
    warnings: list[str] = Field(default_factory=list)


class IngestionRunItem(BaseModel):
    """Serialized representation of an ingestion_runs row."""

    id: UUID
    source: str
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    counts: dict[str, Any] = Field(default_factory=dict)
    log_tail: str | None = None
    started_by: UUID | None = None


class IngestionRunsResponse(BaseModel):
    """Response schema for ingestion run history."""

    items: list[IngestionRunItem]


class FinishedJobItem(BaseModel):
    """How the last finished job of a type ended."""

    type: str
    status: Literal["done", "failed"]
    finished_at: datetime | None = None
    error: str | None = None


class LatestRunsResponse(BaseModel):
    """The last finished job of every type and the last run of every catalogue source."""

    jobs: list[FinishedJobItem]
    runs: list[IngestionRunItem]


class ApiKeyItem(BaseModel):
    """Whether the key of an external API is set and accepted; never contains the key itself."""

    api: Literal["tmdb", "mdblist", "igdb"]
    status: KeyStatus
    #: Names of the variables that are empty
    missing: list[str] = Field(default_factory=list)


class ApiKeysResponse(BaseModel):
    """Result of testing every API key."""

    items: list[ApiKeyItem]


class AdminUserItem(BaseModel):
    """Serialized user record for administrative user management (U-5)."""

    id: UUID
    email: str
    display_name: str | None = None
    is_disabled: bool
    is_admin: bool
    created_at: datetime
    last_seen_at: datetime | None = None


class AdminUsersResponse(BaseModel):
    """Response schema for administrative user listing."""

    items: list[AdminUserItem]


class AdminUserUpdate(BaseModel):
    """Payload schema for updating a user's administrative status."""

    model_config = ConfigDict(extra="forbid")

    is_disabled: bool


class FailedJobItem(BaseModel):
    """Serialized failed background job item for administrative observability."""

    id: UUID
    type: str
    lane: str | None = None
    attempts: int
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class JobFailuresResponse(BaseModel):
    """Response schema for failed jobs and lost-lease observability."""

    lost_leases_count: int
    failed_count: int
    items: list[FailedJobItem] = Field(default_factory=list)

