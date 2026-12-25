"""Connected accounts and what the sync knows about them (DATA_MODEL §6a)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class SyncConnection(Base):
    """A user's Stremio or Nuvio account. `credentials` never leave the server."""

    __tablename__ = "sync_connections"
    __table_args__ = (
        UniqueConstraint("user_id", "service", name="uq_sync_connections_user_service"),
        CheckConstraint("service IN ('stremio', 'nuvio')", name="ck_sync_connections_service"),
        CheckConstraint(
            "status IN ('waiting', 'running', 'ok', 'error', 'signed_out', 'choose_profile')",
            name="ck_sync_connections_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    service: Mapped[str] = mapped_column(String, nullable=False)
    account_id: Mapped[str] = mapped_column(String, nullable=False)
    account_name: Mapped[str] = mapped_column(String, nullable=False)
    credentials: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    #: Nuvio only: [{"id": 1, "name": "Main"}, …]
    profiles: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    send_changes: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False, default=False
    )
    status: Mapped[str] = mapped_column(
        String, server_default=text("'waiting'"), nullable=False, default="waiting"
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: While running: {"done": 25, "total": 300}
    progress: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    #: What the last sync added: {"watches": 3, "titles": 1, "sent": 0}
    last_result: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    #: Where the last sync stopped: Nuvio's event numbers and the time of the last upload
    cursor: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_full_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SyncItem(Base):
    """A title of the connected account that the sync has seen or sent.

    What is recorded here is never added a second time on either side, so removing something
    in one place is not undone by the other.
    """

    __tablename__ = "sync_items"
    __table_args__ = (
        PrimaryKeyConstraint("connection_id", "kind", "external_id"),
        CheckConstraint("kind IN ('movie', 'tv')", name="ck_sync_items_kind"),
    )

    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sync_connections.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String, nullable=False)
    external_id: Mapped[str] = mapped_column(String, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    #: NULL for anime (one show can be several entries) and for titles without a match
    media_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    #: Changes whenever the title changes in the account
    remote_version: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    in_library: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False, default=False
    )
    #: Stremio movies: how often they were watched
    plays: Mapped[int] = mapped_column(
        Integer, server_default=text("0"), nullable=False, default=0
    )
    #: {"1:5": "2026-12-01T20:00:00+00:00"} for episodes, {"": …} for a movie; null = no date
    watched: Mapped[dict[str, str | None]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), nullable=False, default=dict
    )
    #: Why (some of) this title could not be matched
    problem: Mapped[str | None] = mapped_column(Text, nullable=True)
