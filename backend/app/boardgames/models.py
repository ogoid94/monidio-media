"""Board game catalogue (DATA_MODEL §4a)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Index, Integer, Numeric, String, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


def _names() -> Mapped[list[str]]:
    return mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )


class BoardGame(Base):
    """One BoardGameGeek game from an uploaded CSV or added by hand."""

    __tablename__ = "boardgames"
    __table_args__ = (
        Index("ix_boardgames_geek_rating", text("geek_rating DESC NULLS LAST"), "bgg_id"),
        Index("ix_boardgames_users_rated", text("users_rated DESC NULLS LAST"), "bgg_id"),
        Index("ix_boardgames_subdomains", "subdomains", postgresql_using="gin"),
        Index("ix_boardgames_year", "release_year", text("geek_rating DESC NULLS LAST")),
        Index(
            "ix_boardgames_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
        Index(
            "ix_boardgames_alternate_names_trgm",
            "alternate_names",
            postgresql_using="gin",
            postgresql_ops={"alternate_names": "gin_trgm_ops"},
        ),
    )

    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("media.id", ondelete="CASCADE"), primary_key=True
    )
    bgg_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    #: "; "-separated, only used for search
    alternate_names: Mapped[str | None] = mapped_column(Text, nullable=True)
    release_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_players: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_players: Mapped[int | None] = mapped_column(Integer, nullable=True)
    best_players: Mapped[str | None] = mapped_column(String, nullable=True)
    min_playtime: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_playtime: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight: Mapped[Decimal | None] = mapped_column(Numeric(3, 2), nullable=True)
    average_rating: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    geek_rating: Mapped[Decimal | None] = mapped_column(Numeric(5, 3), nullable=True)
    users_rated: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overall_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Keys of app.boardgames.subdomains
    subdomains: Mapped[list[str]] = _names()
    #: Subdomain -> rank within it
    subdomain_ranks: Mapped[dict[str, int] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    designers: Mapped[list[str]] = _names()
    categories: Mapped[list[str]] = _names()
    mechanics: Mapped[list[str]] = _names()
    short_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
