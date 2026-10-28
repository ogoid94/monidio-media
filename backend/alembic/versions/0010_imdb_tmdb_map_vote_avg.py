"""Add tmdb_vote_average to imdb_tmdb_map

Revision ID: 0010_imdb_tmdb_map_vote_avg
Revises: 0009_drop_rec_dismissals
Create Date: 2026-10-28 20:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_imdb_tmdb_map_vote_avg"
down_revision: str | None = "0009_drop_rec_dismissals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "imdb_tmdb_map",
        sa.Column("tmdb_vote_average", sa.Numeric(4, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("imdb_tmdb_map", "tmdb_vote_average")
