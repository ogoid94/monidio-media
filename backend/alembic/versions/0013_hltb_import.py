"""HowLongToBeat imports (R92)

Revision ID: 0013_hltb_import
Revises: 0012_books_boardgames_games
Create Date: 2026-12-24 22:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0013_hltb_import"
down_revision: str | None = "0012_books_boardgames_games"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TRACKING_TABLES = ("watch_events", "ratings")
IMPORT_TABLES = ("import_runs", "user_source_sync")


def _set_sources(table: str, sources: str) -> None:
    name = f"ck_{table}_source"
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, f"source IN ({sources})")


def upgrade() -> None:
    for table in TRACKING_TABLES:
        _set_sources(table, "'app', 'trakt', 'mal', 'hltb'")
    for table in IMPORT_TABLES:
        _set_sources(table, "'trakt', 'mal', 'hltb'")


def downgrade() -> None:
    # The imported history and ratings stay, as if they had been entered in the app
    op.execute("UPDATE ratings SET source = 'app' WHERE source = 'hltb'")
    op.execute(
        "DELETE FROM watch_events h USING watch_events a WHERE h.source = 'hltb' "
        "AND a.source = 'app' AND a.user_id = h.user_id AND a.media_id = h.media_id "
        "AND a.watched_at IS NOT DISTINCT FROM h.watched_at AND a.play_index = h.play_index"
    )
    op.execute("UPDATE watch_events SET source = 'app' WHERE source = 'hltb'")
    for table in IMPORT_TABLES:
        op.execute(f"DELETE FROM {table} WHERE source = 'hltb'")  # noqa: S608
        _set_sources(table, "'trakt', 'mal'")
    for table in TRACKING_TABLES:
        _set_sources(table, "'app', 'trakt', 'mal'")
