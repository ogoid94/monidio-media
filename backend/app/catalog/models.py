"""Catalog canonical media domain models."""

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Media(Base):
    """Canonical media identity entity mapping internal ID to external provider IDs."""

    __tablename__ = "media"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('movie', 'tv', 'anime', 'book', 'boardgame', 'game')",
            name="ck_media_kind_values",
        ),
        CheckConstraint(
            "(kind = 'anime') = (anilist_id IS NOT NULL)",
            name="ck_media_anime_anilist",
        ),
        CheckConstraint(
            "(kind IN ('movie', 'tv')) = (tmdb_id IS NOT NULL)",
            name="ck_media_screen_tmdb",
        ),
        CheckConstraint(
            "(kind = 'book') = (openlibrary_id IS NOT NULL)",
            name="ck_media_book_openlibrary",
        ),
        CheckConstraint(
            "(kind = 'boardgame') = (bgg_id IS NOT NULL)",
            name="ck_media_boardgame_bgg",
        ),
        CheckConstraint(
            "(kind = 'game') = (igdb_id IS NOT NULL)",
            name="ck_media_game_igdb",
        ),
        UniqueConstraint("kind", "tmdb_id", name="uq_media_kind_tmdb_id"),
        UniqueConstraint("anilist_id", name="uq_media_anilist_id"),
        UniqueConstraint("openlibrary_id", name="uq_media_openlibrary_id"),
        UniqueConstraint("bgg_id", name="uq_media_bgg_id"),
        UniqueConstraint("igdb_id", name="uq_media_igdb_id"),
        Index(
            "ix_media_imdb_id",
            "imdb_id",
            postgresql_where=text("imdb_id IS NOT NULL"),
        ),
        Index(
            "ix_media_mal_id",
            "mal_id",
            postgresql_where=text("mal_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    kind: Mapped[str] = mapped_column(
        String,
        nullable=False,
    )
    title: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )
    release_year: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    tmdb_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    imdb_id: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )
    anilist_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    mal_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    openlibrary_id: Mapped[str | None] = mapped_column(String, nullable=True)
    bgg_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    igdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    @property
    def external_id(self) -> str | None:
        """Provider ID of a book, board game or video game as text; None for other kinds."""
        value = {
            "book": self.openlibrary_id,
            "boardgame": self.bgg_id,
            "game": self.igdb_id,
        }.get(self.kind)
        return None if value is None else str(value)
