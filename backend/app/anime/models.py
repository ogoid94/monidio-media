"""SQLAlchemy models for the Anime catalog and anime_view (DATA_MODEL §4)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class AnimeEntry(Base):
    """Primary AniList dataset record (written only by anilist_ingest)."""

    __tablename__ = "anime_entries"
    __table_args__ = (
        Index(
            "ix_anime_entries_mal_id",
            "mal_id",
            postgresql_where=text("mal_id IS NOT NULL"),
        ),
        Index("ix_anime_entries_season_status", "season_year", "season", "status"),
        Index(
            "ix_anime_entries_score",
            text("anilist_average_score DESC NULLS LAST"),
            "anilist_id",
        ),
        Index(
            "ix_anime_entries_popularity",
            text("anilist_popularity DESC NULLS LAST"),
            "anilist_id",
        ),
        Index("ix_anime_entries_genres_gin", "genres", postgresql_using="gin"),
        Index("ix_anime_entries_studios_gin", "studios", postgresql_using="gin"),
        Index(
            "ix_anime_entries_title_english_trgm",
            "title_english",
            postgresql_using="gin",
            postgresql_ops={"title_english": "gin_trgm_ops"},
        ),
        Index(
            "ix_anime_entries_title_romaji_trgm",
            "title_romaji",
            postgresql_using="gin",
            postgresql_ops={"title_romaji": "gin_trgm_ops"},
        ),
        Index(
            "ix_anime_entries_title_native_trgm",
            "title_native",
            postgresql_using="gin",
            postgresql_ops={"title_native": "gin_trgm_ops"},
        ),
    )

    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media.id", ondelete="CASCADE"),
        primary_key=True,
    )
    anilist_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    mal_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    anilist_url: Mapped[str] = mapped_column(String, nullable=False)
    title_english: Mapped[str | None] = mapped_column(String, nullable=True)
    title_romaji: Mapped[str | None] = mapped_column(String, nullable=True)
    title_native: Mapped[str | None] = mapped_column(String, nullable=True)
    synonyms: Mapped[list[str]] = mapped_column(
        ARRAY(String),
        server_default=text("'{}'::varchar[]"),
        nullable=False,
        default=list,
    )
    format: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str | None] = mapped_column(String, nullable=True)
    source: Mapped[str | None] = mapped_column(String, nullable=True)
    country_of_origin: Mapped[str | None] = mapped_column(String, nullable=True)
    season: Mapped[str | None] = mapped_column(String, nullable=True)
    season_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_date: Mapped[str | None] = mapped_column(String, nullable=True)
    end_date: Mapped[str | None] = mapped_column(String, nullable=True)
    episodes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    genres: Mapped[list[str]] = mapped_column(
        ARRAY(String),
        server_default=text("'{}'::varchar[]"),
        nullable=False,
        default=list,
    )
    studios: Mapped[list[str]] = mapped_column(
        ARRAY(String),
        server_default=text("'{}'::varchar[]"),
        nullable=False,
        default=list,
    )
    synopsis: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_image: Mapped[str | None] = mapped_column(String, nullable=True)
    banner_image: Mapped[str | None] = mapped_column(String, nullable=True)
    cover_color: Mapped[str | None] = mapped_column(String, nullable=True)
    is_adult: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        nullable=False,
        default=False,
    )
    anilist_average_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    anilist_popularity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_airing_episode: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_airing_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class AnimeTag(Base):
    """Tag associated with an anime entry."""

    __tablename__ = "anime_tags"

    anilist_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("anime_entries.anilist_id", ondelete="CASCADE"),
        primary_key=True,
    )
    tag: Mapped[str] = mapped_column(String, primary_key=True)
    category: Mapped[str | None] = mapped_column(String, nullable=True)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_spoiler: Mapped[bool] = mapped_column(
        Boolean,
        server_default=text("false"),
        nullable=False,
        default=False,
    )


class AnimeRelation(Base):
    """Directed relation between two AniList anime entries."""

    __tablename__ = "anime_relations"

    anilist_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("anime_entries.anilist_id", ondelete="CASCADE"),
        primary_key=True,
    )
    related_anilist_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    relation_type: Mapped[str] = mapped_column(String, primary_key=True)


class AnimeRecommendation(Base):
    """Community recommendation link between two AniList anime entries."""

    __tablename__ = "anime_recommendations"

    anilist_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("anime_entries.anilist_id", ondelete="CASCADE"),
        primary_key=True,
    )
    rec_anilist_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rating: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
        nullable=False,
        default=0,
    )


class MalStat(Base):
    """MyAnimeList score and member count synced via MAL API v2."""

    __tablename__ = "mal_stats"

    mal_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    score: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    members: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
        nullable=False,
        default=0,
    )
    mal_url: Mapped[str] = mapped_column(String, nullable=False)
    refreshed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class AniBridgeDatasetMeta(Base):
    """Metadata row for the currently imported AniBridge dataset."""

    __tablename__ = "anibridge_dataset_meta"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_anibridge_dataset_meta_singleton"),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        server_default=text("1"),
        default=1,
    )
    schema_version: Mapped[str] = mapped_column(String, nullable=False)
    dataset_version: Mapped[str] = mapped_column(String, nullable=False)
    source_url: Mapped[str] = mapped_column(String, nullable=False)
    entry_count: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
        nullable=False,
        default=0,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class AniBridgeMapping(Base):
    """Directional AniBridge mapping edge between anilist and tmdb_show."""

    __tablename__ = "anibridge_mappings"
    __table_args__ = (
        CheckConstraint(
            "source_provider IN ('anilist', 'tmdb_show')",
            name="ck_anibridge_mappings_source_provider",
        ),
        CheckConstraint(
            "target_provider IN ('anilist', 'tmdb_show')",
            name="ck_anibridge_mappings_target_provider",
        ),
        CheckConstraint(
            "source_provider <> target_provider",
            name="ck_anibridge_mappings_cross_provider",
        ),
        CheckConstraint(
            "source_start >= 1 AND (source_end IS NULL OR source_end >= source_start)",
            name="ck_anibridge_mappings_source_bounds",
        ),
        CheckConstraint(
            "ratio IS NULL OR ratio <> 0",
            name="ck_anibridge_mappings_nonzero_ratio",
        ),
        UniqueConstraint(
            "source_descriptor",
            "target_descriptor",
            "source_range_raw",
            "target_range_raw",
            name="uq_anibridge_mappings_edge",
        ),
        Index(
            "ix_anibridge_mappings_source_lookup",
            "source_provider",
            "source_id",
            "source_scope",
        ),
        Index(
            "ix_anibridge_mappings_target_lookup",
            "target_provider",
            "target_id",
            "target_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    source_provider: Mapped[str] = mapped_column(String, nullable=False)
    source_id: Mapped[int] = mapped_column(Integer, nullable=False)
    source_scope: Mapped[str | None] = mapped_column(String, nullable=True)
    source_descriptor: Mapped[str] = mapped_column(String, nullable=False)
    target_provider: Mapped[str] = mapped_column(String, nullable=False)
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)
    target_scope: Mapped[str | None] = mapped_column(String, nullable=True)
    target_descriptor: Mapped[str] = mapped_column(String, nullable=False)
    source_range_raw: Mapped[str] = mapped_column(String, nullable=False)
    target_range_raw: Mapped[str] = mapped_column(String, nullable=False)
    source_start: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_segments: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    ratio: Mapped[int | None] = mapped_column(Integer, nullable=True)
