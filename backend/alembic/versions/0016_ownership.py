"""Owned and wishlist for books, board games and video games (S-18, R103)

Revision ID: 0016_ownership
Revises: 0015_service_sync
Create Date: 2026-12-26 09:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016_ownership"
down_revision: str | None = "0015_service_sync"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "library_entries",
        sa.Column("ownership", sa.String(), server_default=sa.text("'none'"), nullable=False),
    )
    op.create_check_constraint(
        "ck_library_entries_ownership",
        "library_entries",
        "ownership IN ('none', 'owned', 'wishlist')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_library_entries_ownership", "library_entries", type_="check")
    op.drop_column("library_entries", "ownership")
