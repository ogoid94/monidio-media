"""Import reconciliation service facade implementing conflict rules, ±1h dedupe, and jobs."""

from __future__ import annotations

from app.imports.job import (
    _job_still_owned,
    get_user_import_run,
    list_user_import_runs,
    run_import_file_job,
)
from app.imports.mal_reconciler import reconcile_mal_export
from app.imports.reconcile_common import (
    _LOCAL_IMPORT_LOCKS,
    ONE_HOUR,
    acquire_user_import_lock,
    get_last_import_at,
    reconcile_library_entry,
    reconcile_rating,
    reconcile_watch_event,
    should_apply_field_change,
    update_last_import_at,
)
from app.imports.trakt_reconciler import reconcile_trakt_export

# Backwards-compatible internal helper aliases for existing callers/tests
_acquire_user_import_lock = acquire_user_import_lock
_should_apply_field_change = should_apply_field_change
_reconcile_watch_event = reconcile_watch_event
_reconcile_library_entry = reconcile_library_entry
_reconcile_rating = reconcile_rating
_get_last_import_at = get_last_import_at
_update_last_import_at = update_last_import_at

__all__ = [
    "ONE_HOUR",
    "_LOCAL_IMPORT_LOCKS",
    "_acquire_user_import_lock",
    "_get_last_import_at",
    "_job_still_owned",
    "_reconcile_library_entry",
    "_reconcile_rating",
    "_reconcile_watch_event",
    "_should_apply_field_change",
    "_update_last_import_at",
    "acquire_user_import_lock",
    "get_last_import_at",
    "get_user_import_run",
    "list_user_import_runs",
    "reconcile_library_entry",
    "reconcile_mal_export",
    "reconcile_rating",
    "reconcile_trakt_export",
    "reconcile_watch_event",
    "run_import_file_job",
    "should_apply_field_change",
    "update_last_import_at",
]
