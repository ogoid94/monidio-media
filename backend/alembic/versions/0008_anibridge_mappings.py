"""Add AniBridge dataset metadata and directional episode mappings

Revision ID: 0008_anibridge_mappings
Revises: 0007_drop_anime_airing_state
Create Date: 2026-10-19 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0008_anibridge_mappings"
down_revision: str | None = "0007_drop_anime_airing_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Single-row dataset metadata table
    op.create_table(
        "anibridge_dataset_meta",
        sa.Column("id", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("schema_version", sa.String(), nullable=False),
        sa.Column("dataset_version", sa.String(), nullable=False),
        sa.Column("source_url", sa.String(), nullable=False),
        sa.Column("entry_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("id = 1", name="ck_anibridge_dataset_meta_singleton"),
        sa.PrimaryKeyConstraint("id", name="pk_anibridge_dataset_meta"),
    )

    # 2. Directional AniBridge mappings table (anilist <-> tmdb_show)
    op.create_table(
        "anibridge_mappings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("source_provider", sa.String(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("source_scope", sa.String(), nullable=True),
        sa.Column("source_descriptor", sa.String(), nullable=False),
        sa.Column("target_provider", sa.String(), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("target_scope", sa.String(), nullable=True),
        sa.Column("target_descriptor", sa.String(), nullable=False),
        sa.Column("source_range_raw", sa.String(), nullable=False),
        sa.Column("target_range_raw", sa.String(), nullable=False),
        sa.Column("source_start", sa.Integer(), nullable=False),
        sa.Column("source_end", sa.Integer(), nullable=True),
        sa.Column(
            "target_segments",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("ratio", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "source_provider IN ('anilist', 'tmdb_show')",
            name="ck_anibridge_mappings_source_provider",
        ),
        sa.CheckConstraint(
            "target_provider IN ('anilist', 'tmdb_show')",
            name="ck_anibridge_mappings_target_provider",
        ),
        sa.CheckConstraint(
            "source_provider <> target_provider",
            name="ck_anibridge_mappings_cross_provider",
        ),
        sa.CheckConstraint(
            "source_start >= 1 AND (source_end IS NULL OR source_end >= source_start)",
            name="ck_anibridge_mappings_source_bounds",
        ),
        sa.CheckConstraint(
            "ratio IS NULL OR ratio <> 0",
            name="ck_anibridge_mappings_nonzero_ratio",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_anibridge_mappings"),
        sa.UniqueConstraint(
            "source_descriptor",
            "target_descriptor",
            "source_range_raw",
            "target_range_raw",
            name="uq_anibridge_mappings_edge",
        ),
    )
    op.create_index(
        "ix_anibridge_mappings_source_lookup",
        "anibridge_mappings",
        ["source_provider", "source_id", "source_scope"],
    )
    op.create_index(
        "ix_anibridge_mappings_target_lookup",
        "anibridge_mappings",
        ["target_provider", "target_id", "target_scope"],
    )

    # 3. Allow 'anibridge' in ingestion_runs.source
    op.drop_constraint("ck_ingestion_runs_source", "ingestion_runs", type_="check")
    op.create_check_constraint(
        "ck_ingestion_runs_source",
        "ingestion_runs",
        "source IN ('anilist', 'mal', 'imdb', 'anibridge')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM jobs WHERE type = 'anibridge_sync';")
    op.execute("DELETE FROM ingestion_runs WHERE source = 'anibridge';")
    op.drop_constraint("ck_ingestion_runs_source", "ingestion_runs", type_="check")
    op.create_check_constraint(
        "ck_ingestion_runs_source",
        "ingestion_runs",
        "source IN ('anilist', 'mal', 'imdb')",
    )
    op.drop_index("ix_anibridge_mappings_target_lookup", table_name="anibridge_mappings")
    op.drop_index("ix_anibridge_mappings_source_lookup", table_name="anibridge_mappings")
    op.drop_table("anibridge_mappings")
    op.drop_table("anibridge_dataset_meta")
