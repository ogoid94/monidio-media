"""Settings of the whole installation: weekly refresh of the anime data (R132)

Revision ID: 0017_app_settings
Revises: 0016_ownership
Create Date: 2027-01-01 15:30:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017_app_settings"
down_revision: str | None = "0016_ownership"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("id", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("weekly_refresh", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("weekly_refresh_by", sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(["weekly_refresh_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("id", name="ck_app_settings_one_row"),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
