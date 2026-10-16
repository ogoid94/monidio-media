"""M5 trending and discover: rec_dismissals table and additional IMDb sort indexes

Revision ID: 0006_m5_trending_and_discover
Revises: 0005_m4_imports
Create Date: 2026-10-16 10:30:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006_m5_trending_and_discover"
down_revision: str | None = "0005_m4_imports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. rec_dismissals table (DATA_MODEL §6, used in D-7 / D-8)
    op.create_table(
        "rec_dismissals",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("media_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "dismissed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_rec_dismissals_user_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["media_id"],
            ["media.id"],
            name="fk_rec_dismissals_media_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "media_id", name="pk_rec_dismissals"),
    )
    op.create_index(
        "ix_rec_dismissals_user_dismissed_at",
        "rec_dismissals",
        ["user_id", sa.text("dismissed_at DESC")],
    )

    # 2. Additional composite indexes on imdb_titles for runtime and title keyset sorts (D-8)
    op.create_index(
        "ix_imdb_titles_section_runtime_desc",
        "imdb_titles",
        ["section", sa.text("runtime_min DESC NULLS LAST"), "tconst"],
    )
    op.create_index(
        "ix_imdb_titles_section_title_asc",
        "imdb_titles",
        ["section", "primary_title", "tconst"],
    )


def downgrade() -> None:
    op.drop_index("ix_imdb_titles_section_title_asc", table_name="imdb_titles")
    op.drop_index("ix_imdb_titles_section_runtime_desc", table_name="imdb_titles")
    op.drop_index("ix_rec_dismissals_user_dismissed_at", table_name="rec_dismissals")
    op.drop_table("rec_dismissals")
