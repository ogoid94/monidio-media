"""Tracking domain service facade: library, watch events, ratings, lists, and progress."""

from __future__ import annotations

from app.tracking.episodes import (
    decode_tracking_cursor,
    encode_tracking_cursor,
    get_aired_anime_episode_count,
    is_media_unreleased,
    mark_all_regular_episodes_watched,
    resolve_and_ensure_stored,
    validate_position,
)
from app.tracking.export import export_user_data, export_user_library_csv
from app.tracking.library import (
    bulk_library_action,
    delete_library_entry,
    ensure_auto_library_entry,
    fetch_media_metadata_map,
    hydrate_library_entries,
    list_library_entries,
    quick_upsert_library_entry,
    reconcile_followed_completed_entries,
    upsert_library_entry,
)
from app.tracking.lists import (
    add_item_to_list,
    bulk_remove_list_items,
    create_custom_list,
    delete_custom_list,
    get_or_create_favourites_list,
    list_items_in_list,
    list_user_lists,
    remove_item_from_list,
    reorder_list_items,
    update_custom_list,
)
from app.tracking.ratings import delete_rating, upsert_rating
from app.tracking.state import get_media_tracking_state
from app.tracking.time_left import get_library_time_left
from app.tracking.watches import (
    _sync_completion_and_follow_after_watch,
    bulk_record_watch_events,
    delete_watch_event,
    list_watch_events,
    record_full_title_watch,
    record_watch_event,
    unwatch_media_positions,
    update_watch_event_date,
)

# Backwards-compatible internal helper aliases for existing callers/tests
_resolve_and_ensure_stored = resolve_and_ensure_stored
_ensure_auto_library_entry = ensure_auto_library_entry
_fetch_media_metadata_map = fetch_media_metadata_map
_hydrate_library_entries = hydrate_library_entries
_get_aired_anime_episode_count = get_aired_anime_episode_count
_mark_all_regular_episodes_watched = mark_all_regular_episodes_watched

__all__ = [
    "_ensure_auto_library_entry",
    "_fetch_media_metadata_map",
    "_get_aired_anime_episode_count",
    "_hydrate_library_entries",
    "_mark_all_regular_episodes_watched",
    "_resolve_and_ensure_stored",
    "_sync_completion_and_follow_after_watch",
    "add_item_to_list",
    "bulk_library_action",
    "bulk_record_watch_events",
    "bulk_remove_list_items",
    "create_custom_list",
    "decode_tracking_cursor",
    "delete_custom_list",
    "delete_library_entry",
    "delete_rating",
    "delete_watch_event",
    "encode_tracking_cursor",
    "ensure_auto_library_entry",
    "export_user_data",
    "export_user_library_csv",
    "fetch_media_metadata_map",
    "get_aired_anime_episode_count",
    "get_library_time_left",
    "get_media_tracking_state",
    "get_or_create_favourites_list",
    "hydrate_library_entries",
    "is_media_unreleased",
    "list_items_in_list",
    "list_library_entries",
    "list_user_lists",
    "list_watch_events",
    "mark_all_regular_episodes_watched",
    "quick_upsert_library_entry",
    "reconcile_followed_completed_entries",
    "record_full_title_watch",
    "record_watch_event",
    "remove_item_from_list",
    "reorder_list_items",
    "resolve_and_ensure_stored",
    "unwatch_media_positions",
    "update_custom_list",
    "update_watch_event_date",
    "upsert_library_entry",
    "upsert_rating",
    "validate_position",
]
