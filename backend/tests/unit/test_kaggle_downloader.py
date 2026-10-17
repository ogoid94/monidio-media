"""Unit tests for public Kaggle dataset downloader (zero credentials)."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.config import Settings
from app.ingestion.anilist.downloader import (
    KAGGLE_DATASET_HANDLE,
    TARGET_FILENAME,
    download_dataset,
)
from app.ingestion.anilist.job import _download_kaggle_csv


def test_download_dataset_public_zero_credentials(tmp_path: Path) -> None:
    """Public datasets require no Kaggle credentials and download successfully."""
    dataset_dir = tmp_path / "mock_download"
    dataset_dir.mkdir()
    target_csv = dataset_dir / TARGET_FILENAME
    target_csv.write_text("id,title\n1,Cowboy Bebop\n", encoding="utf-8")

    # Clear env vars if present
    os.environ.pop("KAGGLE_USERNAME", None)
    os.environ.pop("KAGGLE_KEY", None)

    mock_settings = Settings(kaggle_username="", kaggle_key="")

    with (
        patch("app.ingestion.anilist.downloader.get_settings", return_value=mock_settings),
        patch("kagglehub.dataset_download", return_value=str(dataset_dir)) as mock_download,
    ):
        result = download_dataset(
            dataset_handle=KAGGLE_DATASET_HANDLE,
            target_filename=TARGET_FILENAME,
            force_download=False,
            cache_dir=tmp_path / "cache",
        )

        assert result == target_csv
        assert result.exists()
        mock_download.assert_called_once_with(
            handle=KAGGLE_DATASET_HANDLE,
            force_download=False,
        )
        # Ensure no credential env vars were forced
        assert "KAGGLE_USERNAME" not in os.environ
        assert "KAGGLE_KEY" not in os.environ


def test_download_dataset_passes_optional_credentials(tmp_path: Path) -> None:
    """If optional credentials are provided in settings, they are populated into os.environ."""
    dataset_dir = tmp_path / "mock_download"
    dataset_dir.mkdir()
    target_csv = dataset_dir / TARGET_FILENAME
    target_csv.write_text("id,title\n1,Cowboy Bebop\n", encoding="utf-8")

    mock_settings = Settings(kaggle_username="testuser", kaggle_key="testkey123")

    with (
        patch("app.ingestion.anilist.downloader.get_settings", return_value=mock_settings),
        patch("kagglehub.dataset_download", return_value=str(dataset_dir)),
    ):
        try:
            result = download_dataset(cache_dir=tmp_path / "cache")
            assert result == target_csv
            assert os.environ.get("KAGGLE_USERNAME") == "testuser"
            assert os.environ.get("KAGGLE_KEY") == "testkey123"
        finally:
            os.environ.pop("KAGGLE_USERNAME", None)
            os.environ.pop("KAGGLE_KEY", None)


def test_download_dataset_directory_only_when_no_target(tmp_path: Path) -> None:
    """When target_filename is None, returns the downloaded directory path."""
    dataset_dir = tmp_path / "mock_download"
    dataset_dir.mkdir()

    with patch("kagglehub.dataset_download", return_value=str(dataset_dir)):
        result = download_dataset(target_filename=None)
        assert result == dataset_dir


def test_download_dataset_recursive_and_suffix_fallbacks(tmp_path: Path) -> None:
    """Fallback search finds target file in subdirectories or matches the extension."""
    dataset_dir = tmp_path / "mock_download"
    nested_dir = dataset_dir / "nested_subfolder"
    nested_dir.mkdir(parents=True)

    # 1. Recursive exact match
    nested_file = nested_dir / "custom_data.csv"
    nested_file.write_text("id\n1", encoding="utf-8")

    with patch("kagglehub.dataset_download", return_value=str(dataset_dir)):
        found = download_dataset(target_filename="custom_data.csv")
        assert found == nested_file

    # 2. Suffix fallback when target filename differs
    with patch("kagglehub.dataset_download", return_value=str(dataset_dir)):
        found_suffix = download_dataset(target_filename="different_name.csv")
        assert found_suffix == nested_file


def test_download_dataset_raises_when_file_not_found(tmp_path: Path) -> None:
    """Raises FileNotFoundError if target file and suffix candidates are missing."""
    dataset_dir = tmp_path / "empty_dir"
    dataset_dir.mkdir()

    with (
        patch("kagglehub.dataset_download", return_value=str(dataset_dir)),
        pytest.raises(FileNotFoundError, match=r"File missing\.csv not found"),
    ):
        download_dataset(target_filename="missing.csv")


def test_job_download_kaggle_csv_delegates_to_download_dataset(tmp_path: Path) -> None:
    """_download_kaggle_csv delegates to download_dataset with downloads_dir/anilist."""
    expected_path = tmp_path / "anilist" / TARGET_FILENAME

    with patch(
        "app.ingestion.anilist.job.download_dataset",
        return_value=expected_path,
    ) as mock_dl:
        result = _download_kaggle_csv(tmp_path)
        assert result == expected_path
        mock_dl.assert_called_once_with(
            dataset_handle=KAGGLE_DATASET_HANDLE,
            target_filename=TARGET_FILENAME,
            cache_dir=tmp_path / "anilist",
        )
