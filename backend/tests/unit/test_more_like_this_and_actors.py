"""Unit tests for More Like This (Movie, TV, Anime) and Actor Detail Page (/actors/{id})."""

from __future__ import annotations

import uuid
from decimal import Decimal

import httpx
import pytest

from app.anime.service import get_anime_detail
from app.screen.client import ANIMATION_GENRE_ID, TmdbApiClient
from app.screen.models import TmdbExternal
from app.screen.service import get_movie_detail, get_person_detail, get_show_detail
from tests.unit.test_m1_anime import InMemoryAnimeSession
from tests.unit.test_m2_screen_imdb import InMemoryM2Session


@pytest.mark.asyncio
async def test_movie_and_show_detail_include_filtered_similar_items() -> None:
    """Movie and Show details populate `similar` from TMDB recommendations/similar."""
    session = InMemoryM2Session()
    session.imdb_ratings["tt0816692"] = {
        "tconst": "tt0816692",
        "rating": Decimal("8.7"),
        "votes": 1900000,
    }
    session.add(
        TmdbExternal(
            kind="movie",
            tmdb_id=157336,
            imdb_id="tt0816692",
            has_anime_keyword=False,
        )
    )
    await session.flush()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/3/movie/27205":
            return httpx.Response(
                200,
                json={
                    "id": 27205,
                    "title": "Inception",
                    "release_date": "2010-07-15",
                    "runtime": 148,
                    "genres": [{"id": 878, "name": "Science Fiction"}],
                    "credits": {
                        "cast": [
                            {
                                "id": 6193,
                                "name": "Leonardo DiCaprio",
                                "character": "Dom Cobb",
                                "profile_path": "/leo.jpg",
                            }
                        ],
                        "crew": [
                            {
                                "id": 525,
                                "name": "Christopher Nolan",
                                "job": "Director",
                            }
                        ],
                    },
                    "keywords": {"keywords": []},
                    "external_ids": {"imdb_id": "tt1375666"},
                    "videos": {"results": []},
                    "recommendations": {
                        "results": [
                            {
                                "id": 157336,
                                "title": "Interstellar",
                                "release_date": "2014-11-05",
                                "poster_path": "/interstellar.jpg",
                                "vote_average": 8.4,
                                "vote_count": 32000,
                                "genre_ids": [878, 18],
                                "original_language": "en",
                                "adult": False,
                            },
                            {
                                # Anime movie via AN-SEG-2 fallback -> must be excluded
                                "id": 372058,
                                "title": "Your Name.",
                                "release_date": "2016-08-26",
                                "poster_path": "/yourname.jpg",
                                "vote_average": 8.5,
                                "vote_count": 10000,
                                "genre_ids": [ANIMATION_GENRE_ID, 18],
                                "original_language": "ja",
                                "adult": False,
                            },
                            {
                                # Adult item -> must be excluded
                                "id": 999991,
                                "title": "Adult Movie",
                                "release_date": "2020-01-01",
                                "adult": True,
                            },
                        ]
                    },
                    "similar": {
                        "results": [
                            # Duplicate of Interstellar -> should be deduplicated
                            {
                                "id": 157336,
                                "title": "Interstellar",
                                "release_date": "2014-11-05",
                            },
                            {
                                "id": 1124,
                                "title": "The Prestige",
                                "release_date": "2006-10-19",
                                "poster_path": "/prestige.jpg",
                                "vote_average": 8.2,
                                "vote_count": 15000,
                                "genre_ids": [18, 9648],
                                "original_language": "en",
                                "adult": False,
                            },
                        ]
                    },
                },
            )
        if path == "/3/tv/1396":
            return httpx.Response(
                200,
                json={
                    "id": 1396,
                    "name": "Breaking Bad",
                    "first_air_date": "2008-01-20",
                    "number_of_seasons": 5,
                    "number_of_episodes": 62,
                    "genres": [{"id": 18, "name": "Drama"}],
                    "created_by": [{"id": 66633, "name": "Vince Gilligan"}],
                    "credits": {"cast": []},
                    "keywords": {"results": []},
                    "external_ids": {"imdb_id": "tt0903747"},
                    "videos": {"results": []},
                    "seasons": [],
                    "recommendations": {
                        "results": [
                            {
                                "id": 60059,
                                "name": "Better Call Saul",
                                "first_air_date": "2015-02-08",
                                "poster_path": "/bcs.jpg",
                                "vote_average": 8.6,
                                "vote_count": 5000,
                                "genre_ids": [18, 80],
                                "original_language": "en",
                                "origin_country": ["US"],
                                "adult": False,
                            },
                            {
                                # Talk show genre 10767 -> must be excluded
                                "id": 88888,
                                "name": "Talking Bad",
                                "first_air_date": "2013-08-11",
                                "genre_ids": [10767],
                                "original_language": "en",
                                "origin_country": ["US"],
                                "adult": False,
                            },
                        ]
                    },
                    "similar": {"results": []},
                },
            )
        return httpx.Response(404)

    http_client = httpx.AsyncClient(
        base_url="https://api.themoviedb.org/3",
        transport=httpx.MockTransport(handler),
    )
    client = TmdbApiClient(
        api_key="test-key",
        http_client=http_client,
    )

    movie_detail = await get_movie_detail(session, 27205, tmdb_client=client)  # type: ignore[arg-type]
    assert movie_detail is not None
    assert [item.tmdb_id for item in movie_detail.similar] == [157336, 1124]
    assert movie_detail.similar[0].title == "Interstellar"
    assert movie_detail.similar[0].imdb_rating == 8.7
    assert movie_detail.cast[0].id == 6193
    assert movie_detail.directors[0].id == 525

    show_detail = await get_show_detail(session, 1396, tmdb_client=client)  # type: ignore[arg-type]
    assert show_detail is not None
    assert [item.tmdb_id for item in show_detail.similar] == [60059]
    assert show_detail.similar[0].title == "Better Call Saul"


