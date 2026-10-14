"""M1 anime catalog, airing state, MAL stats, ingestion runs, and anime_view

Revision ID: 0002_m1_anime_data
Revises: 0001_m0_scaffold
Create Date: 2026-10-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_m1_anime_data"
down_revision: str | None = "0001_m0_scaffold"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. ingestion_runs table (DATA_MODEL §5)
    op.create_table(
        "ingestion_runs",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(), server_default=sa.text("'running'"), nullable=False),
        sa.Column(
            "counts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("log_tail", sa.Text(), nullable=True),
        sa.Column("started_by", sa.UUID(), nullable=True),
        sa.CheckConstraint(
            "source IN ('anilist', 'anilist_airing', 'mal', 'imdb')",
            name="ck_ingestion_runs_source",
        ),
        sa.CheckConstraint(
            "status IN ('running', 'done', 'failed')",
            name="ck_ingestion_runs_status",
        ),
        sa.ForeignKeyConstraint(
            ["started_by"],
            ["users.id"],
            name="fk_ingestion_runs_started_by",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ingestion_runs"),
    )
    op.create_index(
        "ix_ingestion_runs_started_at",
        "ingestion_runs",
        [sa.text("started_at DESC")],
    )

    # 2. anime_entries table (DATA_MODEL §4)
    op.create_table(
        "anime_entries",
        sa.Column("media_id", sa.UUID(), nullable=False),
        sa.Column("anilist_id", sa.Integer(), nullable=False),
        sa.Column("mal_id", sa.Integer(), nullable=True),
        sa.Column("anilist_url", sa.String(), nullable=False),
        sa.Column("title_english", sa.String(), nullable=True),
        sa.Column("title_romaji", sa.String(), nullable=True),
        sa.Column("title_native", sa.String(), nullable=True),
        sa.Column(
            "synonyms",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        sa.Column("format", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("source", sa.String(), nullable=True),
        sa.Column("country_of_origin", sa.String(), nullable=True),
        sa.Column("season", sa.String(), nullable=True),
        sa.Column("season_year", sa.Integer(), nullable=True),
        sa.Column("start_date", sa.String(), nullable=True),
        sa.Column("end_date", sa.String(), nullable=True),
        sa.Column("episodes", sa.Integer(), nullable=True),
        sa.Column("duration_min", sa.Integer(), nullable=True),
        sa.Column(
            "genres",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        sa.Column(
            "studios",
            postgresql.ARRAY(sa.String()),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        sa.Column("synopsis", sa.Text(), nullable=True),
        sa.Column("cover_image", sa.String(), nullable=True),
        sa.Column("banner_image", sa.String(), nullable=True),
        sa.Column("cover_color", sa.String(), nullable=True),
        sa.Column("is_adult", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("anilist_average_score", sa.Integer(), nullable=True),
        sa.Column("anilist_popularity", sa.Integer(), nullable=True),
        sa.Column("next_airing_episode", sa.Integer(), nullable=True),
        sa.Column("next_airing_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["media_id"],
            ["media.id"],
            name="fk_anime_entries_media_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("media_id", name="pk_anime_entries"),
        sa.UniqueConstraint("anilist_id", name="uq_anime_entries_anilist_id"),
    )
    op.create_index(
        "ix_anime_entries_mal_id",
        "anime_entries",
        ["mal_id"],
        postgresql_where=sa.text("mal_id IS NOT NULL"),
    )
    op.create_index(
        "ix_anime_entries_season_status",
        "anime_entries",
        ["season_year", "season", "status"],
    )
    op.create_index(
        "ix_anime_entries_score",
        "anime_entries",
        [sa.text("anilist_average_score DESC NULLS LAST"), "anilist_id"],
    )
    op.create_index(
        "ix_anime_entries_popularity",
        "anime_entries",
        [sa.text("anilist_popularity DESC NULLS LAST"), "anilist_id"],
    )
    op.create_index(
        "ix_anime_entries_genres_gin",
        "anime_entries",
        ["genres"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_anime_entries_studios_gin",
        "anime_entries",
        ["studios"],
        postgresql_using="gin",
    )
    op.create_index(
        "ix_anime_entries_title_english_trgm",
        "anime_entries",
        ["title_english"],
        postgresql_using="gin",
        postgresql_ops={"title_english": "gin_trgm_ops"},
    )
    op.create_index(
        "ix_anime_entries_title_romaji_trgm",
        "anime_entries",
        ["title_romaji"],
        postgresql_using="gin",
        postgresql_ops={"title_romaji": "gin_trgm_ops"},
    )

    # 3. anime_tags table
    op.create_table(
        "anime_tags",
        sa.Column("anilist_id", sa.Integer(), nullable=False),
        sa.Column("tag", sa.String(), nullable=False),
        sa.Column("category", sa.String(), nullable=True),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("is_spoiler", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(
            ["anilist_id"],
            ["anime_entries.anilist_id"],
            name="fk_anime_tags_anilist_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("anilist_id", "tag", name="pk_anime_tags"),
    )

    # 4. anime_relations table
    op.create_table(
        "anime_relations",
        sa.Column("anilist_id", sa.Integer(), nullable=False),
        sa.Column("related_anilist_id", sa.Integer(), nullable=False),
        sa.Column("relation_type", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["anilist_id"],
            ["anime_entries.anilist_id"],
            name="fk_anime_relations_anilist_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "anilist_id",
            "related_anilist_id",
            "relation_type",
            name="pk_anime_relations",
        ),
    )

    # 5. anime_recommendations table
    op.create_table(
        "anime_recommendations",
        sa.Column("anilist_id", sa.Integer(), nullable=False),
        sa.Column("rec_anilist_id", sa.Integer(), nullable=False),
        sa.Column("rating", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.ForeignKeyConstraint(
            ["anilist_id"],
            ["anime_entries.anilist_id"],
            name="fk_anime_recommendations_anilist_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("anilist_id", "rec_anilist_id", name="pk_anime_recommendations"),
    )

    # 6. anime_airing_state table
    op.create_table(
        "anime_airing_state",
        sa.Column("anilist_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("episodes", sa.Integer(), nullable=True),
        sa.Column("next_airing_episode", sa.Integer(), nullable=True),
        sa.Column("next_airing_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("start_date", sa.String(), nullable=True),
        sa.Column("end_date", sa.String(), nullable=True),
        sa.Column(
            "refreshed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["anilist_id"],
            ["anime_entries.anilist_id"],
            name="fk_anime_airing_state_anilist_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("anilist_id", name="pk_anime_airing_state"),
    )

    # 7. mal_stats table
    op.create_table(
        "mal_stats",
        sa.Column("mal_id", sa.Integer(), nullable=False),
        sa.Column("score", sa.Numeric(precision=4, scale=2), nullable=True),
        sa.Column("members", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("mal_url", sa.String(), nullable=False),
        sa.Column(
            "refreshed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("mal_id", name="pk_mal_stats"),
    )

    # 8. anime_view SQL view (DATA_MODEL §4 airing precedence + MAL join)
    op.execute(
        """
        CREATE OR REPLACE VIEW anime_view AS
        SELECT
            ae.media_id,
            ae.anilist_id,
            ae.mal_id,
            ae.anilist_url,
            ae.title_english,
            ae.title_romaji,
            ae.title_native,
            COALESCE(ae.title_english, ae.title_romaji, ae.title_native) AS display_title,
            ae.synonyms,
            ae.format,
            CASE
                WHEN aas.anilist_id IS NOT NULL THEN aas.status
                ELSE ae.status
            END AS status,
            ae.source,
            ae.country_of_origin,
            ae.season,
            ae.season_year,
            COALESCE(aas.start_date, ae.start_date) AS start_date,
            COALESCE(aas.end_date, ae.end_date) AS end_date,
            COALESCE(aas.episodes, ae.episodes) AS episodes,
            ae.duration_min,
            ae.genres,
            ae.studios,
            ae.synopsis,
            ae.cover_image,
            ae.banner_image,
            ae.cover_color,
            ae.is_adult,
            ae.anilist_average_score,
            ae.anilist_popularity,
            COALESCE(aas.next_airing_episode, ae.next_airing_episode) AS next_airing_episode,
            COALESCE(aas.next_airing_at, ae.next_airing_at) AS next_airing_at,
            ae.updated_at,
            ms.score AS mal_score,
            ms.members AS mal_members,
            COALESCE(
                ms.mal_url,
                CASE
                    WHEN ae.mal_id IS NOT NULL
                    THEN 'https://myanimelist.net/anime/' || ae.mal_id::text
                    ELSE NULL
                END
            ) AS mal_url
        FROM anime_entries ae
        LEFT JOIN anime_airing_state aas ON aas.anilist_id = ae.anilist_id
        LEFT JOIN mal_stats ms ON ms.mal_id = ae.mal_id;
        """
    )


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS anime_view;")
    op.drop_table("mal_stats")
    op.drop_table("anime_airing_state")
    op.drop_table("anime_recommendations")
    op.drop_table("anime_relations")
    op.drop_table("anime_tags")
    op.drop_table("anime_entries")
    op.drop_table("ingestion_runs")
