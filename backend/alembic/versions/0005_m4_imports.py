"""M4 imports: import_runs and user_source_sync tables

Revision ID: 0005_m4_imports
Revises: 0004_m3_tracking
Create Date: 2026-10-16 00:05:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005_m4_imports"
down_revision: str | None = "0004_m3_tracking"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. import_runs table (DATA_MODEL §6)
    op.create_table(
        "import_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("file_name", sa.String(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "counts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "report",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(),
            server_default=sa.text("'queued'"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source IN ('trakt', 'mal')",
            name="ck_import_runs_source",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed')",
            name="ck_import_runs_status",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_import_runs_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_import_runs"),
    )
    op.create_index(
        "ix_import_runs_user_started_at",
        "import_runs",
        ["user_id", sa.text("started_at DESC")],
    )

    # 2. user_source_sync table (DATA_MODEL §6)
    op.create_table(
        "user_source_sync",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("last_import_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source IN ('trakt', 'mal')",
            name="ck_user_source_sync_source",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_source_sync_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "source", name="pk_user_source_sync"),
    )


def downgrade() -> None:
    op.drop_table("user_source_sync")
    op.drop_index("ix_import_runs_user_started_at", table_name="import_runs")
    op.drop_table("import_runs")
