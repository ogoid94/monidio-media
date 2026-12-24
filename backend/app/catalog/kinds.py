"""Media kinds and what they have in common. Branch on these instead of on "anything else"."""

from __future__ import annotations

from typing import Literal

type MediaKind = Literal["movie", "tv", "anime", "book", "boardgame", "game"]
type TitleKind = Literal["book", "boardgame", "game"]

SCREEN_KINDS = frozenset({"movie", "tv"})
#: Kinds with watch time (stats, streaks, recap).
WATCHED_KINDS = frozenset({"movie", "tv", "anime"})
#: Kinds tracked only as a whole title, identified by `external_id` in the API (PRD §13).
TITLE_KINDS = frozenset({"book", "boardgame", "game"})
ALL_KINDS = WATCHED_KINDS | TITLE_KINDS
