"""Unit tests for Slice 2: UI Foundation, library status attachment, and seasonal fallback."""

from __future__ import annotations

import uuid

from app.anime.schemas import AnimeCardItem, AnimeCatalogResponse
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


def test_anime_catalog_response_schema() -> None:
    """Verify AnimeCatalogResponse schema handles seasonal fields without fallback flags."""
    resp = AnimeCatalogResponse(
        items=[],
        next_cursor=None,
        season="WINTER",
        season_year=2026,
    )
    assert resp.season == "WINTER"
    assert resp.season_year == 2026
    assert resp.next_cursor is None
