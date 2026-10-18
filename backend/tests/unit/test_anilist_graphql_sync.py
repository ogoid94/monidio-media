"""Unit tests for AniList GraphQL sync client, cleaner, and incremental job."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.anime.service import get_anime_detail, list_trending_anime
from app.ingestion.anilist.cleaner import clean_graphql_media
from app.ingestion.anilist.client import (
    AniListGraphQLClient,
    current_season_and_year,
    index_to_season,
    iter_seasons_between,
    season_to_index,
    step_season,
)
from app.ingestion.anilist.job import run_anilist_ingest
from tests.unit.test_m1_anime import InMemoryAnimeSession


@pytest.fixture
def mock_anime_session() -> InMemoryAnimeSession:
    """In-memory session double for anime catalog operations."""
    return InMemoryAnimeSession()


@pytest.fixture
def session_factory(
    mock_anime_session: InMemoryAnimeSession,
) -> async_sessionmaker[AsyncSession]:
    """Factory returning the active in-memory session."""
    def _maker() -> InMemoryAnimeSession:
        return mock_anime_session

    return _maker  # type: ignore[return-value]


def test_season_helper_functions() -> None:
    """Verify monotonic indexing, stepping, and range iteration across seasonal boundaries."""
    assert season_to_index(2025, "FALL") == 2025 * 4 + 3
    assert index_to_season(2025 * 4 + 3) == (2025, "FALL")
    assert step_season(2025, "FALL", 1) == (2026, "WINTER")
    assert step_season(2026, "WINTER", -1) == (2025, "FALL")

    seasons = iter_seasons_between((2025, "SUMMER"), (2026, "SPRING"))
    assert seasons == [
        (2025, "SUMMER"),
        (2025, "FALL"),
        (2026, "WINTER"),
        (2026, "SPRING"),
    ]

    now_winter = datetime(2026, 2, 10, tzinfo=UTC)
    assert current_season_and_year(now_winter) == (2026, "WINTER")
    now_spring = datetime(2026, 5, 10, tzinfo=UTC)
    assert current_season_and_year(now_spring) == (2026, "SPRING")
    now_summer = datetime(2026, 8, 10, tzinfo=UTC)
    assert current_season_and_year(now_summer) == (2026, "SUMMER")
    now_fall = datetime(2026, 11, 10, tzinfo=UTC)
    assert current_season_and_year(now_fall) == (2026, "FALL")


def test_clean_graphql_media_extraction() -> None:
    """Verify GraphQL media node correctly maps into a CleanedAnimeRow."""
    node = {
        "id": 16498,
        "idMal": 16498,
        "siteUrl": "https://anilist.co/anime/16498",
        "title": {
            "english": "Attack on Titan",
            "romaji": "Shingeki no Kyojin",
            "native": "進撃の巨人",
        },
        "synonyms": ["AoT", "SnK"],
        "format": "TV",
        "status": "FINISHED",
        "source": "MANGA",
        "countryOfOrigin": "JP",
        "season": "SPRING",
        "seasonYear": 2013,
        "startDate": {"year": 2013, "month": 4, "day": 7},
        "endDate": {"year": 2013, "month": 9, "day": 29},
        "episodes": 25,
        "duration": 24,
        "genres": ["Action", "Fantasy"],
        "studios": {
            "edges": [
                {
                    "isMain": True,
                    "node": {"name": "Wit Studio", "isAnimationStudio": True},
                },
                {
                    "isMain": False,
                    "node": {"name": "Production I.G", "isAnimationStudio": True},
                },
            ]
        },
        "description": "Centuries ago, mankind was slaughtered to near extinction.<br><br>",
        "coverImage": {
            "extraLarge": "https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/bx16498.jpg",
            "large": "https://s4.anilist.co/file/anilistcdn/media/anime/cover/medium/bx16498.jpg",
            "medium": "https://s4.anilist.co/file/anilistcdn/media/anime/cover/small/bx16498.jpg",
            "color": "#e45b5b",
        },
        "bannerImage": "https://s4.anilist.co/file/anilistcdn/media/anime/banner/16498.jpg",
        "isAdult": False,
        "averageScore": 84,
        "popularity": 450000,
        "nextAiringEpisode": {"episode": 2, "airingAt": 1729000000},
        "tags": [
            {
                "name": "Post-Apocalyptic",
                "category": "Setting",
                "rank": 95,
                "isMediaSpoiler": False,
                "isGeneralSpoiler": False,
            }
        ],
        "relations": {
            "edges": [
                {
                    "relationType": "SEQUEL",
                    "node": {"id": 20958, "type": "ANIME"},
                },
                {
                    "relationType": "ADAPTATION",
                    "node": {"id": 53390, "type": "MANGA"},  # Non-anime relation filtered out
                },
            ]
        },
        "recommendations": {
            "nodes": [
                {
                    "rating": 120,
                    "mediaRecommendation": {"id": 20605},
                }
            ]
        },
    }

    cleaned = clean_graphql_media(node)
    assert cleaned is not None
    assert cleaned.anilist_id == 16498
    assert cleaned.mal_id == 16498
    assert cleaned.display_title == "Attack on Titan"
    assert cleaned.title_romaji == "Shingeki no Kyojin"
    assert cleaned.format == "TV"
    assert cleaned.season == "SPRING"
    assert cleaned.season_year == 2013
    assert cleaned.start_date == "2013-04-07"
    assert cleaned.end_date == "2013-09-29"
    assert cleaned.episodes == 25
    assert cleaned.studios == ["Wit Studio", "Production I.G"]
    assert cleaned.synopsis == "Centuries ago, mankind was slaughtered to near extinction."
    assert cleaned.cover_color == "#e45b5b"
    assert cleaned.next_airing_episode == 2
    assert cleaned.next_airing_at == datetime.fromtimestamp(1729000000, tz=UTC)
    assert len(cleaned.tags) == 1
    assert cleaned.tags[0]["tag"] == "Post-Apocalyptic"
    assert len(cleaned.relations) == 1
    assert cleaned.relations[0]["related_anilist_id"] == 20958
    assert len(cleaned.recommendations) == 1
    assert cleaned.recommendations[0]["rec_anilist_id"] == 20605


@pytest.mark.asyncio
async def test_graphql_client_rate_limiting_and_backoff() -> None:
    """Verify AniListGraphQLClient handles HTTP 429 and retries."""
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    call_count = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        return httpx.Response(
            200,
            json={
                "data": {
                    "Page": {
                        "pageInfo": {"hasNextPage": False, "currentPage": 1},
                        "media": [{"id": 101, "title": {"romaji": "Test Show"}}],
                    }
                }
            },
        )

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = AniListGraphQLClient(
            http_client=http_client,
            pace_seconds=0.0,
            sleep_fn=fake_sleep,
        )
        res = await client.fetch_season(2026, "WINTER")

    assert len(res) == 1
    assert res[0]["id"] == 101
    assert call_count == 2
    assert 3.0 in sleeps


@pytest.mark.asyncio
async def test_graphql_client_fetch_by_ids_chunking() -> None:
    """Verify fetch_by_ids queries in chunks of 50."""
    seen_ids: list[list[int]] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        import json

        data = json.loads(request.content.decode("utf-8"))
        id_in = data.get("variables", {}).get("idIn", [])
        seen_ids.append(id_in)
        return httpx.Response(
            200,
            json={
                "data": {
                    "Page": {
                        "pageInfo": {"hasNextPage": False},
                        "media": [{"id": i, "title": {"romaji": f"Anime {i}"}} for i in id_in],
                    }
                }
            },
        )

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = AniListGraphQLClient(
            http_client=http_client,
            pace_seconds=0.0,
            sleep_fn=lambda _: None,
        )
        # Request 120 ids -> 3 chunks (50, 50, 20)
        req_ids = list(range(1, 121))
        results = await client.fetch_by_ids(req_ids)

    assert len(results) == 120
    assert len(seen_ids) == 3
    assert len(seen_ids[0]) == 50
    assert len(seen_ids[1]) == 50
    assert len(seen_ids[2]) == 20


@pytest.mark.asyncio
async def test_run_anilist_ingest_seed_and_graphql(
    mock_anime_session: InMemoryAnimeSession,
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """Integration test: Initial run populates Kaggle seed then syncs current season via GraphQL."""
    # 1. Create a minimal CSV fixture
    csv_file = tmp_path / "baseline_seed.csv"
    csv_file.write_text(
        "id,type,title_english,title_romaji,season,seasonYear,format,status\n"
        "1001,ANIME,Historical Hit,Historical Romaji,FALL,2024,TV,FINISHED\n"
        "1002,ANIME,Long Runner,Long Runner Romaji,FALL,2024,TV,RELEASING\n"
    )

    # 2. Fake GraphQL responses
    season_node = {
        "id": 2001,
        "title": {"english": "Current Season Anime", "romaji": "Current Season Romaji"},
        "season": "FALL",
        "seasonYear": 2026,
        "format": "TV",
        "status": "RELEASING",
        "nextAiringEpisode": {"episode": 5, "airingAt": 1792000000},
    }
    airing_node = {
        "id": 1002,
        "title": {"english": "Long Runner", "romaji": "Long Runner Romaji"},
        "season": "FALL",
        "seasonYear": 2024,
        "format": "TV",
        "status": "RELEASING",
        "nextAiringEpisode": {"episode": 1050, "airingAt": 1792500000},
    }

    def mock_handler(request: httpx.Request) -> httpx.Response:
        import json

        data = json.loads(request.content.decode("utf-8"))
        variables = data.get("variables", {})
        if "idIn" in variables:
            media = [airing_node]
        elif variables.get("formatIn"):
            media = []
        else:
            media = [season_node]

        return httpx.Response(
            200,
            json={
                "data": {
                    "Page": {
                        "pageInfo": {"hasNextPage": False},
                        "media": media,
                    }
                }
            },
        )

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        gql_client = AniListGraphQLClient(
            http_client=http_client,
            pace_seconds=0.0,
            sleep_fn=lambda _: None,
        )

        now_oct_2026 = datetime(2026, 10, 18, 12, 0, tzinfo=UTC)

        counts = await run_anilist_ingest(
            session_factory=session_factory,
            csv_path=csv_file,
            graphql_client=gql_client,
            now=now_oct_2026,
        )

    assert counts["seeded_from_kaggle"] is True
    assert counts["upserted"] >= 3

    # Query anime_view via catalog service to verify data is immediately visible
    trending = await list_trending_anime(mock_anime_session, season="FALL", season_year=2026)
    assert any(item.anilist_id == 2001 for item in trending.items)

    detail_long_runner = await get_anime_detail(mock_anime_session, 1002)
    assert detail_long_runner is not None
    assert detail_long_runner.next_airing_episode == 1050
