"""Unit tests for backend/scripts/seed_mal_csv.py."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from scripts.seed_mal_csv import parse_csv_row, seed_mal_csv


def test_parse_csv_row_valid() -> None:
    row = {
        "mal_id": "1",
        "score": "8.75",
        "members": "2,081,941",
        "mal_url": "https://myanimelist.net/anime/1/Cowboy_Bebop",
    }
    result = parse_csv_row(row)
    assert result is not None
    assert result["mal_id"] == 1
    assert result["score"] == Decimal("8.75")
    assert result["members"] == 2081941
    assert result["mal_url"] == "https://myanimelist.net/anime/1/Cowboy_Bebop"


def test_parse_csv_row_fallbacks_and_defaults() -> None:
    # URL default, N/A score
    row = {
        "mal_id": "52991",
        "score": "N/A",
        "members": "",
        "mal_url": "",
    }
    result = parse_csv_row(row)
    assert result is not None
    assert result["mal_id"] == 52991
    assert result["score"] is None
    assert result["members"] == 0
    assert result["mal_url"] == "https://myanimelist.net/anime/52991"


def test_parse_csv_row_invalid_ids() -> None:
    assert parse_csv_row({"mal_id": "0", "score": "8.0"}) is None
    assert parse_csv_row({"mal_id": "-5", "score": "8.0"}) is None
    assert parse_csv_row({"mal_id": "abc", "score": "8.0"}) is None
    assert parse_csv_row({"mal_id": "", "score": "8.0"}) is None


def test_parse_csv_row_invalid_scores() -> None:
    row1 = {"mal_id": "10", "score": "0.00"}
    res1 = parse_csv_row(row1)
    assert res1 is not None and res1["score"] is None

    row2 = {"mal_id": "10", "score": "10.50"}
    res2 = parse_csv_row(row2)
    assert res2 is not None and res2["score"] is None

    row3 = {"mal_id": "10", "score": "invalid"}
    res3 = parse_csv_row(row3)
    assert res3 is not None and res3["score"] is None


@pytest.mark.asyncio
async def test_seed_mal_csv_file_not_found(tmp_path: Path) -> None:
    missing_file = tmp_path / "nonexistent.csv"
    with pytest.raises(FileNotFoundError):
        await seed_mal_csv(missing_file)


@pytest.mark.asyncio
async def test_seed_mal_csv_success(tmp_path: Path) -> None:
    csv_file = tmp_path / "test_mal.csv"
    csv_file.write_text(
        "mal_id,score,members,mal_url\n"
        "1,8.75,2081941,https://myanimelist.net/anime/1\n"
        "invalid,9.00,100,https://myanimelist.net/anime/bad\n"
        "5,8.38,420000,\n",
        encoding="utf-8",
    )

    upserted_rows: list[dict[str, object]] = []

    async def fake_upsert_batch(session: object, rows: list[dict[str, object]]) -> int:
        upserted_rows.extend(rows)
        return len(rows)

    mock_session = AsyncMock()
    mock_session_maker = MagicMock()
    mock_session_maker.return_value.__aenter__.return_value = mock_session
    mock_session_maker.return_value.__aexit__.return_value = None

    with (
        patch("scripts.seed_mal_csv.async_session_maker", mock_session_maker),
        patch("scripts.seed_mal_csv.upsert_mal_stats_batch", side_effect=fake_upsert_batch),
        patch("scripts.seed_mal_csv.engine", AsyncMock()),
    ):
        upserted, skipped = await seed_mal_csv(csv_file, batch_size=1)

    assert upserted == 2
    assert skipped == 1
    assert len(upserted_rows) == 2
    assert upserted_rows[0]["mal_id"] == 1
    assert upserted_rows[1]["mal_id"] == 5
