"""Unit tests for optional MDBList detail-page ratings client and user preference."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.anime.router import get_anime_tmdb_comparison_endpoint
from app.anime.schemas import (
    AnimeTmdbComparisonResponse,
    ComparisonShowMetadata,
    DatasetStatusInfo,
)
from app.core.cache import mdblist_ratings_cache
from app.screen.details import get_movie_detail, get_season_detail
from app.screen.mdblist import MdblistClient, parse_mdblist_ratings
from app.screen.router import _wants_mdblist_ratings
from app.screen.schemas import ExternalRatingItem
from app.users.models import User, UserSettings
from app.users.schemas import UserPreferences


@pytest.fixture(autouse=True)
def _clear_mdblist_cache() -> None:
    mdblist_ratings_cache.clear()
    mdblist_ratings_cache.reset_stats()


def test_parse_mdblist_ratings_filters_duplicates_and_orders() -> None:
    payload = {
        "type": "movie",
        "ids": {"slug": "the-matrix"},
        "ratings": [
            {"source": "imdb", "value": 8.7, "score": 87, "votes": 2000000},
            {"source": "tmdb", "value": 8.2, "score": 82, "votes": 25000},
            {"source": "trakt", "value": 85, "score": 85, "votes": 42000},
            {
                "source": "letterboxd",
                "value": 4.2,
                "score": 84,
                "votes": 150000,
                "url": "/film/the-matrix/",
            },
            {
                "source": "tomatoes",
                "value": 83,
                "score": 83,
                "votes": 200,
                "url": "/m/the_matrix",
            },
            {"source": "tomatoesaudience", "value": 85, "votes": 333000},
            {"source": "metacritic", "value": 73, "score": 73, "votes": 35},
            {"source": "metacritic_user", "value": 8.9, "votes": 1200},
            {"source": "mal", "value": 8.0},  # excluded
        ],
    }

    parsed = parse_mdblist_ratings(payload)
    assert [r.source for r in parsed] == [
        "rottentomatoes",
        "tomatoesaudience",
        "metacritic",
        "metacriticuser",
        "letterboxd",
        "trakt",
    ]
    assert parsed[0].url == "https://www.rottentomatoes.com/m/the_matrix"
    assert parsed[1].votes == 333000
    assert parsed[2].votes == 35
    assert parsed[3].value == 8.9
    assert parsed[4].url == "https://letterboxd.com/film/the-matrix/"
    assert parsed[5].url == "https://mdblist.com/movie/the-matrix"


def test_parse_mdblist_ratings_aliases_and_zero_with_votes() -> None:
    payload = {
        "type": "movie",
        "slug": "jaws",
        "ratings": [
            {"source": "tomatoes", "value": 0, "votes": 12, "url": "/m/jaws"},
            {"source": "popcorn", "value": 0, "votes": None},  # 0 without votes skipped
        ],
    }

    parsed = parse_mdblist_ratings(payload)
    assert len(parsed) == 1
    assert parsed[0].source == "rottentomatoes"
    assert parsed[0].value == 0.0
    assert parsed[0].votes == 12
    assert parsed[0].url == "https://www.rottentomatoes.com/m/jaws"


async def test_mdblist_client_caches_success_and_skips_when_unconfigured() -> None:
    empty_client = MdblistClient(api_key="")
    assert empty_client.is_configured is False
    assert await empty_client.fetch_ratings("movie", 603) == []

    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.path == "/tmdb/movie/603"
        assert request.url.params["apikey"] == "secret-key"
        return httpx.Response(
            200,
            json={
                "type": "movie",
                "slug": "the-matrix",
                "ratings": [
                    {"source": "rottentomatoes", "value": 83, "score": 83},
                    {"source": "letterboxd", "value": 4.2, "score": 84, "votes": 1000},
                ],
            },
        )

    client = MdblistClient(
        api_key="secret-key",
        transport=httpx.MockTransport(handler),
    )

    first = await client.fetch_ratings("movie", 603)
    second = await client.fetch_ratings("movie", 603)

    assert calls == 1
    assert len(first) == 2
    assert first == second


@pytest.mark.parametrize("status_code", [404, 429, 500])
async def test_mdblist_client_degrades_gracefully_on_http_errors(status_code: int) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, json={"error": "nope"})

    client = MdblistClient(
        api_key="secret-key",
        transport=httpx.MockTransport(handler),
    )

    result = await client.fetch_ratings("tv", 1399)
    assert result == []

    # 404 is cached as empty to avoid re-querying unindexed titles; 429/500 are not cached.
    await client.fetch_ratings("tv", 1399)
    assert calls == (1 if status_code == 404 else 2)


async def test_mdblist_client_degrades_on_timeout_and_invalid_json() -> None:
    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    timeout_client = MdblistClient(
        api_key="secret-key",
        transport=httpx.MockTransport(timeout_handler),
    )
    assert await timeout_client.fetch_ratings("movie", 1) == []

    def bad_json_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json")

    bad_json_client = MdblistClient(
        api_key="secret-key",
        transport=httpx.MockTransport(bad_json_handler),
    )
    assert await bad_json_client.fetch_ratings("movie", 2) == []


async def test_mdblist_client_does_not_cache_http_200_api_error() -> None:
    calls = 0

    def error_handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"response": False, "error": "API Limit Reached"})

    client = MdblistClient(
        api_key="secret-key",
        transport=httpx.MockTransport(error_handler),
    )

    assert await client.fetch_ratings("movie", 578) == []
    assert await client.fetch_ratings("movie", 578) == []
    assert calls == 2


def test_user_preferences_preserves_show_mdblist_ratings_and_legacy_anime() -> None:
    default_prefs = UserPreferences.model_validate({})
    assert default_prefs.show_mdblist_ratings is True
    assert default_prefs.hide_unmapped_anime is False

    merged = UserPreferences.model_validate(
        {"anime": {"hide_unmapped_anime": True}, "show_mdblist_ratings": False}
    )
    assert merged.hide_unmapped_anime is True
    assert merged.show_mdblist_ratings is False

    user_off = SimpleNamespace(
        settings=SimpleNamespace(preferences={"show_mdblist_ratings": False})
    )
    user_default = SimpleNamespace(settings=SimpleNamespace(preferences={}))
    assert _wants_mdblist_ratings(user_off) is False  # type: ignore[arg-type]
    assert _wants_mdblist_ratings(user_default) is True  # type: ignore[arg-type]


async def test_get_movie_and_show_detail_respect_include_mdblist_flag() -> None:
    mock_session = AsyncMock()
    mock_session.commit = AsyncMock()

    mock_tmdb = MagicMock()
    mock_tmdb.fetch_details = AsyncMock(
        return_value={
            "id": 603,
            "title": "The Matrix",
            "release_date": "1999-03-30",
            "genres": [{"name": "Action"}],
            "production_countries": [{"iso_3166_1": "US", "name": "United States"}],
            "production_companies": [],
            "spoken_languages": [],
            "keywords": {"keywords": []},
            "external_ids": {"imdb_id": "tt0133093"},
            "credits": {"cast": [], "crew": []},
            "videos": {"results": []},
            "recommendations": {"results": []},
            "similar": {"results": []},
            "vote_average": 8.2,
            "vote_count": 25000,
        }
    )

    mock_mdblist = MagicMock()
    mock_mdblist.fetch_ratings = AsyncMock(
        return_value=parse_mdblist_ratings(
            {
                "type": "movie",
                "slug": "the-matrix",
                "ratings": [{"source": "rottentomatoes", "value": 83, "score": 83}],
            }
        )
    )

    media_row = SimpleNamespace(id=uuid.uuid4())
    with (
        patch("app.screen.details.get_overrides_map", AsyncMock(return_value={})),
        patch(
            "app.screen.details.get_anibridge_anilist_id_for_tmdb",
            AsyncMock(return_value=None),
        ),
        patch("app.screen.details.upsert_tmdb_external", AsyncMock()),
        patch("app.screen.details.get_imdb_ratings_by_tconsts", AsyncMock(return_value={})),
        patch("app.screen.details.catalog_get_or_create", AsyncMock(return_value=media_row)),
        patch("app.screen.details._extract_and_enrich_similar_items", AsyncMock(return_value=[])),
    ):
        res_enabled = await get_movie_detail(
            mock_session,
            603,
            tmdb_client=mock_tmdb,
            include_mdblist=True,
            mdblist_client=mock_mdblist,
        )
        assert res_enabled is not None
        assert len(res_enabled.external_ratings) == 1
        assert res_enabled.external_ratings[0].source == "rottentomatoes"
        mock_mdblist.fetch_ratings.assert_awaited_once_with("movie", 603)

        mock_mdblist.fetch_ratings.reset_mock()
        res_disabled = await get_movie_detail(
            mock_session,
            603,
            tmdb_client=mock_tmdb,
            include_mdblist=False,
            mdblist_client=mock_mdblist,
        )
        assert res_disabled is not None
        assert res_disabled.external_ratings == []
        mock_mdblist.fetch_ratings.assert_not_awaited()


async def test_season_detail_does_not_call_mdblist() -> None:
    mock_exec_result = MagicMock()
    mock_exec_result.all.return_value = []
    mock_session = AsyncMock()
    mock_session.execute = AsyncMock(return_value=mock_exec_result)
    mock_session.commit = AsyncMock()

    mock_tmdb = MagicMock()
    mock_tmdb.fetch_details = AsyncMock(
        return_value={
            "id": 1399,
            "name": "Game of Thrones",
            "first_air_date": "2011-04-17",
            "genres": [{"name": "Drama"}],
            "origin_country": ["US"],
            "production_countries": [],
            "production_companies": [],
            "spoken_languages": [],
            "keywords": {"results": []},
            "external_ids": {"imdb_id": "tt0944947"},
            "credits": {"cast": [], "crew": []},
            "created_by": [],
            "seasons": [{"season_number": 1, "name": "Season 1", "episode_count": 10}],
            "videos": {"results": []},
            "vote_average": 8.4,
            "vote_count": 20000,
        }
    )
    mock_tmdb.fetch_season_details = AsyncMock(
        return_value={"name": "Season 1", "episodes": []}
    )

    media_row = SimpleNamespace(id=uuid.uuid4())
    with (
        patch("app.screen.details.get_overrides_map", AsyncMock(return_value={})),
        patch(
            "app.screen.details.get_anibridge_anilist_id_for_tmdb",
            AsyncMock(return_value=None),
        ),
        patch("app.screen.details.upsert_tmdb_external", AsyncMock()),
        patch("app.screen.details.get_imdb_ratings_by_tconsts", AsyncMock(return_value={})),
        patch("app.screen.details.get_episode_imdb_ratings", AsyncMock(return_value={})),
        patch("app.screen.details.catalog_get_or_create", AsyncMock(return_value=media_row)),
        patch("app.screen.details.get_mdblist_client") as mock_get_mdblist,
    ):
        season = await get_season_detail(mock_session, 1399, 1, tmdb_client=mock_tmdb)
        assert season is not None
        mock_get_mdblist.assert_not_called()


async def test_anime_comparison_adds_whole_show_ratings_when_enabled() -> None:
    def make_comparison(**_: Any) -> AnimeTmdbComparisonResponse:
        return AnimeTmdbComparisonResponse(
            focal_anilist_id=101,
            dataset_status=DatasetStatusInfo(state="ready"),
            show_metadata=ComparisonShowMetadata(
                tmdb_id=500, name="Show", tmdb_url="https://www.themoviedb.org/tv/500"
            ),
        )

    rating = ExternalRatingItem(source="trakt", label="Trakt", value=85)
    client = AsyncMock()
    client.fetch_ratings.return_value = [rating]
    user = User(id=uuid.uuid4(), email="u@example.com")

    with (
        patch(
            "app.anime.router.build_anime_tmdb_comparison",
            AsyncMock(side_effect=lambda *_a, **kw: make_comparison(**kw)),
        ),
        patch("app.anime.router.get_mdblist_client", return_value=client),
    ):
        for enabled, expected in ((True, [rating]), (False, [])):
            user.settings = UserSettings(
                preferences={"show_mdblist_ratings": enabled}, show_adult=True
            )
            result = await get_anime_tmdb_comparison_endpoint(101, None, user, AsyncMock())
            assert result.show_metadata is not None
            assert result.show_metadata.external_ratings == expected

    client.fetch_ratings.assert_awaited_once_with("tv", 500)
