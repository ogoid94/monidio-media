"""Stored video games (DATA_MODEL §4a)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Game(Base):
    """Details of a tracked video game."""

    __tablename__ = "games"

    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media.id", ondelete="CASCADE"), primary_key=True
    )
    igdb_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_release_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    genres: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    platforms: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    developers: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    cover_image_id: Mapped[str | None] = mapped_column(String, nullable=True)
    #: IGDB total rating, 0-100
    rating: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    rating_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_adult: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False, nullable=False
    )
    url: Mapped[str | None] = mapped_column(String, nullable=True)
    #: app.games.client.GameDetails; NULL until the game is fetched with all its fields
    details: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
