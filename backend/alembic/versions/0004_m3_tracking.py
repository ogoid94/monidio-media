"""M3 tracking: ratings and list_items tables

Revision ID: 0004_m3_tracking
Revises: 0003_m2_screen_and_imdb
Create Date: 2026-10-15 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004_m3_tracking"
down_revision: str | None = "0003_m2_screen_and_imdb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. ratings table (DATA_MODEL §6)
    op.create_table(
        "ratings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("media_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("season_number", sa.Integer(), nullable=True),
        sa.Column("episode_number", sa.Integer(), nullable=True),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column(
            "rated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "source",
            sa.String(),
            server_default=sa.text("'app'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("rating BETWEEN 1 AND 10", name="ck_ratings_rating_range"),
        sa.CheckConstraint(
            "source IN ('app', 'trakt', 'mal')",
            name="ck_ratings_source",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_ratings_user_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["media_id"],
            ["media.id"],
            name="fk_ratings_media_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ratings"),
        sa.UniqueConstraint(
            "user_id",
            "media_id",
            "season_number",
            "episode_number",
            name="uq_ratings_user_media_position",
            postgresql_nulls_not_distinct=True,
        ),
    )

    # 2. list_items table (DATA_MODEL §6)
    op.create_table(
        "list_items",
        sa.Column("list_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("media_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "position",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["list_id"],
            ["lists.id"],
            name="fk_list_items_list_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["media_id"],
            ["media.id"],
            name="fk_list_items_media_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("list_id", "media_id", name="pk_list_items"),
    )
    op.create_index(
        "ix_list_items_list_position",
        "list_items",
        ["list_id", "position", "added_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_list_items_list_position", table_name="list_items")
    op.drop_table("list_items")
    op.drop_table("ratings")
