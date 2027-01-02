"""Tracking domain service facade: library, watch events, ratings, lists, and progress."""

from __future__ import annotations

from app.tracking.episodes import (
    decode_tracking_cursor,
    encode_tracking_cursor,
    is_media_unreleased,
    validate_position,
)
from app.tracking.export import export_user_data, export_user_library_csv
from app.tracking.library import (
    bulk_library_action,
    delete_library_entry,
    list_library_entries,
    pick_random_library_entry,
    quick_upsert_library_entry,
    reconcile_followed_completed_entries,
    summarize_library,
    upsert_library_entry,
)
from app.tracking.lists import (
    add_item_to_list,
    bulk_remove_list_items,
    create_custom_list,
    delete_custom_list,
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
    bulk_record_watch_events,
    delete_watch_event,
    list_watch_events,
    record_full_title_watch,
    record_watch_event,
    unwatch_media_positions,
    update_watch_event_date,
)

__all__ = [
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
    "export_user_data",
    "export_user_library_csv",
    "get_library_time_left",
    "get_media_tracking_state",
    "is_media_unreleased",
    "list_items_in_list",
    "list_library_entries",
    "list_user_lists",
    "list_watch_events",
    "pick_random_library_entry",
    "quick_upsert_library_entry",
    "reconcile_followed_completed_entries",
    "record_full_title_watch",
    "record_watch_event",
    "remove_item_from_list",
    "reorder_list_items",
    "summarize_library",
    "unwatch_media_positions",
    "update_custom_list",
    "update_watch_event_date",
    "upsert_library_entry",
    "upsert_rating",
    "validate_position",
]
