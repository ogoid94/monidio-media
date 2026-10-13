"""User and settings domain models."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


class User(Base):
    """User account entity representing a single human identity."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    email: Mapped[str] = mapped_column(
        String,
        unique=True,
        nullable=False,
    )
    cf_sub: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )
    display_name: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )
    is_disabled: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        nullable=False,
        default=False,
    )
    data_version: Mapped[int] = mapped_column(
        BigInteger,
        server_default=text("1"),
        nullable=False,
        default=1,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        default=lambda: datetime.now(UTC),
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    settings: Mapped["UserSettings"] = relationship(
        "UserSettings",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    lists: Mapped[list["List"]] = relationship(
        "List",
        back_populates="user",
        cascade="all, delete-orphan",
    )


class UserSettings(Base):
    """Per-user configuration, preferences, and display options."""

    __tablename__ = "user_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    show_adult: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        nullable=False,
        default=False,
    )
    timezone: Mapped[str] = mapped_column(
        String,
        server_default=text("'Europe/Zurich'"),
        nullable=False,
        default="Europe/Zurich",
    )
    preferences: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        server_default=text("'{}'::jsonb"),
        nullable=False,
        default=dict,
    )
    theme: Mapped[str] = mapped_column(
        String,
        server_default=text("'system'"),
        nullable=False,
        default="system",
    )
    default_page: Mapped[str] = mapped_column(
        String,
        server_default=text("'/anime'"),
        nullable=False,
        default="/anime",
    )

    user: Mapped["User"] = relationship(
        "User",
        back_populates="settings",
    )


class List(Base):
    """User-curated custom list or built-in Favourites list."""

    __tablename__ = "lists"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('custom', 'favourites')",
            name="ck_lists_kind",
        ),
        Index(
            "uq_lists_user_favourites",
            "user_id",
            "kind",
            unique=True,
            postgresql_where=text("kind = 'favourites'"),
        ),
        Index("ix_lists_user_id", "user_id"),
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
    name: Mapped[str] = mapped_column(
        String,
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(
        String,
        server_default=text("'custom'"),
        nullable=False,
        default="custom",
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

    user: Mapped["User"] = relationship(
        "User",
        back_populates="lists",
    )
