"""Job types, execution status, lanes, and concurrency definitions."""

from enum import StrEnum


class JobStatus(StrEnum):
    """Postgres background job execution status.

    Constraint ck_jobs_status strictly requires: ('queued', 'running', 'done', 'failed').
    Terminal success status is strictly DONE ('done'), NOT 'completed'.
    """

    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class JobType(StrEnum):
    """Supported background job types (ARCHITECTURE §5)."""

    ANILIST_INGEST = "anilist_ingest"
    MAL_SYNC = "mal_sync"
    IMDB_REFRESH = "imdb_refresh"
    ANIBRIDGE_SYNC = "anibridge_sync"
    TMDB_REFRESH_LIBRARY = "tmdb_refresh_library"
    IMPORT_FILE = "import_file"
    BOARDGAME_IMPORT = "boardgame_import"
    BOOK_REFRESH = "book_refresh"
    GAME_REFRESH = "game_refresh"
    REMOTE_SYNC = "remote_sync"


class Lane(StrEnum):
    """Worker execution concurrency lanes (ARCHITECTURE §5)."""

    BULK = "bulk"
    OTHER = "other"


BULK_LANE_CONCURRENCY: int = 1
OTHER_LANE_CONCURRENCY: int = 2

LANE_CONCURRENCY: dict[Lane, int] = {
    Lane.BULK: BULK_LANE_CONCURRENCY,
    Lane.OTHER: OTHER_LANE_CONCURRENCY,
}

JOB_TYPE_TO_LANE: dict[JobType, Lane] = {
    JobType.ANILIST_INGEST: Lane.BULK,
    JobType.MAL_SYNC: Lane.BULK,
    JobType.IMDB_REFRESH: Lane.BULK,
    JobType.ANIBRIDGE_SYNC: Lane.BULK,
    JobType.TMDB_REFRESH_LIBRARY: Lane.OTHER,
    JobType.IMPORT_FILE: Lane.OTHER,
    JobType.BOARDGAME_IMPORT: Lane.OTHER,
    JobType.BOOK_REFRESH: Lane.OTHER,
    JobType.GAME_REFRESH: Lane.OTHER,
    JobType.REMOTE_SYNC: Lane.OTHER,
}
