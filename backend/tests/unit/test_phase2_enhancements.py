"""Unit and regression tests for Phase 2 implementation items:
1. Dual score (TMDB + IMDb) and dual minimum votes filters, unified sorting on Screen Discover.
2. Hide unreleased filter on Screen Discover and upstream parameters.
3. User settings preference and service filter for `hide_unmapped_anime`.
4. AniBridge comparison filter ensuring un-ingested AniList IDs are never emitted.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.comparison import build_anime_tmdb_comparison
from app.anime.service import list_anime
from app.screen.service import (
    _build_tmdb_discover_params,
    _extract_and_enrich_similar_items,
    _match_imdb_ratings_by_title_and_year,
    assemble_live_page,
    is_raw_item_unreleased,
)
from app.tracking.service import list_library_entries
from app.users.schemas import UserPreferences
from tests.unit.test_anibridge_comparison import _make_edge, _MockComparisonSession


def test_user_preferences_hide_unmapped_anime_schema() -> None:
    """Verify that UserPreferences correctly supports hide_unmapped_anime
    and legacy nested extraction.
    """
    default_prefs = UserPreferences()
    assert default_prefs.hide_unmapped_anime is False

    user_prefs = UserPreferences(hide_unmapped_anime=True)
    assert user_prefs.hide_unmapped_anime is True

    dumped = user_prefs.model_dump()
    assert dumped == {"hide_unmapped_anime": True}

    restored = UserPreferences.model_validate(dumped)
    assert restored.hide_unmapped_anime is True

    # Legacy nested JSON structure backwards compatibility
    legacy_dumped = {"anime": {"hide_unmapped_anime": True}}
    legacy_restored = UserPreferences.model_validate(legacy_dumped)
    assert legacy_restored.hide_unmapped_anime is True


def test_build_tmdb_discover_params_hide_unreleased_and_imdb_sort() -> None:
    """Verify that _build_tmdb_discover_params handles hide_unreleased and
    filters out imdb sorts.
    """
    today_iso = datetime.now(UTC).date().isoformat()

    # Movie with hide_unreleased
    movie_params = _build_tmdb_discover_params("movie", hide_unreleased=True)
    assert "primary_release_date.lte" in movie_params
    assert movie_params["primary_release_date.lte"] == today_iso

    # TV with hide_unreleased
    tv_params = _build_tmdb_discover_params("tv", hide_unreleased=True)
    assert "first_air_date.lte" in tv_params
    assert tv_params["first_air_date.lte"] == today_iso

    # When year_to is also provided, it should take the minimum
    movie_year_params = _build_tmdb_discover_params(
        "movie",
        year_to=2099,
        hide_unreleased=True,
    )
    assert movie_year_params["primary_release_date.lte"] == today_iso

    # IMDb sort_by should NOT be passed to TMDB discover
    imdb_sort_params = _build_tmdb_discover_params("movie", sort_by="imdb_wr.desc")
    assert "sort_by" not in imdb_sort_params

    # Standard TMDB sort_by is passed
    tmdb_sort_params = _build_tmdb_discover_params("movie", sort_by="popularity.desc")
    assert tmdb_sort_params["sort_by"] == "popularity.desc"


def test_is_raw_item_unreleased() -> None:
    """Verify is_raw_item_unreleased helper accurately checks dates."""
    today = datetime.now(UTC).date()
    today_iso = today.isoformat()
    yesterday_iso = (today - timedelta(days=1)).isoformat()
    tomorrow_iso = (today + timedelta(days=1)).isoformat()

    # Released movie
    assert is_raw_item_unreleased("movie", {"release_date": yesterday_iso}, today_iso) is False
    assert is_raw_item_unreleased("movie", {"release_date": today_iso}, today_iso) is False

    # Unreleased movie
    assert is_raw_item_unreleased("movie", {"release_date": tomorrow_iso}, today_iso) is True
    assert is_raw_item_unreleased("movie", {"release_date": None}, today_iso) is True
    assert is_raw_item_unreleased("movie", {}, today_iso) is True

    # Released TV
    assert is_raw_item_unreleased("tv", {"first_air_date": yesterday_iso}, today_iso) is False

    # Unreleased TV
    assert is_raw_item_unreleased("tv", {"first_air_date": tomorrow_iso}, today_iso) is True
    assert is_raw_item_unreleased("tv", {"first_air_date": ""}, today_iso) is True


@pytest.mark.asyncio
async def test_list_anime_excluded_genre() -> None:
    """Verify list_anime supports excluded_genre and does NOT hide full entries by default."""
    executed_statements: list[str] = []

    mock_session = AsyncMock(spec=AsyncSession)

    async def mock_execute(statement: Any, *args: Any, **kwargs: Any) -> Any:
        sql = str(statement)
        executed_statements.append(sql)
        res = MagicMock()
        res.all.return_value = []
        return res

    mock_session.execute = mock_execute

    # 1. list_anime with excluded_genre should add NOT genres.any
    await list_anime(mock_session, excluded_genre=["Ecchi", "Hentai"])
    assert any("genres" in s for s in executed_statements)

    executed_statements.clear()

    # 2. list_anime with user_preferences hide_unmapped_anime=True should filter unmapped
    await list_anime(
        mock_session,
        user_preferences={"hide_unmapped_anime": True},
    )
    assert any("anibridge_mappings" in s for s in executed_statements)

    executed_statements.clear()

    # 3. list_anime should NOT add anibridge_mappings when hide_unmapped_anime is False
    await list_anime(
        mock_session,
        user_preferences={"hide_unmapped_anime": False},
    )
    assert not any("anibridge_mappings" in s for s in executed_statements)


@pytest.mark.asyncio
async def test_anime_comparison_filters_uningested_ids() -> None:
    """Verify build_anime_tmdb_comparison ignores un-ingested AniList IDs
    from AniBridge mappings.
    """
    edge_focal = _make_edge(
        source_provider="anilist",
        source_id=100,
        source_scope=None,
        target_provider="tmdb_show",
        target_id=500,
        target_scope="s1",
        source_range_raw="1-12",
        target_range_raw="1-12",
        source_start=1,
        source_end=12,
        target_segments=[{"start": 1, "end": 12}],
        ratio=1,
    )
    edge_uningested = _make_edge(
        source_provider="anilist",
        source_id=9999,  # This ID is NOT in anime_entries / anime_view
        source_scope=None,
        target_provider="tmdb_show",
        target_id=500,
        target_scope="s2",
        source_range_raw="1-12",
        target_range_raw="1-12",
        source_start=1,
        source_end=12,
        target_segments=[{"start": 1, "end": 12}],
        ratio=1,
    )

    anime_rows = [
        {
            "media_id": uuid.uuid4(),
            "anilist_id": 100,
            "mal_id": 1000,
            "anilist_url": "https://anilist.co/anime/100",
            "display_title": "Focal Anime Season 1",
            "title_english": "Focal Anime",
            "title_romaji": "Focal Anime Romaji",
            "format": "TV",
            "status": "FINISHED",
            "season": "SPRING",
            "season_year": 2024,
            "start_date": "2024-04-01",
            "episodes": 12,
            "cover_image": "https://example.com/cover.jpg",
            "anilist_average_score": 85,
            "mal_score": 8.4,
            "mal_members": 200000,
            "mal_url": "https://myanimelist.net/anime/1000",
        }
    ]

    mock_session = _MockComparisonSession(
        [edge_focal, edge_uningested],
        anime_rows,
        [],
    )

    fake_tmdb_bundle = {
        "tmdb_id": 500,
        "name": "Focal Show",
        "tmdb_url": "https://www.themoviedb.org/tv/500",
        "seasons": [
            {
                "season_number": 1,
                "name": "Season 1",
                "episode_count": 12,
                "episodes": [{"episode_number": i} for i in range(1, 13)],
            },
            {
                "season_number": 2,
                "name": "Season 2",
                "episode_count": 12,
                "episodes": [{"episode_number": i} for i in range(1, 13)],
            },
        ],
    }

    with patch(
        "app.anime.comparison.get_tmdb_show_seasons_for_comparison",
        return_value=fake_tmdb_bundle,
    ):
        comparison = await build_anime_tmdb_comparison(
            mock_session,  # type: ignore[arg-type]
            focal_anilist_id=100,
        )

    assert comparison is not None
    # Season 1 should have focal part 100
    assert len(comparison.main_seasons) == 2
    s1 = next(s for s in comparison.main_seasons if s.season_number == 1)
    assert len(s1.parts) == 1
    assert s1.parts[0].anilist_id == 100

    # Season 2 had a mapping for 9999, but because 9999 is un-ingested, it MUST be filtered out
    s2 = next(s for s in comparison.main_seasons if s.season_number == 2)
    assert len(s2.parts) == 0

    # anime_entries in comparison should NOT include 9999
    assert all(a.anilist_id != 9999 for a in comparison.anime_entries)

    # When user_preferences has hide_unmapped_anime=True, Season 2 is omitted entirely
    with patch(
        "app.anime.comparison.get_tmdb_show_seasons_for_comparison",
        return_value=fake_tmdb_bundle,
    ):
        comparison_hide = await build_anime_tmdb_comparison(
            mock_session,  # type: ignore[arg-type]
            focal_anilist_id=100,
            user_preferences={"hide_unmapped_anime": True},
        )
    assert len(comparison_hide.main_seasons) == 1
    assert comparison_hide.main_seasons[0].season_number == 1


@pytest.mark.asyncio
async def test_assemble_live_page_dual_scores_and_unreleased() -> None:
    """Verify assemble_live_page respects min_imdb_rating, min_imdb_votes, and hide_unreleased."""
    mock_session = AsyncMock(spec=AsyncSession)

    fake_client = AsyncMock()
    future_iso = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
    past_iso = (datetime.now(UTC).date() - timedelta(days=60)).isoformat()

    fake_client.fetch_upstream_list_page.return_value = {
        "results": [
            {
                "id": 1,
                "title": "Unreleased Movie",
                "release_date": future_iso,
                "vote_average": 8.5,
                "vote_count": 500,
            },
            {
                "id": 2,
                "title": "Low IMDb Score Movie",
                "release_date": past_iso,
                "vote_average": 7.5,
                "vote_count": 300,
            },
            {
                "id": 3,
                "title": "Low IMDb Votes Movie",
                "release_date": past_iso,
                "vote_average": 8.0,
                "vote_count": 400,
            },
            {
                "id": 4,
                "title": "Top Movie",
                "release_date": past_iso,
                "vote_average": 8.2,
                "vote_count": 1000,
            },
        ],
        "total_pages": 1,
    }

    # Externals map: id -> (imdb_id, has_anime_keyword)
    with (
        patch(
            "app.screen.service.get_overrides_map",
            return_value={},
        ),
        patch(
            "app.screen.service._get_cached_tmdb_externals_map",
            return_value={
                1: ("tt0000001", False),
                2: ("tt0000002", False),
                3: ("tt0000003", False),
                4: ("tt0000004", False),
            },
        ),
        patch(
            "app.screen.service.get_imdb_ratings_by_tconsts",
            return_value={
                "tt0000001": (9.0, 5000),
                "tt0000002": (5.5, 3000),  # rating < 7.0
                "tt0000003": (7.8, 50),    # votes < 500
                "tt0000004": (8.5, 12000), # passes all
            },
        ),
    ):
        page = await assemble_live_page(
            mock_session,
            "movie",
            mode="trending",
            hide_unreleased=True,
            min_imdb_rating=7.0,
            min_imdb_votes=500,
            tmdb_client=fake_client,
        )

        assert len(page.items) == 1
        assert page.items[0].tmdb_id == 4
        assert page.items[0].title == "Top Movie"
        assert page.items[0].imdb_rating == 8.5
        assert page.items[0].imdb_votes == 12000
        assert page.items[0].release_date == past_iso
        assert page.items[0].is_unreleased is False


@pytest.mark.asyncio
async def test_list_library_entries_search_and_followed_filter() -> None:
    """Verify list_library_entries applies q and is_followed filters at the SQL level."""
    executed_statements: list[str] = []
    mock_session = AsyncMock(spec=AsyncSession)

    async def mock_execute(statement: Any, *args: Any, **kwargs: Any) -> Any:
        executed_statements.append(str(statement))
        res = MagicMock()
        res.scalars.return_value.all.return_value = []
        return res

    mock_session.execute = mock_execute

    with patch("app.tracking.service.reconcile_followed_completed_entries", new_callable=AsyncMock):
        page = await list_library_entries(
            mock_session,
            uuid.uuid4(),
            is_followed=True,
            q="Frieren",
        )

    assert page.items == []
    assert any("is_followed" in s and "anime_entries" in s for s in executed_statements)


@pytest.mark.asyncio
async def test_similar_items_resolves_imdb_locally_without_extra_tmdb_http() -> None:
    """Verify _extract_and_enrich_similar_items resolves missing IMDb scores via local
    imdb_titles without firing extra TMDB HTTP requests.
    """
    mock_session = AsyncMock(spec=AsyncSession)
    mock_res = MagicMock()
    mock_res.all.return_value = [
        ("tt0133093", "The Matrix", "The Matrix", 1999, 8.7, 2000000),
    ]
    mock_session.execute.return_value = mock_res

    raw_items = [
        {
            "id": 603,
            "title": "The Matrix",
            "original_title": "The Matrix",
            "release_date": "1999-03-31",
            "vote_average": 8.2,
            "vote_count": 24000,
        }
    ]

    matched = await _match_imdb_ratings_by_title_and_year(mock_session, "movie", raw_items)
    assert 603 in matched
    assert matched[603] == ("tt0133093", 8.7, 2000000)

    with (
        patch("app.screen.service._get_cached_tmdb_externals_map", return_value={}),
        patch("app.screen.service.get_tmdb_client") as mock_get_client,
    ):
        cards = await _extract_and_enrich_similar_items(
            mock_session,
            "movie",
            100,
            {"recommendations": {"results": raw_items}},
            overrides={},
        )
        mock_get_client.assert_not_called()
        assert len(cards) == 1
        assert cards[0].tmdb_id == 603
        assert cards[0].imdb_id == "tt0133093"
        assert cards[0].imdb_rating == 8.7
        assert cards[0].imdb_votes == 2000000


