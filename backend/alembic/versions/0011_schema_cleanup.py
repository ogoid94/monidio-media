"""Drop legacy columns and sync lookup/trigram indexes (R65)

Revision ID: 0011_schema_cleanup
Revises: 0010_imdb_tmdb_map_vote_avg
Create Date: 2026-10-29 00:40:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0011_schema_cleanup"
down_revision: str | None = "0010_imdb_tmdb_map_vote_avg"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Drop obsolete M6 / pre-revamp columns (R61, R64, R65)
    op.drop_column("users", "data_version")
    op.drop_column("user_settings", "theme")
    op.drop_column("user_settings", "default_page")
    op.drop_column("media", "data_version")

    # 2. Align list_items ordering index with ORDER BY position ASC, media_id ASC
    op.drop_index("ix_list_items_list_position", table_name="list_items")
    op.create_index(
        "ix_list_items_list_position",
        "list_items",
        ["list_id", "position", "media_id"],
    )

    # 3. Add missing lookup and trigram GIN indexes
    op.create_index(
        "ix_shows_tvdb_id",
        "shows",
        ["tvdb_id"],
        postgresql_where=sa.text("tvdb_id IS NOT NULL"),
    )
    op.create_index(
        "ix_imdb_tmdb_map_tmdb_lookup",
        "imdb_tmdb_map",
        ["tmdb_kind", "tmdb_id"],
        postgresql_where=sa.text("tmdb_id IS NOT NULL"),
    )
    op.create_index(
        "ix_anime_entries_title_native_trgm",
        "anime_entries",
        ["title_native"],
        postgresql_using="gin",
        postgresql_ops={"title_native": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_imdb_titles_original_title_trgm",
        "imdb_titles",
        ["original_title"],
        postgresql_using="gin",
        postgresql_ops={"original_title": "gin_trgm_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_imdb_titles_original_title_trgm", table_name="imdb_titles")
    op.drop_index("ix_anime_entries_title_native_trgm", table_name="anime_entries")
    op.drop_index("ix_imdb_tmdb_map_tmdb_lookup", table_name="imdb_tmdb_map")
    op.drop_index("ix_shows_tvdb_id", table_name="shows")

    op.drop_index("ix_list_items_list_position", table_name="list_items")
    op.create_index(
        "ix_list_items_list_position",
        "list_items",
        ["list_id", "position", "added_at"],
    )

    op.add_column(
        "media",
        sa.Column(
            "data_version",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
    )
    op.add_column(
        "user_settings",
        sa.Column(
            "default_page",
            sa.String(),
            server_default=sa.text("'/anime'"),
            nullable=False,
        ),
    )
    op.add_column(
        "user_settings",
        sa.Column(
            "theme",
            sa.String(),
            server_default=sa.text("'system'"),
            nullable=False,
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "data_version",
            sa.BigInteger(),
            server_default=sa.text("1"),
            nullable=False,
        ),
    )
