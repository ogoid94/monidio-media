"""AniBridge cross-provider episode mapping ingestion package."""

from app.ingestion.anibridge.job import run_anibridge_sync

__all__ = ["run_anibridge_sync"]
