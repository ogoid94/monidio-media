"""Tracking domain models for user library entries and watch history events."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.users.models import List


class LibraryEntry(Base):
    """User library entry recording status and follow preference for a media title."""

    __tablename__ = "library_entries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('watching', 'completed', 'plan_to_watch', 'dropped')",
            name="ck_library_entries_status",
        ),
        UniqueConstraint("user_id", "media_id", name="uq_library_entries_user_media"),
        Index(
            "ix_library_entries_user_status_updated",
            "user_id",
            "status",
            text("updated_at DESC"),
        ),
        Index(
            "ix_library_entries_user_followed",
            "user_id",
            postgresql_where=text("is_followed = true"),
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
    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String,
        nullable=False,
    )
    is_followed: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        nullable=False,
        default=False,
    )
    notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    status_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    notes_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class WatchEvent(Base):
    """Additive, immutable play history event supporting granular tracking and rewatches."""

    __tablename__ = "watch_events"
    __table_args__ = (
        CheckConstraint(
            "source IN ('app', 'trakt', 'mal')",
            name="ck_watch_events_source",
        ),
        UniqueConstraint(
            "user_id",
            "media_id",
            "season_number",
            "episode_number",
            "watched_at",
            "play_index",
            "source",
            name="uq_watch_events_dedupe",
            postgresql_nulls_not_distinct=True,
        ),
        Index(
            "ix_watch_events_user_watched_at",
            "user_id",
            text("watched_at DESC NULLS LAST"),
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
    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media.id", ondelete="CASCADE"),
        nullable=False,
    )
    season_number: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    episode_number: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    watched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    play_index: Mapped[int] = mapped_column(
        SmallInteger,
        server_default=text("1"),
        nullable=False,
        default=1,
    )
    source: Mapped[str] = mapped_column(
        String,
        server_default=text("'app'"),
        nullable=False,
        default="app",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


__all__ = ["LibraryEntry", "List", "WatchEvent"]