@pytest.mark.asyncio
async def test_get_person_detail_parses_bio_and_deduplicates_credits() -> None:
    """Actor detail endpoint returns biography, personal info, and deduplicated credits."""
    session = InMemoryM2Session()
    session.imdb_ratings["tt1375666"] = {
        "tconst": "tt1375666",
        "rating": Decimal("8.8"),
        "votes": 2500000,
    }
    session.add(
        TmdbExternal(
            kind="movie",
            tmdb_id=27205,
            imdb_id="tt1375666",
            has_anime_keyword=False,
        )
    )
    await session.flush()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/3/person/6193":
            return httpx.Response(
                200,
                json={
                    "id": 6193,
                    "name": "Leonardo DiCaprio",
                    "biography": (
                        "Leonardo Wilhelm DiCaprio is an American actor and film producer."
                    ),
                    "birthday": "1974-11-11",
                    "deathday": None,
                    "place_of_birth": "Los Angeles, California, USA",
                    "known_for_department": "Acting",
                    "profile_path": "/leo.jpg",
                    "external_ids": {"imdb_id": "nm0000138"},
                    "combined_credits": {
                        "cast": [
                            {
                                "id": 27205,
                                "media_type": "movie",
                                "title": "Inception",
                                "character": "Dom Cobb",
                                "release_date": "2010-07-15",
                                "poster_path": "/inception.jpg",
                                "vote_average": 8.4,
                                "vote_count": 35000,
                                "popularity": 120.5,
                                "genre_ids": [878, 28],
                                "original_language": "en",
                                "adult": False,
                            },
                            {
                                # Duplicate credit for same movie with second role name
                                "id": 27205,
                                "media_type": "movie",
                                "title": "Inception",
                                "character": "The Architect (uncredited)",
                                "release_date": "2010-07-15",
                                "poster_path": "/inception.jpg",
                                "vote_average": 8.4,
                                "vote_count": 35000,
                                "popularity": 120.5,
                                "genre_ids": [878, 28],
                                "original_language": "en",
                                "adult": False,
                            },
                            {
                                "id": 106646,
                                "media_type": "movie",
                                "title": "The Wolf of Wall Street",
                                "character": "Jordan Belfort",
                                "release_date": "2013-12-25",
                                "poster_path": "/wolf.jpg",
                                "vote_average": 8.0,
                                "vote_count": 23000,
                                "popularity": 95.0,
                                "genre_ids": [80, 18, 35],
                                "original_language": "en",
                                "adult": False,
                            },
                            {
                                # Talk show guest appearance -> should be excluded
                                "id": 99901,
                                "media_type": "tv",
                                "name": "The Tonight Show",
                                "character": "Self - Guest",
                                "first_air_date": "2014-01-01",
                                "genre_ids": [10767],
                                "original_language": "en",
                                "origin_country": ["US"],
                                "adult": False,
                            },
                            {
                                # Reality "Self" appearance -> should be excluded
                                "id": 99902,
                                "media_type": "tv",
                                "name": "Award Ceremony Live",
                                "character": "Himself",
                                "first_air_date": "2016-02-28",
                                "genre_ids": [10764],
                                "original_language": "en",
                                "origin_country": ["US"],
                                "adult": False,
                            },
                        ]
                    },
                },
            )
        return httpx.Response(404)

    http_client = httpx.AsyncClient(
        base_url="https://api.themoviedb.org/3",
        transport=httpx.MockTransport(handler),
    )
    client = TmdbApiClient(
        api_key="test-key",
        http_client=http_client,
    )

    person = await get_person_detail(session, 6193, tmdb_client=client)  # type: ignore[arg-type]
    assert person is not None
    assert person.id == 6193
    assert person.name == "Leonardo DiCaprio"
    assert person.birthday == "1974-11-11"
    assert person.place_of_birth == "Los Angeles, California, USA"
    assert person.imdb_id == "nm0000138"
    assert person.imdb_url == "https://www.imdb.com/name/nm0000138/"
    assert person.tmdb_url == "https://www.themoviedb.org/person/6193"
    assert len(person.credits) == 2
    assert person.credits[0].tmdb_id == 27205
    assert person.credits[0].character == "Dom Cobb / The Architect (uncredited)"
    assert person.credits[0].imdb_rating == 8.8
    assert person.credits[1].tmdb_id == 106646

    missing = await get_person_detail(session, 404404, tmdb_client=client)  # type: ignore[arg-type]
    assert missing is None


