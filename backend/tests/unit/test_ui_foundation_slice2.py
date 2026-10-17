"""Unit tests for Slice 2: UI Foundation, library status attachment, and seasonal fallback."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.schemas import AnimeCardItem, AnimeCatalogResponse
from app.anime.service import _enrich_anime_cards_with_library_status
from app.screen.schemas import ScreenCardItem


def test_screen_card_and_anime_card_schemas_have_library_fields() -> None:
    """Verify ScreenCardItem and AnimeCardItem expose in_library and library_status."""
    screen_card = ScreenCardItem(
        kind="movie",
        tmdb_id=101,
        title="Test Movie",
        in_library=True,
        library_status="watching",
    )
    assert screen_card.in_library is True
    assert screen_card.library_status == "watching"

    anime_card = AnimeCardItem(
        media_id=uuid.uuid4(),
        anilist_id=202,
        display_title="Test Anime",
        anilist_url="https://anilist.co/anime/202",
        in_library=True,
        library_status="completed",
        mal_score=8.45,
        anilist_average_score=85,
    )
    assert anime_card.in_library is True
    assert anime_card.library_status == "completed"
    assert anime_card.mal_score == 8.45
    assert anime_card.anilist_average_score == 85


def test_anime_catalog_response_exposes_fallback_fields() -> None:
    """Verify AnimeCatalogResponse reports is_fallback, actual_season, and actual_year."""
    resp = AnimeCatalogResponse(
        items=[],
        next_cursor=None,
        season="WINTER",
        season_year=2026,
        is_fallback=True,
        actual_season="FALL",
        actual_year=2026,
    )
    assert resp.is_fallback is True
    assert resp.actual_season == "FALL"
    assert resp.actual_year == 2026
    assert resp.season == "WINTER"


@pytest.mark.asyncio
async def test_enrich_anime_cards_with_library_status() -> None:
    """Verify _enrich_anime_cards_with_library_status populates matching media_ids."""
    u_id = uuid.uuid4()
    tracked_m_id = uuid.uuid4()
    untracked_m_id = uuid.uuid4()

    cards = [
        AnimeCardItem(
            media_id=tracked_m_id,
            anilist_id=1,
            display_title="Tracked",
            anilist_url="https://anilist.co/anime/1",
        ),
        AnimeCardItem(
            media_id=untracked_m_id,
            anilist_id=2,
            display_title="Untracked",
            anilist_url="https://anilist.co/anime/2",
        ),
    ]

    mock_session = AsyncMock(spec=AsyncSession)
    mock_result = MagicMock()
    mock_result.all.return_value = [(tracked_m_id, "watching")]
    mock_session.execute.return_value = mock_result

    await _enrich_anime_cards_with_library_status(mock_session, u_id, cards)

    assert cards[0].in_library is True
    assert cards[0].library_status == "watching"
    assert cards[1].in_library is False
    assert cards[1].library_status is None
