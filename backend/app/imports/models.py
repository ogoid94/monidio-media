"""SQLAlchemy models for user import runs and per-source sync tracking (DATA_MODEL §6)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    PrimaryKeyConstraint,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class ImportRun(Base):
    """Audit and report record for a user file import (Trakt, MAL or HowLongToBeat)."""

    __tablename__ = "import_runs"
    __table_args__ = (
        CheckConstraint("source IN ('trakt', 'mal', 'hltb')", name="ck_import_runs_source"),
        CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed')",
            name="ck_import_runs_status",
        ),
        Index(
            "ix_import_runs_user_started_at",
            "user_id",
            text("started_at DESC"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    source: Mapped[str] = mapped_column(String, nullable=False)
    file_name: Mapped[str] = mapped_column(String, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    counts: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        server_default=text("'{}'::jsonb"),
        nullable=False,
        default=dict,
    )
    report: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        server_default=text("'{}'::jsonb"),
        nullable=False,
        default=dict,
    )
    status: Mapped[str] = mapped_column(
        String,
        server_default=text("'queued'"),
        nullable=False,
        default="queued",
    )


class UserSourceSync(Base):
    """Tracks the last completed import timestamp per user and source for conflict resolution."""

    __tablename__ = "user_source_sync"
    __table_args__ = (
        PrimaryKeyConstraint("user_id", "source", name="pk_user_source_sync"),
        CheckConstraint(
            "source IN ('trakt', 'mal', 'hltb')", name="ck_user_source_sync_source"
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    source: Mapped[str] = mapped_column(String, nullable=False)
    last_import_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
