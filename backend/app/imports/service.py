"""Import reconciliation service facade implementing conflict rules, ±1h dedupe, and jobs."""

from __future__ import annotations

from app.imports.job import (
    get_user_import_run,
    list_user_import_runs,
    run_import_file_job,
)
from app.imports.reconcile_common import (
    derive_series_status,
    load_watch_events,
    reconcile_watch_event,
)
from app.imports.schemas import ImportCounts, ImportReport
from app.imports.titles import (
    MediaKey,
    ResolvedTitles,
    TitleRef,
    media_key,
    resolve_titles,
)
from app.imports.trakt_anime import Target

__all__ = [
    "ImportCounts",
    "ImportReport",
    "MediaKey",
    "ResolvedTitles",
    "Target",
    "TitleRef",
    "derive_series_status",
    "get_user_import_run",
    "list_user_import_runs",
    "load_watch_events",
    "media_key",
    "reconcile_watch_event",
    "resolve_titles",
    "run_import_file_job",
]
