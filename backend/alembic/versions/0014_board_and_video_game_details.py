"""Board game subdomains, more video game details (R96, R97)

Revision ID: 0014_game_details
Revises: 0013_hltb_import
Create Date: 2026-12-25 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0014_game_details"
down_revision: str | None = "0013_hltb_import"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "boardgames",
        sa.Column(
            "subdomains",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
    )
    op.add_column("boardgames", sa.Column("subdomain_ranks", postgresql.JSONB(), nullable=True))
    op.create_index(
        "ix_boardgames_users_rated",
        "boardgames",
        [sa.text("users_rated DESC NULLS LAST"), "bgg_id"],
    )
    op.create_index(
        "ix_boardgames_subdomains", "boardgames", ["subdomains"], postgresql_using="gin"
    )
    # Without details a stored game counts as outdated and is fetched again
    op.add_column("games", sa.Column("details", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("games", "details")
    op.drop_index("ix_boardgames_subdomains", table_name="boardgames")
    op.drop_index("ix_boardgames_users_rated", table_name="boardgames")
    op.drop_column("boardgames", "subdomain_ranks")
    op.drop_column("boardgames", "subdomains")
