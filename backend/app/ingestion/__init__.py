"""Catalog data ingestion jobs (AniList, MAL, IMDb, AniList Airing)."""

from app.ingestion.anilist.job import run_anilist_ingest
from app.ingestion.imdb.job import run_imdb_refresh
from app.ingestion.mal.job import run_mal_sync
from app.ingestion.models import IngestionRun
from app.ingestion.runs import (
    complete_ingestion_run,
    fail_ingestion_run,
    list_ingestion_runs,
    start_ingestion_run,
)

__all__ = [
    "IngestionRun",
    "complete_ingestion_run",
    "fail_ingestion_run",
    "list_ingestion_runs",
    "run_anilist_ingest",
    "run_imdb_refresh",
    "run_mal_sync",
    "start_ingestion_run",
]
