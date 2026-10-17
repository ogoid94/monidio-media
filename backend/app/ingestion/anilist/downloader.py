"""Public Kaggle dataset downloader using kagglehub (INGESTION §1)."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from app.core.config import get_settings

logger = logging.getLogger(__name__)

KAGGLE_DATASET_HANDLE = "calebmwelsh/anilist-anime-dataset"
TARGET_FILENAME = "anilist_anime_data_complete.csv"


def download_dataset(
    dataset_handle: str = KAGGLE_DATASET_HANDLE,
    target_filename: str | None = TARGET_FILENAME,
    force_download: bool = False,
    cache_dir: Path | None = None,
) -> Path:
    """Download or sync a public Kaggle dataset.

    Public datasets require zero setup, no Kaggle account, and no credentials.
    If optional KAGGLE_USERNAME / KAGGLE_KEY are provided in settings/environment,
    they are applied (e.g. for private mirrors or rate limit quotas), but they
    are not required.

    Args:
        dataset_handle: Format 'username/dataset-slug' (e.g. 'calebmwelsh/anilist-anime-dataset').
        target_filename: Optional specific file inside dataset (e.g.
            'anilist_anime_data_complete.csv').
        force_download: Set True to ignore local cache and re-download.
        cache_dir: Optional custom cache directory to point KAGGLEHUB_CACHE to.

    Returns:
        Path to the downloaded file (or directory if target_filename is None).
    """
    import kagglehub

    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        os.environ["KAGGLEHUB_CACHE"] = str(cache_dir.resolve())

    # Optional credentials for private datasets or custom accounts
    settings = get_settings()
    if settings.kaggle_username:
        os.environ["KAGGLE_USERNAME"] = settings.kaggle_username
    if settings.kaggle_key:
        os.environ["KAGGLE_KEY"] = settings.kaggle_key

    logger.info("Downloading/syncing dataset: %s", dataset_handle)

    # Downloads to local cache (KAGGLEHUB_CACHE or user cache) and returns directory path
    download_dir = Path(
        kagglehub.dataset_download(
            handle=dataset_handle,
            force_download=force_download,
        )
    )

    if not target_filename:
        return download_dir

    file_path = download_dir / target_filename
    if not file_path.exists():
        # Fallback 1: recursive exact filename search
        recursive_matches = list(download_dir.rglob(target_filename))
        if recursive_matches:
            return recursive_matches[0]

        # Fallback 2: search by suffix (e.g. .csv)
        suffix = Path(target_filename).suffix
        candidates = sorted(download_dir.glob(f"*{suffix}")) if suffix else []
        if candidates:
            return candidates[0]

        recursive_suffix_candidates = sorted(download_dir.rglob(f"*{suffix}")) if suffix else []
        if recursive_suffix_candidates:
            return recursive_suffix_candidates[0]

        raise FileNotFoundError(f"File {target_filename} not found in {download_dir}")

    return file_path


if __name__ == "__main__":
    # Example standalone usage
    csv_path = download_dataset(
        dataset_handle=KAGGLE_DATASET_HANDLE,
        target_filename=TARGET_FILENAME,
    )
    print(f"Dataset ready at: {csv_path}")
