"""Stremio and Nuvio sync, TVDB and movie mappings of AniBridge (R99, R100)

Revision ID: 0015_service_sync
Revises: 0014_game_details
Create Date: 2026-12-25 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0015_service_sync"
down_revision: str | None = "0014_game_details"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TRACKING_TABLES = ("watch_events", "ratings")
MAPPINGS = "anibridge_mappings"


def _set_sources(table: str, sources: str) -> None:
    name = f"ck_{table}_source"
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, f"source IN ({sources})")


def _set_providers(providers: str) -> None:
    for side in ("source", "target"):
        name = f"ck_{MAPPINGS}_{side}_provider"
        op.drop_constraint(name, MAPPINGS, type_="check")
        op.create_check_constraint(name, MAPPINGS, f"{side}_provider IN ({providers})")


def upgrade() -> None:
    for table in TRACKING_TABLES:
        _set_sources(table, "'app', 'trakt', 'mal', 'hltb', 'stremio', 'nuvio'")
    _set_providers("'anilist', 'tmdb_show', 'tmdb_movie', 'tvdb_show'")

    op.create_table(
        "sync_connections",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("service", sa.String(), nullable=False),
        sa.Column("account_id", sa.String(), nullable=False),
        sa.Column("account_name", sa.String(), nullable=False),
        sa.Column("credentials", postgresql.JSONB(), nullable=False),
        sa.Column("profiles", postgresql.JSONB(), nullable=True),
        sa.Column("profile_id", sa.Integer(), nullable=True),
        sa.Column("send_changes", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("status", sa.String(), server_default="waiting", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("progress", postgresql.JSONB(), nullable=True),
        sa.Column("last_result", postgresql.JSONB(), nullable=True),
        sa.Column("cursor", postgresql.JSONB(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_full_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("service IN ('stremio', 'nuvio')", name="ck_sync_connections_service"),
        sa.CheckConstraint(
            "status IN ('waiting', 'running', 'ok', 'error', 'signed_out', 'choose_profile')",
            name="ck_sync_connections_status",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "service", name="uq_sync_connections_user_service"),
    )
    op.create_table(
        "sync_items",
        sa.Column("connection_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("media_id", sa.UUID(), nullable=True),
        sa.Column("remote_version", sa.BigInteger(), nullable=True),
        sa.Column("in_library", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("plays", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "watched",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("problem", sa.Text(), nullable=True),
        sa.CheckConstraint("kind IN ('movie', 'tv')", name="ck_sync_items_kind"),
        sa.ForeignKeyConstraint(["connection_id"], ["sync_connections.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["media_id"], ["media.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("connection_id", "kind", "external_id"),
    )
    op.create_index("ix_sync_items_media_id", "sync_items", ["media_id"])


def downgrade() -> None:
    op.drop_table("sync_items")
    op.drop_table("sync_connections")

    op.execute(
        "DELETE FROM anibridge_mappings WHERE source_provider IN ('tmdb_movie', 'tvdb_show') "
        "OR target_provider IN ('tmdb_movie', 'tvdb_show')"
    )
    _set_providers("'anilist', 'tmdb_show'")

    # Synced history stays, as if it had been entered in the app
    op.execute("UPDATE ratings SET source = 'app' WHERE source IN ('stremio', 'nuvio')")
    op.execute(
        "DELETE FROM watch_events s USING watch_events a "
        "WHERE s.source IN ('stremio', 'nuvio') "
        "AND (a.source = 'app' OR (a.source = 'nuvio' AND s.source = 'stremio')) "
        "AND a.user_id = s.user_id AND a.media_id = s.media_id "
        "AND a.season_number IS NOT DISTINCT FROM s.season_number "
        "AND a.episode_number IS NOT DISTINCT FROM s.episode_number "
        "AND a.watched_at IS NOT DISTINCT FROM s.watched_at AND a.play_index = s.play_index"
    )
    op.execute("UPDATE watch_events SET source = 'app' WHERE source IN ('stremio', 'nuvio')")
    for table in TRACKING_TABLES:
        _set_sources(table, "'app', 'trakt', 'mal', 'hltb'")
