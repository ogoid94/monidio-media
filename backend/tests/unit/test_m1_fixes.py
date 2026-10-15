"""Unit tests for M1 review fixes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.anime.service import get_anime_detail
from app.ingestion.anilist.cleaner import clean_csv_row
from app.ingestion.models import IngestionRun
from app.ingestion.runs import start_ingestion_run
from tests.unit.test_m1_anime import InMemoryAnimeSession


def test_clean_csv_row_rejects_missing_or_blank_type() -> None:
    """Rows with missing or blank type must be rejected (INGESTION §1.3)."""
    # Missing type key
    st1, r1 = clean_csv_row({"id": 1, "title_romaji": "Test"})
    assert st1 == "rejected"
    assert r1 is None

    # Blank type
    st2, r2 = clean_csv_row({"id": 1, "type": "", "title_romaji": "Test"})
    assert st2 == "rejected"
    assert r2 is None

    # Whitespace type
    st3, r3 = clean_csv_row({"id": 1, "type": "   ", "title_romaji": "Test"})
    assert st3 == "rejected"
    assert r3 is None

    # Valid ANIME type
    st4, r4 = clean_csv_row({"id": 1, "type": "ANIME", "title_romaji": "Valid Anime"})
    assert st4 == "ok"
    assert r4 is not None

    # Non-anime type
    st5, r5 = clean_csv_row({"id": 1, "type": "MANGA", "title_romaji": "Valid Manga"})
    assert st5 == "non_anime"
    assert r5 is None


@pytest.mark.asyncio
async def test_start_ingestion_run_fails_stale_running_runs() -> None:
    """start_ingestion_run marks prior 'running' runs for the same source as failed."""
    session = InMemoryAnimeSession()

    # Pre-populate an existing running row
    stale_id = uuid.uuid4()
    stale_run = IngestionRun(
        id=stale_id,
        source="anilist",
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        status="running",
        counts={},
    )
    session.ingestion_runs[stale_id] = stale_run

    # Start a new run
    new_run = await start_ingestion_run(session, source="anilist")
    assert new_run.id != stale_id
    assert new_run.status == "running"

    # Stale run must have been updated to failed
    assert stale_run.status == "failed"
    assert "Interrupted" in (stale_run.log_tail or "")


@pytest.mark.asyncio
async def test_anime_detail_adult_tracked_visibility() -> None:
    """Adult anime is hidden when show_adult=False, unless tracked by the user (AD-2, AD-4)."""
    session = InMemoryAnimeSession()
    adult_media_id = uuid.uuid4()
    user_id = uuid.uuid4()

    session.anime_entries[999] = {
        "anilist_id": 999,
        "media_id": adult_media_id,
        "title_romaji": "Adult Anime Title",
        "title_english": None,
        "is_adult": True,
        "status": "FINISHED",
    }

    # 1. Untracked, show_adult=False -> 404 / None
    res1 = await get_anime_detail(session, 999, show_adult=False, user_id=user_id)
    assert res1 is None

    # 2. Untracked, show_adult=True -> Visible
    res2 = await get_anime_detail(session, 999, show_adult=True, user_id=user_id)
    assert res2 is not None
    assert res2.anilist_id == 999

    # 3. Tracked, show_adult=False -> Visible because tracked!
    session._tracked_scalar_result = 1
    res3 = await get_anime_detail(session, 999, show_adult=False, user_id=user_id)
    assert res3 is not None
    assert res3.anilist_id == 999
