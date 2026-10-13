"""M0 scaffold initial migration

Revision ID: 0001_m0_scaffold
Revises:
Create Date: 2026-10-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_m0_scaffold"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Enable pg_trgm extension
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")

    # 2. users table
    op.create_table(
        "users",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("cf_sub", sa.String(), nullable=True),
        sa.Column("display_name", sa.String(), nullable=True),
        sa.Column("is_disabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("data_version", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    # 3. user_settings table
    op.create_table(
        "user_settings",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("show_adult", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("timezone", sa.String(), server_default=sa.text("'Europe/Zurich'"), nullable=False),
        sa.Column("preferences", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("theme", sa.String(), server_default=sa.text("'system'"), nullable=False),
        sa.Column("default_page", sa.String(), server_default=sa.text("'/anime'"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_user_settings_user_id", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", name="pk_user_settings"),
    )

    # 4. jobs table
    op.create_table(
        "jobs",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("type", sa.String(), nullable=False),
        sa.Column("lane", sa.String(), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("status", sa.String(), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("run_after", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_token", sa.UUID(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="ck_jobs_status"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name="fk_jobs_created_by", ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
    )
    op.create_index(
        "uq_jobs_active_type",
        "jobs",
        ["type"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running') AND type <> 'import_file'"),
    )
    op.create_index("ix_jobs_claim", "jobs", ["status", "run_after", "id"])

    # 5. backup_runs table
    op.create_table(
        "backup_runs",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(), server_default=sa.text("'running'"), nullable=False),
        sa.Column("file_name", sa.String(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('running', 'done', 'failed')", name="ck_backup_runs_status"),
        sa.PrimaryKeyConstraint("id", name="pk_backup_runs"),
    )
    op.create_index("ix_backup_runs_started_at", "backup_runs", [sa.text("started_at DESC")])

    # 6. media table
    op.create_table(
        "media",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column("release_year", sa.Integer(), nullable=True),
        sa.Column("tmdb_id", sa.Integer(), nullable=True),
        sa.Column("imdb_id", sa.String(), nullable=True),
        sa.Column("anilist_id", sa.Integer(), nullable=True),
        sa.Column("mal_id", sa.Integer(), nullable=True),
        sa.Column("data_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('movie', 'tv', 'anime')", name="ck_media_kind_values"),
        sa.CheckConstraint("(kind = 'anime') = (anilist_id IS NOT NULL)", name="ck_media_anime_anilist"),
        sa.CheckConstraint("(kind <> 'anime') = (tmdb_id IS NOT NULL)", name="ck_media_screen_tmdb"),
        sa.PrimaryKeyConstraint("id", name="pk_media"),
        sa.UniqueConstraint("kind", "tmdb_id", name="uq_media_kind_tmdb_id"),
        sa.UniqueConstraint("anilist_id", name="uq_media_anilist_id"),
    )
    op.create_index("ix_media_imdb_id", "media", ["imdb_id"], postgresql_where=sa.text("imdb_id IS NOT NULL"))
    op.create_index("ix_media_mal_id", "media", ["mal_id"], postgresql_where=sa.text("mal_id IS NOT NULL"))

    # 7. lists table
    op.create_table(
        "lists",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("kind", sa.String(), server_default=sa.text("'custom'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('custom', 'favourites')", name="ck_lists_kind"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_lists_user_id", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_lists"),
    )
    op.create_index(
        "uq_lists_user_favourites",
        "lists",
        ["user_id", "kind"],
        unique=True,
        postgresql_where=sa.text("kind = 'favourites'"),
    )
    op.create_index("ix_lists_user_id", "lists", ["user_id"])

    # 8. library_entries table
    op.create_table(
        "library_entries",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("media_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("is_followed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status_updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("notes_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('watching', 'completed', 'plan_to_watch', 'dropped')", name="ck_library_entries_status"),
        sa.ForeignKeyConstraint(["media_id"], ["media.id"], name="fk_library_entries_media_id", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_library_entries_user_id", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_library_entries"),
        sa.UniqueConstraint("user_id", "media_id", name="uq_library_entries_user_media"),
    )
    op.create_index(
        "ix_library_entries_user_status_updated",
        "library_entries",
        ["user_id", "status", sa.text("updated_at DESC")],
    )
    op.create_index(
        "ix_library_entries_user_followed",
        "library_entries",
        ["user_id"],
        postgresql_where=sa.text("is_followed = true"),
    )

    # 9. watch_events table
    op.create_table(
        "watch_events",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("media_id", sa.UUID(), nullable=False),
        sa.Column("season_number", sa.Integer(), nullable=True),
        sa.Column("episode_number", sa.Integer(), nullable=True),
        sa.Column("watched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("play_index", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("source", sa.String(), server_default=sa.text("'app'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("source IN ('app', 'trakt', 'mal')", name="ck_watch_events_source"),
        sa.ForeignKeyConstraint(["media_id"], ["media.id"], name="fk_watch_events_media_id", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_watch_events_user_id", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_watch_events"),
        sa.UniqueConstraint(
            "user_id", "media_id", "season_number", "episode_number", "watched_at", "play_index", "source",
            name="uq_watch_events_dedupe",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("ix_watch_events_user_watched_at", "watch_events", ["user_id", sa.text("watched_at DESC NULLS LAST")])


def downgrade() -> None:
    op.drop_table("watch_events")
    op.drop_table("library_entries")
    op.drop_table("lists")
    op.drop_table("media")
    op.drop_table("backup_runs")
    op.drop_table("jobs")
    op.drop_table("user_settings")
    op.drop_table("users")
    op.execute("DROP EXTENSION IF EXISTS pg_trgm;")
