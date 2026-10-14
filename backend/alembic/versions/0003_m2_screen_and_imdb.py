"""M2: Screen catalog (TMDB stored titles, overrides, external cache) and IMDb tables.

Revision ID: 0003_m2_screen_and_imdb
Revises: 0002_m1_anime_data
Create Date: 2026-10-14 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_m2_screen_and_imdb"
down_revision: str | None = "0002_m1_anime_data"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # -------------------------------------------------------------------------
    # 1. Screen Catalog Tables (DATA_MODEL §3)
    # -------------------------------------------------------------------------
    op.create_table(
        "movies",
        sa.Column(
            "media_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("media.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("tmdb_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("imdb_id", sa.String(), nullable=True),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("original_language", sa.String(), nullable=True),
        sa.Column("overview", sa.Text(), nullable=True),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("runtime", sa.Integer(), nullable=True),
        sa.Column(
            "genres",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "keywords",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "countries",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("poster_path", sa.String(), nullable=True),
        sa.Column("backdrop_path", sa.String(), nullable=True),
        sa.Column("vote_average", sa.Numeric(4, 2), nullable=True),
        sa.Column("vote_count", sa.Integer(), nullable=True),
        sa.Column(
            "credits",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_movies_imdb_id", "movies", ["imdb_id"])

    op.create_table(
        "shows",
        sa.Column(
            "media_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("media.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("tmdb_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("imdb_id", sa.String(), nullable=True),
        sa.Column("tvdb_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("original_language", sa.String(), nullable=True),
        sa.Column(
            "origin_country",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("overview", sa.Text(), nullable=True),
        sa.Column("first_air_date", sa.Date(), nullable=True),
        sa.Column("last_air_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column(
            "networks",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "genres",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "keywords",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("poster_path", sa.String(), nullable=True),
        sa.Column("backdrop_path", sa.String(), nullable=True),
        sa.Column("vote_average", sa.Numeric(4, 2), nullable=True),
        sa.Column("vote_count", sa.Integer(), nullable=True),
        sa.Column(
            "credits",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("next_episode_air_date", sa.Date(), nullable=True),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_shows_imdb_id", "shows", ["imdb_id"])

    op.create_table(
        "seasons",
        sa.Column(
            "show_media_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shows.media_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("season_number", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=True),
        sa.Column("air_date", sa.Date(), nullable=True),
        sa.Column("episode_count", sa.Integer(), nullable=True),
        sa.Column("poster_path", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("show_media_id", "season_number", name="pk_seasons"),
    )

    op.create_table(
        "episodes",
        sa.Column(
            "show_media_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("shows.media_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("season_number", sa.Integer(), nullable=False),
        sa.Column("episode_number", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=True),
        sa.Column("air_date", sa.Date(), nullable=True),
        sa.Column("runtime", sa.Integer(), nullable=True),
        sa.Column("vote_average", sa.Numeric(4, 2), nullable=True),
        sa.PrimaryKeyConstraint(
            "show_media_id",
            "season_number",
            "episode_number",
            name="pk_episodes",
        ),
    )

    op.create_table(
        "tmdb_overrides",
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("tmdb_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("kind", "tmdb_id", name="pk_tmdb_overrides"),
        sa.CheckConstraint("kind IN ('movie', 'tv')", name="ck_tmdb_overrides_kind"),
        sa.CheckConstraint(
            "action IN ('force_show', 'force_hide')",
            name="ck_tmdb_overrides_action",
        ),
    )

    op.create_table(
        "tmdb_external",
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("tmdb_id", sa.Integer(), nullable=False),
        sa.Column("imdb_id", sa.String(), nullable=True),
        sa.Column("has_anime_keyword", sa.Boolean(), nullable=True),
        sa.Column(
            "checked_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("kind", "tmdb_id", name="pk_tmdb_external"),
        sa.CheckConstraint("kind IN ('movie', 'tv')", name="ck_tmdb_external_kind"),
    )
    op.create_index("ix_tmdb_external_imdb_id", "tmdb_external", ["imdb_id"])

    # -------------------------------------------------------------------------
    # 2. IMDb Tables (DATA_MODEL §5)
    # -------------------------------------------------------------------------
    op.create_table(
        "imdb_ratings",
        sa.Column("tconst", sa.String(), primary_key=True),
        sa.Column("rating", sa.Numeric(3, 1), nullable=False),
        sa.Column("votes", sa.Integer(), nullable=False),
    )

    op.create_table(
        "imdb_titles",
        sa.Column(
            "tconst",
            sa.String(),
            sa.ForeignKey("imdb_ratings.tconst", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("section", sa.String(), nullable=False),
        sa.Column("title_type", sa.String(), nullable=False),
        sa.Column("primary_title", sa.String(), nullable=False),
        sa.Column("original_title", sa.String(), nullable=True),
        sa.Column("start_year", sa.Integer(), nullable=True),
        sa.Column("end_year", sa.Integer(), nullable=True),
        sa.Column("runtime_min", sa.Integer(), nullable=True),
        sa.Column(
            "genres",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "is_adult",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("rating", sa.Numeric(3, 1), nullable=False),
        sa.Column("votes", sa.Integer(), nullable=False),
        sa.Column("wr", sa.Numeric(4, 2), nullable=True),
        sa.CheckConstraint("section IN ('movie', 'tv')", name="ck_imdb_titles_section"),
    )
    op.create_index(
        "ix_imdb_titles_section_start_year",
        "imdb_titles",
        ["section", "start_year", "tconst"],
    )
    op.create_index(
        "ix_imdb_titles_section_wr_desc",
        "imdb_titles",
        ["section", sa.text("wr DESC NULLS LAST"), "tconst"],
    )
    op.create_index(
        "ix_imdb_titles_section_votes_desc",
        "imdb_titles",
        ["section", sa.text("votes DESC NULLS LAST"), "tconst"],
    )
    op.create_index(
        "ix_imdb_titles_section_rating_desc",
        "imdb_titles",
        ["section", sa.text("rating DESC NULLS LAST"), "tconst"],
    )
    op.create_index(
        "ix_imdb_titles_genres_gin",
        "imdb_titles",
        ["genres"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_imdb_titles_primary_title_trgm",
        "imdb_titles",
        ["primary_title"],
        postgresql_using="gin",
        postgresql_ops={"primary_title": "gin_trgm_ops"},
    )

    op.create_table(
        "imdb_episodes",
        sa.Column("tconst", sa.String(), primary_key=True),
        sa.Column("parent_tconst", sa.String(), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("episode", sa.Integer(), nullable=False),
    )
    op.create_index(
        "ix_imdb_episodes_parent_season_ep",
        "imdb_episodes",
        ["parent_tconst", "season", "episode"],
    )

    op.create_table(
        "imdb_tmdb_map",
        sa.Column("tconst", sa.String(), primary_key=True),
        sa.Column("tmdb_id", sa.Integer(), nullable=True),
        sa.Column("tmdb_kind", sa.String(), nullable=True),
        sa.Column("poster_path", sa.String(), nullable=True),
        sa.Column(
            "is_anime",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "checked_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "tmdb_kind IS NULL OR tmdb_kind IN ('movie', 'tv')",
            name="ck_imdb_tmdb_map_kind",
        ),
    )


def downgrade() -> None:
    op.drop_table("imdb_tmdb_map")
    op.drop_index("ix_imdb_episodes_parent_season_ep", table_name="imdb_episodes")
    op.drop_table("imdb_episodes")
    op.drop_index("ix_imdb_titles_primary_title_trgm", table_name="imdb_titles")
    op.drop_index("ix_imdb_titles_genres_gin", table_name="imdb_titles")
    op.drop_index("ix_imdb_titles_section_rating_desc", table_name="imdb_titles")
    op.drop_index("ix_imdb_titles_section_votes_desc", table_name="imdb_titles")
    op.drop_index("ix_imdb_titles_section_wr_desc", table_name="imdb_titles")
    op.drop_index("ix_imdb_titles_section_start_year", table_name="imdb_titles")
    op.drop_table("imdb_titles")
    op.drop_table("imdb_ratings")
    op.drop_index("ix_tmdb_external_imdb_id", table_name="tmdb_external")
    op.drop_table("tmdb_external")
    op.drop_table("tmdb_overrides")
    op.drop_table("episodes")
    op.drop_table("seasons")
    op.drop_index("ix_shows_imdb_id", table_name="shows")
    op.drop_table("shows")
    op.drop_index("ix_movies_imdb_id", table_name="movies")
    op.drop_table("movies")
