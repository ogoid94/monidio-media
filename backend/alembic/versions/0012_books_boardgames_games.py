"""Books, board games and video games (R83)

Revision ID: 0012_books_boardgames_games
Revises: 0011_schema_cleanup
Create Date: 2026-12-24 20:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0012_books_boardgames_games"
down_revision: str | None = "0011_schema_cleanup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_KINDS = "('book', 'boardgame', 'game')"
PROVIDERS = (
    ("book", "openlibrary_id", "openlibrary", sa.String()),
    ("boardgame", "bgg_id", "bgg", sa.Integer()),
    ("game", "igdb_id", "igdb", sa.Integer()),
)


def _names(name: str) -> sa.Column[list[str]]:
    return sa.Column(
        name, postgresql.ARRAY(sa.String()), server_default=sa.text("'{}'::text[]"), nullable=False
    )


def _media_id() -> sa.Column[str]:
    return sa.Column(
        "media_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("media.id", ondelete="CASCADE"),
        primary_key=True,
    )


def _timestamp(name: str) -> sa.Column[str]:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, condition)


def upgrade() -> None:
    # 1. Identity
    for _, column, _, column_type in PROVIDERS:
        op.add_column("media", sa.Column(column, column_type, nullable=True))
    _replace_check(
        "media",
        "ck_media_kind_values",
        "kind IN ('movie', 'tv', 'anime', 'book', 'boardgame', 'game')",
    )
    _replace_check(
        "media", "ck_media_screen_tmdb", "(kind IN ('movie', 'tv')) = (tmdb_id IS NOT NULL)"
    )
    for kind, column, provider, _ in PROVIDERS:
        op.create_check_constraint(
            f"ck_media_{kind}_{provider}", "media", f"(kind = '{kind}') = ({column} IS NOT NULL)"
        )
        op.create_unique_constraint(f"uq_media_{column}", "media", [column])

    # 2. Tracking and run history
    op.add_column("library_entries", sa.Column("hours_played", sa.Numeric(7, 1), nullable=True))
    op.add_column("library_entries", sa.Column("platform", sa.String(), nullable=True))
    op.create_check_constraint(
        "ck_library_entries_hours_played", "library_entries", "hours_played >= 0"
    )
    _replace_check(
        "ingestion_runs",
        "ck_ingestion_runs_source",
        "source IN ('anilist', 'mal', 'imdb', 'anibridge', 'boardgames')",
    )

    # 3. Details
    op.create_table(
        "books",
        _media_id(),
        sa.Column("openlibrary_id", sa.String(), nullable=False, unique=True),
        sa.Column("title", sa.String(), nullable=False),
        _names("authors"),
        sa.Column("first_publish_year", sa.Integer(), nullable=True),
        sa.Column("pages", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("cover_id", sa.Integer(), nullable=True),
        _timestamp("fetched_at"),
    )
    op.create_table(
        "games",
        _media_id(),
        sa.Column("igdb_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("first_release_date", sa.Date(), nullable=True),
        _names("genres"),
        _names("platforms"),
        _names("developers"),
        sa.Column("cover_image_id", sa.String(), nullable=True),
        sa.Column("rating", sa.Numeric(4, 1), nullable=True),
        sa.Column("rating_count", sa.Integer(), nullable=True),
        sa.Column("is_adult", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("url", sa.String(), nullable=True),
        _timestamp("fetched_at"),
    )
    op.create_table(
        "boardgames",
        _media_id(),
        sa.Column("bgg_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("alternate_names", sa.Text(), nullable=True),
        sa.Column("release_year", sa.Integer(), nullable=True),
        sa.Column("min_players", sa.Integer(), nullable=True),
        sa.Column("max_players", sa.Integer(), nullable=True),
        sa.Column("best_players", sa.String(), nullable=True),
        sa.Column("min_playtime", sa.Integer(), nullable=True),
        sa.Column("max_playtime", sa.Integer(), nullable=True),
        sa.Column("min_age", sa.Integer(), nullable=True),
        sa.Column("weight", sa.Numeric(3, 2), nullable=True),
        sa.Column("average_rating", sa.Numeric(4, 2), nullable=True),
        sa.Column("geek_rating", sa.Numeric(5, 3), nullable=True),
        sa.Column("users_rated", sa.Integer(), nullable=True),
        sa.Column("overall_rank", sa.Integer(), nullable=True),
        _names("designers"),
        _names("categories"),
        _names("mechanics"),
        sa.Column("short_description", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("image_url", sa.String(), nullable=True),
        _timestamp("updated_at"),
    )
    best_first = sa.text("geek_rating DESC NULLS LAST")
    op.create_index("ix_boardgames_geek_rating", "boardgames", [best_first, "bgg_id"])
    op.create_index("ix_boardgames_year", "boardgames", ["release_year", best_first])
    for column in ("title", "alternate_names"):
        op.create_index(
            f"ix_boardgames_{column}_trgm",
            "boardgames",
            [column],
            postgresql_using="gin",
            postgresql_ops={column: "gin_trgm_ops"},
        )


def downgrade() -> None:
    # The older schema can't hold the new kinds: their titles, history and ratings go with them.
    op.execute(f"DELETE FROM media WHERE kind IN {NEW_KINDS}")  # noqa: S608
    op.execute("DELETE FROM ingestion_runs WHERE source = 'boardgames'")
    for table in ("boardgames", "games", "books"):
        op.drop_table(table)

    _replace_check(
        "ingestion_runs",
        "ck_ingestion_runs_source",
        "source IN ('anilist', 'mal', 'imdb', 'anibridge')",
    )
    op.drop_constraint("ck_library_entries_hours_played", "library_entries", type_="check")
    op.drop_column("library_entries", "platform")
    op.drop_column("library_entries", "hours_played")

    for kind, column, provider, _ in PROVIDERS:
        op.drop_constraint(f"uq_media_{column}", "media", type_="unique")
        op.drop_constraint(f"ck_media_{kind}_{provider}", "media", type_="check")
    _replace_check(
        "media", "ck_media_screen_tmdb", "(kind <> 'anime') = (tmdb_id IS NOT NULL)"
    )
    _replace_check("media", "ck_media_kind_values", "kind IN ('movie', 'tv', 'anime')")
    for _, column, _, _ in PROVIDERS:
        op.drop_column("media", column)
