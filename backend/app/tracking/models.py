"""Tracking domain models for library entries, watch events, ratings, and list items."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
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
    """User library entry recording status, follow toggle, and notes for a media title."""

    __tablename__ = "library_entries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('watching', 'completed', 'plan_to_watch', 'dropped')",
            name="ck_library_entries_status",
        ),
        CheckConstraint("hours_played >= 0", name="ck_library_entries_hours_played"),
        CheckConstraint(
            "ownership IN ('none', 'owned', 'wishlist')", name="ck_library_entries_ownership"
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
    status: Mapped[str] = mapped_column(String, nullable=False)
    is_followed: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        nullable=False,
        default=False,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    hours_played: Mapped[Decimal | None] = mapped_column(Numeric(7, 1), nullable=True)
    platform: Mapped[str | None] = mapped_column(String, nullable=True)
    #: Books, board games and video games only (S-18)
    ownership: Mapped[str] = mapped_column(
        String, server_default=text("'none'"), nullable=False, default="none"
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
    """Additive play history event supporting granular episode tracking and rewatches."""

    __tablename__ = "watch_events"
    __table_args__ = (
        CheckConstraint(
            "source IN ('app', 'trakt', 'mal', 'hltb', 'stremio', 'nuvio')",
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
    season_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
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


class Rating(Base):
    """User 1..10 rating at title, season (TV only), or episode level (DATA_MODEL §6)."""

    __tablename__ = "ratings"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 10", name="ck_ratings_rating_range"),
        CheckConstraint(
            "source IN ('app', 'trakt', 'mal', 'hltb', 'stremio', 'nuvio')",
            name="ck_ratings_source",
        ),
        UniqueConstraint(
            "user_id",
            "media_id",
            "season_number",
            "episode_number",
            name="uq_ratings_user_media_position",
            postgresql_nulls_not_distinct=True,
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
    season_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    rated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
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
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ListItem(Base):
    """Media item belonging to a custom ordered list or built-in Favourites (DATA_MODEL §6)."""

    __tablename__ = "list_items"
    __table_args__ = (
        PrimaryKeyConstraint("list_id", "media_id", name="pk_list_items"),
        Index("ix_list_items_list_position", "list_id", "position", "media_id"),
    )

    list_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("lists.id", ondelete="CASCADE"),
        nullable=False,
    )
    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media.id", ondelete="CASCADE"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
        nullable=False,
        default=0,
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


__all__ = ["LibraryEntry", "List", "ListItem", "Rating", "WatchEvent"]