@pytest.mark.asyncio
async def test_anime_detail_includes_similar_from_recommendations_and_genre_fallback() -> None:
    """Anime detail populates `similar` from AnimeRecommendation + genre overlap fallback."""
    session = InMemoryAnimeSession()
    session.anime_entries[1] = {
        "anilist_id": 1,
        "media_id": uuid.uuid4(),
        "title_english": "Cowboy Bebop",
        "title_romaji": "Cowboy Bebop",
        "genres": ["Action", "Sci-Fi", "Space"],
        "popularity": 50000,
        "is_adult": False,
    }
    session.anime_entries[2] = {
        "anilist_id": 2,
        "media_id": uuid.uuid4(),
        "title_english": "Samurai Champloo",
        "title_romaji": "Samurai Champloo",
        "genres": ["Action", "Adventure"],
        "popularity": 40000,
        "is_adult": False,
    }
    session.anime_entries[3] = {
        "anilist_id": 3,
        "media_id": uuid.uuid4(),
        "title_english": "Trigun",
        "title_romaji": "Trigun",
        "genres": ["Action", "Sci-Fi"],
        "popularity": 35000,
        "is_adult": False,
    }
    session.anime_entries[4] = {
        "anilist_id": 4,
        "media_id": uuid.uuid4(),
        "title_english": "Adult Sci-Fi",
        "title_romaji": "Adult Sci-Fi",
        "genres": ["Action", "Sci-Fi"],
        "popularity": 99999,
        "is_adult": True,
    }
    session.anime_recommendations[(1, 2)] = {
        "anilist_id": 1,
        "rec_anilist_id": 2,
        "rating": 85,
    }

    detail = await get_anime_detail(session, 1, show_adult=False)  # type: ignore[arg-type]
    assert detail is not None
    assert [c.anilist_id for c in detail.similar] == [2, 3]
    assert detail.similar[0].display_title == "Samurai Champloo"
    assert detail.similar[1].display_title == "Trigun"
