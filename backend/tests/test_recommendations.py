"""Tests for the Anime, Movies, and TV 'For You' recommendation engines."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.models import AnimeEntry, AnimeRecommendation, AnimeRelation, AnimeTag
from app.catalog.anibridge import AniBridgeMapping
from app.catalog.models import Media
from app.core.cache import for_you_recs_cache
from app.screen.client import TmdbApiError
from app.screen.models import Movie, Show, TmdbOverride
from app.screen.recommendations import get_screen_recommendations
from app.tracking.models import LibraryEntry, ListItem, Rating, WatchEvent
from app.tracking.queries import (
    RecommendationSeed,
    fetch_user_recommendation_profile,
    pick_lookup_seeds,
)
from app.users.models import List, User, UserSettings


@pytest.fixture(autouse=True)
def _clear_recs_cache() -> Generator[None, None, None]:
    for_you_recs_cache.clear()
    yield
    for_you_recs_cache.clear()


async def _add_anime_seed(
    session: AsyncSession,
    *,
    anilist_id: int,
    title_english: str,
    genres: list[str],
    studios: list[str] | None = None,
    is_adult: bool = False,
    status: str = "FINISHED",
    score: int = 85,
    popularity: int = 100000,
) -> Media:
    media = Media(
        id=uuid.uuid4(),
        kind="anime",
        title=title_english,
        release_year=2022,
        anilist_id=anilist_id,
    )
    session.add(media)
    await session.flush()
    session.add(
        AnimeEntry(
            media_id=media.id,
            anilist_id=anilist_id,
            anilist_url=f"https://anilist.co/anime/{anilist_id}",
            title_english=title_english,
            title_romaji=title_english,
            format="TV",
            status=status,
            season="SPRING",
            season_year=2022,
            episodes=12,
            duration_min=24,
            genres=genres,
            studios=studios or ["Studio A"],
            is_adult=is_adult,
            anilist_average_score=score,
            anilist_popularity=popularity,
        )
    )
    await session.flush()
    return media


async def _add_screen_media(
    session: AsyncSession,
    *,
    kind: str,
    tmdb_id: int,
    title: str,
    genres: list[str],
) -> Media:
    media = Media(
        id=uuid.uuid4(),
        kind=kind,
        title=title,
        release_year=2021,
        tmdb_id=tmdb_id,
    )
    session.add(media)
    await session.flush()
    if kind == "movie":
        session.add(
            Movie(
                media_id=media.id,
                tmdb_id=tmdb_id,
                title=title,
                release_date=date(2021, 5, 1),
                genres=genres,
            )
        )
    else:
        session.add(
            Show(
                media_id=media.id,
                tmdb_id=tmdb_id,
                name=title,
                first_air_date=date(2021, 5, 1),
                genres=genres,
            )
        )
    await session.flush()
    return media


async def _get_favourites_list(session: AsyncSession, user_id: uuid.UUID) -> List:
    stmt = select(List).where(List.user_id == user_id, List.kind == "favourites")
    return (await session.execute(stmt)).scalar_one()


@pytest.mark.asyncio
async def test_recommendation_profile_weights_negatives_and_fingerprint(
    db_session: AsyncSession,
    sample_user: User,
) -> None:
    """Verify seed weighting, negatives, library exclusion, cold start, and fingerprint."""
    m1 = await _add_anime_seed(
        db_session, anilist_id=101, title_english="Seed One", genres=["Action"]
    )
    m2 = await _add_anime_seed(
        db_session, anilist_id=102, title_english="Seed Two", genres=["Drama"]
    )
    m3 = await _add_anime_seed(
        db_session, anilist_id=103, title_english="Seed Three", genres=["Sci-Fi"]
    )
    m4 = await _add_anime_seed(
        db_session, anilist_id=104, title_english="Dropped Bad", genres=["Horror"]
    )
    m5 = await _add_anime_seed(
        db_session, anilist_id=105, title_english="Planned", genres=["Comedy"]
    )

    # Only 2 eligible entries initially (< 3)
    db_session.add_all(
        [
            LibraryEntry(user_id=sample_user.id, media_id=m1.id, status="completed"),
            Rating(user_id=sample_user.id, media_id=m1.id, rating=9),
            LibraryEntry(user_id=sample_user.id, media_id=m2.id, status="completed"),
            LibraryEntry(user_id=sample_user.id, media_id=m5.id, status="plan_to_watch"),
        ]
    )
    await db_session.commit()

    prof_cold = await fetch_user_recommendation_profile(db_session, sample_user.id, "anime")
    assert prof_cold.eligible_count == 2
    assert prof_cold.all_library_external_ids == {101, 102, 105}

    # Add 3rd eligible entry (favourite + rated 10) and dropped low-rated entry
    fav_list = await _get_favourites_list(db_session, sample_user.id)
    db_session.add_all(
        [
            LibraryEntry(user_id=sample_user.id, media_id=m3.id, status="completed"),
            Rating(user_id=sample_user.id, media_id=m3.id, rating=10),
            ListItem(list_id=fav_list.id, media_id=m3.id, position=0),
            LibraryEntry(user_id=sample_user.id, media_id=m4.id, status="dropped"),
            Rating(user_id=sample_user.id, media_id=m4.id, rating=3),
        ]
    )
    await db_session.commit()

    prof = await fetch_user_recommendation_profile(db_session, sample_user.id, "anime")
    assert prof.eligible_count == 4
    assert prof.all_library_external_ids == {101, 102, 103, 104, 105}
    assert prof.negative_external_ids == {104}
    assert prof.fingerprint != prof_cold.fingerprint

    # m3 (rating 10 + favourite => 4.5) > m1 (rating 9 => 2.4) > m2 (completed => 1.0)
    seed_map = {s.external_id: s.weight for s in prof.positive_seeds}
    assert seed_map[103] == pytest.approx(4.5)
    assert seed_map[101] == pytest.approx(2.4)
    assert seed_map[102] == pytest.approx(1.0)
    assert 104 not in seed_map
    assert 105 not in seed_map


@pytest.mark.asyncio
async def test_anime_for_you_cold_start_and_recommendations(
    db_session: AsyncSession,
    async_client: httpx.AsyncClient,
    sample_user: User,
    second_user: User,
    user_headers: dict[str, str],
    second_user_headers: dict[str, str],
) -> None:
    """Test /api/v1/anime/for-you cold start, scoring, prequel/adult rules, cache, and U-6."""
    resp_cold = await async_client.get("/api/v1/anime/for-you", headers=user_headers)
    assert resp_cold.status_code == 200
    body_cold = resp_cold.json()
    assert body_cold["insufficient_history"] is True
    assert body_cold["current_count"] == 0
    assert body_cold["min_required"] == 3
    assert body_cold["items"] == []

    s1 = await _add_anime_seed(
        db_session,
        anilist_id=1001,
        title_english="Fullmetal Brotherhood",
        genres=["Action", "Fantasy"],
        studios=["Bones"],
    )
    s2 = await _add_anime_seed(
        db_session,
        anilist_id=1002,
        title_english="Mob Psycho",
        genres=["Action", "Comedy"],
        studios=["Bones"],
    )
    s3 = await _add_anime_seed(
        db_session,
        anilist_id=1003,
        title_english="Frieren",
        genres=["Adventure", "Fantasy"],
        studios=["Madhouse"],
    )
    planned = await _add_anime_seed(
        db_session,
        anilist_id=1004,
        title_english="Already Planned",
        genres=["Action", "Fantasy"],
    )

    # Candidate 1: strong graph recommendation from s1 & s2 + matching genre/studio
    await _add_anime_seed(
        db_session,
        anilist_id=2001,
        title_english="Hunter x Hunter",
        genres=["Action", "Adventure"],
        studios=["Madhouse"],
        score=90,
    )
    # Candidate 2: taste supplement only (no graph link)
    await _add_anime_seed(
        db_session,
        anilist_id=2002,
        title_english="Dungeon Meshi",
        genres=["Adventure", "Fantasy"],
        studios=["Trigger"],
        score=86,
    )
    # Candidate 3: sequel with unseen prequel (2003 -> PREQUEL 9999)
    await _add_anime_seed(
        db_session,
        anilist_id=2003,
        title_english="Sequel Without Prequel",
        genres=["Action", "Fantasy"],
        score=95,
    )
    # Candidate 4: adult entry (hidden when show_adult=False)
    await _add_anime_seed(
        db_session,
        anilist_id=2004,
        title_english="Adult Anime",
        genres=["Action", "Fantasy"],
        is_adult=True,
        score=92,
    )

    db_session.add_all(
        [
            AnimeTag(anilist_id=1001, tag="Shounen", rank=85, is_spoiler=False),
            AnimeTag(anilist_id=2001, tag="Shounen", rank=85, is_spoiler=False),
            AnimeRecommendation(anilist_id=1001, rec_anilist_id=2001, rating=50),
            AnimeRecommendation(anilist_id=1002, rec_anilist_id=2001, rating=20),
            AnimeRecommendation(anilist_id=1001, rec_anilist_id=1004, rating=80),
            AnimeRecommendation(anilist_id=1001, rec_anilist_id=2003, rating=90),
            AnimeRecommendation(anilist_id=1001, rec_anilist_id=2004, rating=90),
            AnimeRelation(anilist_id=2003, related_anilist_id=9999, relation_type="PREQUEL"),
            LibraryEntry(user_id=sample_user.id, media_id=s1.id, status="completed"),
            Rating(user_id=sample_user.id, media_id=s1.id, rating=10),
            LibraryEntry(user_id=sample_user.id, media_id=s2.id, status="completed"),
            Rating(user_id=sample_user.id, media_id=s2.id, rating=8),
            LibraryEntry(user_id=sample_user.id, media_id=s3.id, status="completed"),
            LibraryEntry(user_id=sample_user.id, media_id=planned.id, status="plan_to_watch"),
        ]
    )
    await db_session.commit()

    resp = await async_client.get("/api/v1/anime/for-you", headers=user_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["insufficient_history"] is False
    assert data["current_count"] == 3

    returned_ids = [it["anilist_id"] for it in data["items"]]
    assert returned_ids[0] == 2001
    assert 2002 in returned_ids
    assert 1004 not in returned_ids
    assert 2003 not in returned_ids
    assert 2004 not in returned_ids

    item_by_id = {it["anilist_id"]: it for it in data["items"]}
    assert "Because you liked Fullmetal Brotherhood" in item_by_id[2001]["reason"]
    assert item_by_id[2002]["reason"].startswith("Matches your taste")

    # Cache hit check
    assert len(for_you_recs_cache) == 1
    hits_before = for_you_recs_cache.hits
    resp_cached = await async_client.get("/api/v1/anime/for-you", headers=user_headers)
    assert resp_cached.status_code == 200
    assert for_you_recs_cache.hits == hits_before + 1

    # U-6 isolation
    resp_other = await async_client.get("/api/v1/anime/for-you", headers=second_user_headers)
    assert resp_other.status_code == 200
    assert resp_other.json()["insufficient_history"] is True

    # Enable show_adult for sample_user -> 2004 becomes visible
    settings_row = (
        await db_session.execute(
            select(UserSettings).where(UserSettings.user_id == sample_user.id)
        )
    ).scalar_one()
    settings_row.show_adult = True
    await db_session.commit()

    resp_adult = await async_client.get("/api/v1/anime/for-you", headers=user_headers)
    assert resp_adult.status_code == 200
    assert 2004 in [it["anilist_id"] for it in resp_adult.json()["items"]]


@pytest.mark.asyncio
async def test_movies_for_you_hybrid_segregation_and_fallback(
    db_session: AsyncSession,
    async_client: httpx.AsyncClient,
    sample_user: User,
    second_user: User,
    user_headers: dict[str, str],
    second_user_headers: dict[str, str],
) -> None:
    """Test /api/v1/movies/for-you with mocked TMDB client, anime filtering, and fallback."""
    resp_cold = await async_client.get("/api/v1/movies/for-you", headers=user_headers)
    assert resp_cold.status_code == 200
    assert resp_cold.json()["insufficient_history"] is True

    m1 = await _add_screen_media(
        db_session,
        kind="movie",
        tmdb_id=101,
        title="Inception",
        genres=["Science Fiction", "Action"],
    )
    m2 = await _add_screen_media(
        db_session,
        kind="movie",
        tmdb_id=102,
        title="Interstellar",
        genres=["Science Fiction", "Drama"],
    )
    m3 = await _add_screen_media(
        db_session,
        kind="movie",
        tmdb_id=103,
        title="Arrival",
        genres=["Science Fiction", "Mystery"],
    )
    m_plan = await _add_screen_media(
        db_session, kind="movie", tmdb_id=104, title="Tenet", genres=["Action"]
    )

    db_session.add_all(
        [
            LibraryEntry(user_id=sample_user.id, media_id=m1.id, status="completed"),
            Rating(user_id=sample_user.id, media_id=m1.id, rating=10),
            LibraryEntry(user_id=sample_user.id, media_id=m2.id, status="completed"),
            Rating(user_id=sample_user.id, media_id=m2.id, rating=9),
            LibraryEntry(user_id=sample_user.id, media_id=m3.id, status="completed"),
            LibraryEntry(user_id=sample_user.id, media_id=m_plan.id, status="plan_to_watch"),
            TmdbOverride(kind="movie", tmdb_id=505, action="force_hide", note="test"),
        ]
    )
    await db_session.commit()

    mock_client = MagicMock()

    async def _mock_fetch_recs(kind: str, tmdb_id: int, *, page: int = 1) -> dict[str, Any]:
        if tmdb_id == 103:
            raise TmdbApiError("Transient upstream 502")
        if tmdb_id == 101:
            return {
                "results": [
                    {
                        "id": 104,
                        "title": "Tenet",
                        "genre_ids": [28],
                        "vote_average": 7.2,
                        "vote_count": 5000,
                    },
                    {
                        "id": 501,
                        "title": "Blade Runner 2049",
                        "genre_ids": [878, 18],
                        "release_date": "2017-10-04",
                        "vote_average": 7.6,
                        "vote_count": 12000,
                        "popularity": 60.0,
                    },
                    {
                        "id": 502,
                        "title": "Your Name",
                        "genre_ids": [16, 10749],
                        "original_language": "ja",
                        "vote_average": 8.5,
                        "vote_count": 10000,
                    },
                    {
                        "id": 503,
                        "title": "Keyword Anime Movie",
                        "genre_ids": [28],
                        "original_language": "en",
                        "vote_average": 8.0,
                        "vote_count": 2000,
                    },
                    {
                        "id": 504,
                        "title": "Adult Film",
                        "adult": True,
                        "genre_ids": [18],
                        "vote_average": 8.0,
                        "vote_count": 500,
                    },
                    {
                        "id": 505,
                        "title": "Forced Hidden",
                        "genre_ids": [878],
                        "vote_average": 8.0,
                        "vote_count": 500,
                    },
                ]
            }
        if tmdb_id == 102:
            return {
                "results": [
                    {
                        "id": 501,
                        "title": "Blade Runner 2049",
                        "genre_ids": [878, 18],
                        "release_date": "2017-10-04",
                        "vote_average": 7.6,
                        "vote_count": 12000,
                        "popularity": 60.0,
                    },
                ]
            }
        return {"results": []}

    async def _mock_fetch_discover(
        kind: str,
        *,
        query: str | None = None,
        mode: str = "discover",
        page: int = 1,
        discover_params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "results": [
                {
                    "id": 506,
                    "title": "Ex Machina",
                    "genre_ids": [878, 18],
                    "release_date": "2015-01-21",
                    "vote_average": 7.6,
                    "vote_count": 11000,
                    "popularity": 45.0,
                },
            ]
        }

    async def _mock_fetch_details(
        kind: str,
        tmdb_id: int,
        *,
        append_to_response: str = "external_ids,keywords",
    ) -> dict[str, Any]:
        if tmdb_id == 503:
            return {
                "id": 503,
                "external_ids": {"imdb_id": "tt0503"},
                "keywords": {"keywords": [{"id": 210024, "name": "anime"}]},
            }
        return {
            "id": tmdb_id,
            "external_ids": {"imdb_id": f"tt0{tmdb_id}"},
            "keywords": {"keywords": [{"id": 999, "name": "dystopia"}]},
        }

    mock_client.fetch_recommendations = AsyncMock(side_effect=_mock_fetch_recs)
    mock_client.fetch_upstream_list_page = AsyncMock(side_effect=_mock_fetch_discover)
    mock_client.fetch_details = AsyncMock(side_effect=_mock_fetch_details)

    with patch("app.screen.recommendations.get_tmdb_client", return_value=mock_client):
        resp = await async_client.get("/api/v1/movies/for-you", headers=user_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["insufficient_history"] is False
        ids = [it["tmdb_id"] for it in body["items"]]
        assert ids[0] == 501
        assert 506 in ids
        assert 104 not in ids
        assert 502 not in ids
        assert 503 not in ids
        assert 504 not in ids
        assert 505 not in ids

        by_id = {it["tmdb_id"]: it for it in body["items"]}
        assert by_id[501]["reason"] == "Because you liked Inception & Interstellar"
        assert by_id[506]["reason"].startswith("Matches your taste:")

        resp_other = await async_client.get("/api/v1/movies/for-you", headers=second_user_headers)
        assert resp_other.status_code == 200
        assert resp_other.json()["insufficient_history"] is True


@pytest.mark.asyncio
async def test_tv_for_you_talk_shows_anibridge_and_total_tmdb_failure(
    db_session: AsyncSession,
    async_client: httpx.AsyncClient,
    sample_user: User,
    user_headers: dict[str, str],
) -> None:
    """Test /api/v1/tv/for-you excludes talk shows + AniBridge and handles total TMDB failure."""
    s1 = await _add_screen_media(
        db_session,
        kind="tv",
        tmdb_id=201,
        title="Severance",
        genres=["Drama", "Sci-Fi & Fantasy"],
    )
    s2 = await _add_screen_media(
        db_session, kind="tv", tmdb_id=202, title="Dark", genres=["Drama", "Mystery"]
    )
    s3 = await _add_screen_media(
        db_session,
        kind="tv",
        tmdb_id=203,
        title="Andor",
        genres=["Action & Adventure", "Sci-Fi & Fantasy"],
    )

    db_session.add_all(
        [
            LibraryEntry(user_id=sample_user.id, media_id=s1.id, status="completed"),
            Rating(user_id=sample_user.id, media_id=s1.id, rating=9),
            LibraryEntry(user_id=sample_user.id, media_id=s2.id, status="completed"),
            Rating(user_id=sample_user.id, media_id=s2.id, rating=9),
            LibraryEntry(user_id=sample_user.id, media_id=s3.id, status="completed"),
            AniBridgeMapping(
                source_provider="anilist",
                source_id=99001,
                source_scope=None,
                source_descriptor="anilist:99001",
                target_provider="tmdb_show",
                target_id=702,
                target_scope="s1",
                target_descriptor="tmdb:702:s1",
                source_range_raw="1-12",
                target_range_raw="1-12",
                source_start=1,
                source_end=12,
                target_segments=[],
            ),
        ]
    )
    await db_session.commit()

    mock_client = MagicMock()
    mock_client.fetch_recommendations = AsyncMock(
        return_value={
            "results": [
                {
                    "id": 701,
                    "name": "Silo",
                    "genre_ids": [18, 10765],
                    "first_air_date": "2023-05-05",
                    "vote_average": 8.2,
                    "vote_count": 1500,
                    "popularity": 55.0,
                },
                {
                    "id": 702,
                    "name": "AniBridge Mapped Anime",
                    "genre_ids": [18],
                    "vote_average": 8.9,
                    "vote_count": 2000,
                },
                {
                    "id": 703,
                    "name": "Late Night Talk",
                    "genre_ids": [10767, 35],
                    "vote_average": 7.0,
                    "vote_count": 500,
                },
            ]
        }
    )
    mock_client.fetch_upstream_list_page = AsyncMock(return_value={"results": []})
    mock_client.fetch_details = AsyncMock(
        return_value={
            "id": 701,
            "external_ids": {"imdb_id": "tt14688458"},
            "keywords": {"results": []},
        }
    )

    with patch("app.screen.recommendations.get_tmdb_client", return_value=mock_client):
        resp = await async_client.get("/api/v1/tv/for-you", headers=user_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert [it["tmdb_id"] for it in body["items"]] == [701]
        assert body["items"][0]["reason"].startswith("Because you liked ")

    for_you_recs_cache.clear()
    failing_client = MagicMock()
    failing_client.fetch_recommendations = AsyncMock(side_effect=TmdbApiError("TMDB down"))
    failing_client.fetch_upstream_list_page = AsyncMock(side_effect=TmdbApiError("TMDB down"))

    with patch("app.screen.recommendations.get_tmdb_client", return_value=failing_client):
        resp_fail = await async_client.get("/api/v1/tv/for-you", headers=user_headers)
        assert resp_fail.status_code == 200
        assert resp_fail.json()["items"] == []
        assert resp_fail.json()["insufficient_history"] is False


async def _add_tracked_show(
    session: AsyncSession,
    user: User,
    tmdb_id: int,
    status: str,
    *,
    genre: str = "Drama",
    score: int | None = None,
    season_scores: dict[int, int] | None = None,
    episodes: int = 0,
    watched_at: datetime | None = None,
) -> None:
    """Add a show to the library with its scores and the first `episodes` episodes watched."""
    media = await _add_screen_media(
        session, kind="tv", tmdb_id=tmdb_id, title=f"Show {tmdb_id}", genres=[genre]
    )
    session.add(LibraryEntry(user_id=user.id, media_id=media.id, status=status))
    if score is not None:
        session.add(Rating(user_id=user.id, media_id=media.id, rating=score))
    for season, value in (season_scores or {}).items():
        session.add(
            Rating(user_id=user.id, media_id=media.id, season_number=season, rating=value)
        )
    for episode in range(1, episodes + 1):
        session.add(
            WatchEvent(
                user_id=user.id,
                media_id=media.id,
                season_number=1,
                episode_number=episode,
                watched_at=watched_at,
            )
        )


@pytest.mark.asyncio
async def test_profile_uses_season_scores_and_shows_being_watched(
    db_session: AsyncSession, sample_user: User
) -> None:
    """Season scores stand in for a missing title score; three episodes make a like (R138)."""
    add = partial(_add_tracked_show, db_session, sample_user)
    await add(1, "completed", season_scores={1: 2})
    await add(2, "watching", season_scores={1: 9, 2: 10})  # 9.5 rounds up to 10
    await add(3, "completed", score=9, season_scores={1: 1})  # the title score wins
    await add(4, "completed", season_scores={0: 1})  # specials don't count
    await add(5, "watching", episodes=3)
    await add(6, "watching", episodes=2)
    await add(7, "watching", episodes=5, score=5)
    await db_session.commit()

    profile = await fetch_user_recommendation_profile(db_session, sample_user.id, "tv")

    weights = {s.external_id: s.weight for s in profile.positive_seeds}
    assert weights == pytest.approx({2: 3.0, 3: 2.4, 4: 1.0, 5: 0.8})
    assert profile.negative_external_ids == {1}
    assert profile.eligible_count == 6  # all but the show with two episodes


@pytest.mark.asyncio
async def test_profile_weighs_recent_watches_more(
    db_session: AsyncSession, sample_user: User
) -> None:
    """The extra weight of a watch halves every 180 days; unknown dates get none (R138)."""
    day = date(2027, 1, 1)
    now = datetime(2027, 1, 1, 12, tzinfo=UTC)
    add = partial(_add_tracked_show, db_session, sample_user, status="completed", episodes=1)
    await add(1, watched_at=now)
    await add(2, watched_at=now - timedelta(days=180))
    await add(3, watched_at=None)
    await add(4, watched_at=now + timedelta(days=3))
    await db_session.commit()

    profile = await fetch_user_recommendation_profile(db_session, sample_user.id, "tv", day=day)
    weights = {s.external_id: s.weight for s in profile.positive_seeds}
    assert weights == pytest.approx({1: 1.5, 2: 1.25, 3: 1.0, 4: 1.5})

    same_day = await fetch_user_recommendation_profile(db_session, sample_user.id, "tv", day=day)
    next_day = await fetch_user_recommendation_profile(
        db_session, sample_user.id, "tv", day=day + timedelta(days=1)
    )
    assert same_day.fingerprint == profile.fingerprint
    assert next_day.fingerprint != profile.fingerprint


def test_lookup_seeds_change_daily_and_prefer_the_best_liked() -> None:
    """The draw is stable within a day, reaches every favourite, and favours high weights."""

    def seed(external_id: int, weight: float) -> RecommendationSeed:
        return RecommendationSeed(
            media_id=uuid.uuid4(),
            external_id=external_id,
            title="",
            weight=weight,
            user_rating=None,
            is_favourite=False,
            status="completed",
            last_watched=None,
        )

    loved = [seed(i, 3.0) for i in range(40)]
    seeds = [*loved, *(seed(i, 1.0) for i in range(100, 300))]
    first = date(2027, 1, 1)
    draws = [
        [s.external_id for s in pick_lookup_seeds(seeds, 8, first + timedelta(days=n))]
        for n in range(60)
    ]
    assert draws[0] == [s.external_id for s in pick_lookup_seeds(seeds, 8, first)]
    assert all(len(set(draw)) == 8 for draw in draws)
    assert draws[0] != draws[1]
    picked = [external_id for draw in draws for external_id in draw]
    assert {s.external_id for s in loved} <= set(picked)
    assert sum(external_id < 40 for external_id in picked) > len(picked) * 0.7
    assert len(pick_lookup_seeds(seeds[:3], 8, first)) == 3


@pytest.mark.asyncio
async def test_all_likes_and_dislikes_shape_the_taste(
    db_session: AsyncSession, sample_user: User
) -> None:
    """Likes past the first 15 and dislikes past the first 20 change the order (R138)."""
    add = partial(_add_tracked_show, db_session, sample_user)
    for i in range(1, 16):
        await add(i, "completed", genre="Drama", score=8)
    for i in range(16, 36):
        await add(i, "completed", genre="Mystery")
    for i in range(36, 56):
        await add(i, "dropped", genre="Western")
    for i in range(56, 116):
        await add(i, "dropped", genre="Comedy")
    await db_session.commit()

    def show(tmdb_id: int, *genre_ids: int) -> dict[str, Any]:
        return {"id": tmdb_id, "name": f"New {tmdb_id}", "genre_ids": list(genre_ids)}

    client = MagicMock()
    client.fetch_recommendations = AsyncMock(return_value={"results": []})
    client.fetch_details = AsyncMock(return_value={})
    client.fetch_upstream_list_page = AsyncMock(
        # Drama + Comedy, Mystery, Drama + Mystery
        return_value={"results": [show(901, 18, 35), show(902, 9648), show(903, 18, 9648)]}
    )
    result = await get_screen_recommendations(
        db_session, "tv", user_id=sample_user.id, tmdb_client=client
    )

    assert client.fetch_recommendations.await_count == 8
    reasons = {item.tmdb_id: item.reason for item in result.items}
    assert reasons[902] == "Matches your taste: Mystery"
    # Drama's 27 less half of Comedy's 30 falls behind Mystery's 20
    assert [item.tmdb_id for item in result.items] == [903, 902, 901]
