"""Ingestion run model and lightweight SQLAlchemy table representations for bulk jobs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class IngestionRun(Base):
    """Audit record for catalog data ingestion jobs (DATA_MODEL §5)."""

    __tablename__ = "ingestion_runs"
    __table_args__ = (
        CheckConstraint(
            "source IN ('anilist', 'mal', 'imdb', 'anibridge', 'boardgames')",
            name="ck_ingestion_runs_source",
        ),
        CheckConstraint(
            "status IN ('running', 'done', 'failed')",
            name="ck_ingestion_runs_status",
        ),
        Index("ix_ingestion_runs_started_at", text("started_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    source: Mapped[str] = mapped_column(String, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String,
        server_default=text("'running'"),
        nullable=False,
        default="running",
    )
    counts: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        server_default=text("'{}'::jsonb"),
        nullable=False,
        default=dict,
    )
    log_tail: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


# Lightweight SQLAlchemy table constructs so app.ingestion never imports app.anime or app.tracking
anime_entries_table = sa.table(
    "anime_entries",
    sa.column("media_id", UUID(as_uuid=True)),
    sa.column("anilist_id", sa.Integer),
    sa.column("mal_id", sa.Integer),
    sa.column("anilist_url", sa.String),
    sa.column("title_english", sa.String),
    sa.column("title_romaji", sa.String),
    sa.column("title_native", sa.String),
    sa.column("synonyms", ARRAY(sa.String)),
    sa.column("format", sa.String),
    sa.column("status", sa.String),
    sa.column("source", sa.String),
    sa.column("country_of_origin", sa.String),
    sa.column("season", sa.String),
    sa.column("season_year", sa.Integer),
    sa.column("start_date", sa.String),
    sa.column("end_date", sa.String),
    sa.column("episodes", sa.Integer),
    sa.column("duration_min", sa.Integer),
    sa.column("genres", ARRAY(sa.String)),
    sa.column("studios", ARRAY(sa.String)),
    sa.column("synopsis", sa.Text),
    sa.column("cover_image", sa.String),
    sa.column("banner_image", sa.String),
    sa.column("cover_color", sa.String),
    sa.column("is_adult", sa.Boolean),
    sa.column("anilist_average_score", sa.Integer),
    sa.column("anilist_popularity", sa.Integer),
    sa.column("next_airing_episode", sa.Integer),
    sa.column("next_airing_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)

anime_tags_table = sa.table(
    "anime_tags",
    sa.column("anilist_id", sa.Integer),
    sa.column("tag", sa.String),
    sa.column("category", sa.String),
    sa.column("rank", sa.Integer),
    sa.column("is_spoiler", sa.Boolean),
)

anime_relations_table = sa.table(
    "anime_relations",
    sa.column("anilist_id", sa.Integer),
    sa.column("related_anilist_id", sa.Integer),
    sa.column("relation_type", sa.String),
)

anime_recommendations_table = sa.table(
    "anime_recommendations",
    sa.column("anilist_id", sa.Integer),
    sa.column("rec_anilist_id", sa.Integer),
    sa.column("rating", sa.Integer),
)

mal_stats_table = sa.table(
    "mal_stats",
    sa.column("mal_id", sa.Integer),
    sa.column("score", sa.Numeric(4, 2)),
    sa.column("members", sa.Integer),
    sa.column("mal_url", sa.String),
    sa.column("refreshed_at", sa.DateTime(timezone=True)),
)

library_entries_table = sa.table(
    "library_entries",
    sa.column("media_id", UUID(as_uuid=True)),
    sa.column("is_followed", sa.Boolean),
)

anibridge_dataset_meta_table = sa.table(
    "anibridge_dataset_meta",
    sa.column("id", sa.Integer),
    sa.column("schema_version", sa.String),
    sa.column("dataset_version", sa.String),
    sa.column("source_url", sa.String),
    sa.column("entry_count", sa.Integer),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)

anibridge_mappings_table = sa.table(
    "anibridge_mappings",
    sa.column("id", UUID(as_uuid=True)),
    sa.column("source_provider", sa.String),
    sa.column("source_id", sa.Integer),
    sa.column("source_scope", sa.String),
    sa.column("source_descriptor", sa.String),
    sa.column("target_provider", sa.String),
    sa.column("target_id", sa.Integer),
    sa.column("target_scope", sa.String),
    sa.column("target_descriptor", sa.String),
    sa.column("source_range_raw", sa.String),
    sa.column("target_range_raw", sa.String),
    sa.column("source_start", sa.Integer),
    sa.column("source_end", sa.Integer),
    sa.column("target_segments", JSONB),
    sa.column("ratio", sa.Integer),
)
