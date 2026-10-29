"""SQLAlchemy models for stored Movies, TV Shows, Overrides, TMDB External Cache, and IMDb."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Movie(Base):
    """Stored movie details (populated only when tracked in library/list/rating/history)."""

    __tablename__ = "movies"

    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media.id", ondelete="CASCADE"),
        primary_key=True,
    )
    tmdb_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    imdb_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    title: Mapped[str] = mapped_column(String, nullable=False)
    original_language: Mapped[str | None] = mapped_column(String, nullable=True)
    overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    runtime: Mapped[int | None] = mapped_column(Integer, nullable=True)
    genres: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    keywords: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    countries: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    poster_path: Mapped[str | None] = mapped_column(String, nullable=True)
    backdrop_path: Mapped[str | None] = mapped_column(String, nullable=True)
    vote_average: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    vote_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    credits: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict, nullable=False
    )
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class Show(Base):
    """Stored TV show details (populated only when tracked in library/list/rating/history)."""

    __tablename__ = "shows"
    __table_args__ = (
        Index(
            "ix_shows_tvdb_id",
            "tvdb_id",
            postgresql_where=text("tvdb_id IS NOT NULL"),
        ),
    )

    media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("media.id", ondelete="CASCADE"),
        primary_key=True,
    )
    tmdb_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    imdb_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    tvdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    original_language: Mapped[str | None] = mapped_column(String, nullable=True)
    origin_country: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_air_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_air_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str | None] = mapped_column(String, nullable=True)
    networks: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    genres: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    keywords: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    poster_path: Mapped[str | None] = mapped_column(String, nullable=True)
    backdrop_path: Mapped[str | None] = mapped_column(String, nullable=True)
    vote_average: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    vote_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    credits: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict, nullable=False
    )
    next_episode_air_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class Season(Base):
    """Stored season metadata for a tracked TV show."""

    __tablename__ = "seasons"
    __table_args__ = (
        PrimaryKeyConstraint("show_media_id", "season_number", name="pk_seasons"),
    )

    show_media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shows.media_id", ondelete="CASCADE"),
        nullable=False,
    )
    season_number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str | None] = mapped_column(String, nullable=True)
    air_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    episode_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    poster_path: Mapped[str | None] = mapped_column(String, nullable=True)


class Episode(Base):
    """Stored episode metadata for a tracked TV show."""

    __tablename__ = "episodes"
    __table_args__ = (
        PrimaryKeyConstraint(
            "show_media_id", "season_number", "episode_number", name="pk_episodes"
        ),
    )

    show_media_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shows.media_id", ondelete="CASCADE"),
        nullable=False,
    )
    season_number: Mapped[int] = mapped_column(Integer, nullable=False)
    episode_number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str | None] = mapped_column(String, nullable=True)
    air_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    runtime: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vote_average: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)


class TmdbOverride(Base):
    """Admin override table to force-show or force-hide TMDB IDs (AN-SEG-3)."""

    __tablename__ = "tmdb_overrides"
    __table_args__ = (
        PrimaryKeyConstraint("kind", "tmdb_id", name="pk_tmdb_overrides"),
        CheckConstraint("kind IN ('movie', 'tv')", name="ck_tmdb_overrides_kind"),
        CheckConstraint(
            "action IN ('force_show', 'force_hide')",
            name="ck_tmdb_overrides_action",
        ),
    )

    kind: Mapped[str] = mapped_column(String, nullable=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class TmdbExternal(Base):
    """Persistent 30-day cache of TMDB external_ids (imdb_id) and anime keyword flag."""

    __tablename__ = "tmdb_external"
    __table_args__ = (
        PrimaryKeyConstraint("kind", "tmdb_id", name="pk_tmdb_external"),
        CheckConstraint("kind IN ('movie', 'tv')", name="ck_tmdb_external_kind"),
        Index("ix_tmdb_external_imdb_id", "imdb_id"),
    )

    kind: Mapped[str] = mapped_column(String, nullable=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)
    imdb_id: Mapped[str | None] = mapped_column(String, nullable=True)
    has_anime_keyword: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class ImdbRating(Base):
    """IMDb rating and vote count for titles with >= IMDB_MIN_VOTES."""

    __tablename__ = "imdb_ratings"

    tconst: Mapped[str] = mapped_column(String, primary_key=True)
    rating: Mapped[Decimal] = mapped_column(Numeric(3, 1), nullable=False)
    votes: Mapped[int] = mapped_column(Integer, nullable=False)


class ImdbTitle(Base):
    """IMDb catalog title row with precomputed weighted rating (wr)."""

    __tablename__ = "imdb_titles"
    __table_args__ = (
        CheckConstraint("section IN ('movie', 'tv')", name="ck_imdb_titles_section"),
        Index(
            "ix_imdb_titles_section_start_year",
            "section",
            "start_year",
            "tconst",
        ),
        Index(
            "ix_imdb_titles_section_wr_desc",
            "section",
            text("wr DESC NULLS LAST"),
            "tconst",
        ),
        Index(
            "ix_imdb_titles_section_votes_desc",
            "section",
            text("votes DESC NULLS LAST"),
            "tconst",
        ),
        Index(
            "ix_imdb_titles_section_rating_desc",
            "section",
            text("rating DESC NULLS LAST"),
            "tconst",
        ),
        Index(
            "ix_imdb_titles_section_runtime_desc",
            "section",
            text("runtime_min DESC NULLS LAST"),
            "tconst",
        ),
        Index(
            "ix_imdb_titles_section_title_asc",
            "section",
            "primary_title",
            "tconst",
        ),
        Index("ix_imdb_titles_genres_gin", "genres", postgresql_using="gin"),
        Index(
            "ix_imdb_titles_primary_title_trgm",
            "primary_title",
            postgresql_using="gin",
            postgresql_ops={"primary_title": "gin_trgm_ops"},
        ),
        Index(
            "ix_imdb_titles_original_title_trgm",
            "original_title",
            postgresql_using="gin",
            postgresql_ops={"original_title": "gin_trgm_ops"},
        ),
    )

    tconst: Mapped[str] = mapped_column(
        String,
        ForeignKey("imdb_ratings.tconst", ondelete="CASCADE"),
        primary_key=True,
    )
    section: Mapped[str] = mapped_column(String, nullable=False)
    title_type: Mapped[str] = mapped_column(String, nullable=False)
    primary_title: Mapped[str] = mapped_column(String, nullable=False)
    original_title: Mapped[str | None] = mapped_column(String, nullable=True)
    start_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    runtime_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    genres: Mapped[list[str]] = mapped_column(
        ARRAY(String), server_default=text("'{}'::text[]"), default=list, nullable=False
    )
    is_adult: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False, nullable=False
    )
    rating: Mapped[Decimal] = mapped_column(Numeric(3, 1), nullable=False)
    votes: Mapped[int] = mapped_column(Integer, nullable=False)
    wr: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)


class ImdbEpisode(Base):
    """IMDb episode mapping linking parent show tconst + (season, episode) to episode tconst."""

    __tablename__ = "imdb_episodes"
    __table_args__ = (
        Index("ix_imdb_episodes_parent_season_ep", "parent_tconst", "season", "episode"),
    )

    tconst: Mapped[str] = mapped_column(String, primary_key=True)
    parent_tconst: Mapped[str] = mapped_column(String, nullable=False)
    season: Mapped[int] = mapped_column(Integer, nullable=False)
    episode: Mapped[int] = mapped_column(Integer, nullable=False)


class ImdbTmdbMap(Base):
    """Cached TMDB /find mapping for IMDb Discover results."""

    __tablename__ = "imdb_tmdb_map"
    __table_args__ = (
        CheckConstraint(
            "tmdb_kind IS NULL OR tmdb_kind IN ('movie', 'tv')",
            name="ck_imdb_tmdb_map_kind",
        ),
        Index(
            "ix_imdb_tmdb_map_tmdb_lookup",
            "tmdb_kind",
            "tmdb_id",
            postgresql_where=text("tmdb_id IS NOT NULL"),
        ),
    )

    tconst: Mapped[str] = mapped_column(String, primary_key=True)
    tmdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tmdb_kind: Mapped[str | None] = mapped_column(String, nullable=True)
    poster_path: Mapped[str | None] = mapped_column(String, nullable=True)
    tmdb_vote_average: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    is_anime: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False, nullable=False
    )
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
