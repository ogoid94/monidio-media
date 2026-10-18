"""Drop anime_airing_state and simplify anime_view

Revision ID: 0007_drop_anime_airing_state
Revises: 0006_m5_trending_and_discover
Create Date: 2026-10-18 14:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007_drop_anime_airing_state"
down_revision: str | None = "0006_m5_trending_and_discover"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Replace anime_view without anime_airing_state join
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
            ae.status,
            ae.source,
            ae.country_of_origin,
            ae.season,
            ae.season_year,
            ae.start_date,
            ae.end_date,
            ae.episodes,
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
            ae.next_airing_episode,
            ae.next_airing_at,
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
        LEFT JOIN mal_stats ms ON ms.mal_id = ae.mal_id;
        """
    )

    # 2. Drop anime_airing_state table
    op.drop_table("anime_airing_state")

    # 3. Clean up old anilist_airing jobs and ingestion_runs constraint
    op.execute("DELETE FROM jobs WHERE type = 'anilist_airing';")
    op.execute("DELETE FROM ingestion_runs WHERE source = 'anilist_airing';")
    op.drop_constraint("ck_ingestion_runs_source", "ingestion_runs", type_="check")
    op.create_check_constraint(
        "ck_ingestion_runs_source",
        "ingestion_runs",
        "source IN ('anilist', 'mal', 'imdb')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_ingestion_runs_source", "ingestion_runs", type_="check")
    op.create_check_constraint(
        "ck_ingestion_runs_source",
        "ingestion_runs",
        "source IN ('anilist', 'anilist_airing', 'mal', 'imdb')",
    )

    op.create_table(
        "anime_airing_state",
        sa.Column("anilist_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("episodes", sa.Integer(), nullable=True),
        sa.Column("next_airing_episode", sa.Integer(), nullable=True),
        sa.Column("next_airing_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("start_date", sa.String(), nullable=True),
        sa.Column("end_date", sa.String(), nullable=True),
        sa.Column(
            "refreshed_at",
            postgresql.TIMESTAMP(timezone=True),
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
