"""API schemas of the connected accounts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, SecretStr

SyncService = Literal["stremio", "nuvio"]
SyncStatus = Literal["waiting", "running", "ok", "error", "signed_out", "choose_profile"]


class SyncProfile(BaseModel):
    id: int
    name: str


class SyncProgress(BaseModel):
    done: int
    total: int


class SyncResult(BaseModel):
    """What the last sync added."""

    watches: int = 0
    titles: int = 0
    sent: int = 0


class SyncProblem(BaseModel):
    title: str
    external_id: str
    reason: str


class ConnectionResponse(BaseModel):
    """A connected account. The saved sign-in is never part of it."""

    service: SyncService
    account_name: str
    status: SyncStatus
    error: str | None = None
    progress: SyncProgress | None = None
    profiles: list[SyncProfile] = Field(default_factory=list)
    profile_id: int | None = None
    send_changes: bool
    last_synced_at: datetime | None = None
    next_sync_at: datetime | None = None
    last_result: SyncResult | None = None
    title_count: int = 0
    problem_count: int = 0
    #: The first 100 titles that could not (completely) be matched
    problems: list[SyncProblem] = Field(default_factory=list)


class ConnectionsResponse(BaseModel):
    items: list[ConnectionResponse]


class StremioLinkResponse(BaseModel):
    """Open `link` and sign in there; `code` then completes the connection."""

    code: str
    link: str


class StremioConnectRequest(BaseModel):
    code: str = Field(pattern=r"^[A-Za-z0-9]{2,32}$")


class StremioConnectResponse(BaseModel):
    """`connection` is empty until the user has signed in on Stremio's page."""

    connection: ConnectionResponse | None = None


class NuvioConnectRequest(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+$", max_length=254)
    password: SecretStr = Field(min_length=1, max_length=200)


class ConnectionUpdateRequest(BaseModel):
    send_changes: bool | None = None
    profile_id: int | None = Field(default=None, ge=1, le=100)
