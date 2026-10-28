"""Drop rec_dismissals table

Revision ID: 0009_drop_rec_dismissals
Revises: 0008_anibridge_mappings
Create Date: 2026-10-28 01:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0009_drop_rec_dismissals"
down_revision: str | None = "0008_anibridge_mappings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Drop rec_dismissals index and table
    op.drop_index("ix_rec_dismissals_user_dismissed_at", table_name="rec_dismissals")
    op.drop_table("rec_dismissals")


def downgrade() -> None:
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
