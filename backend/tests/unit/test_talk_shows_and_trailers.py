"""Unit tests for Talk Show filtering, YouTube trailer extraction, and Season score enrichment."""

from __future__ import annotations

from typing import Any

from app.screen.schemas import MovieDetailResponse, SeasonSummaryItem, ShowDetailResponse
from app.screen.service import (
    TALK_SHOW_GENRE_ID,
    extract_youtube_trailer_url,
    is_talk_show,
)


def test_is_talk_show_by_genre_id() -> None:
    item = {"id": 1, "genre_ids": [18, TALK_SHOW_GENRE_ID]}
    assert is_talk_show(item) is True

    non_talk = {"id": 2, "genre_ids": [18, 10765]}
    assert is_talk_show(non_talk) is False


def test_is_talk_show_by_type_or_genre_name() -> None:
    assert is_talk_show({"id": 1, "type": "Talk Show"}) is True
    assert is_talk_show({"id": 1, "type": "talk show"}) is True
    assert is_talk_show({"id": 1, "genres": [{"id": 999, "name": "Talk"}]}) is True
    assert is_talk_show({"id": 1, "genres": ["Talk Show"]}) is True
    assert is_talk_show({"id": 1, "type": "Scripted"}) is False


def test_extract_youtube_trailer_url_prefers_trailer() -> None:
    raw_details: dict[str, Any] = {
        "videos": {
            "results": [
                {
                    "site": "YouTube",
                    "type": "Behind the Scenes",
                    "key": "bts123",
                },
                {
                    "site": "YouTube",
                    "type": "Teaser",
                    "key": "teaser456",
                },
                {
                    "site": "YouTube",
                    "type": "Trailer",
                    "key": "trailer789",
                },
            ]
        }
    }
    url = extract_youtube_trailer_url(raw_details)
    assert url == "https://www.youtube.com/watch?v=trailer789"


def test_extract_youtube_trailer_url_fallback_to_teaser() -> None:
    raw_details: dict[str, Any] = {
        "videos": {
            "results": [
                {
                    "site": "Vimeo",
                    "type": "Trailer",
                    "key": "vimeo123",
                },
                {
                    "site": "YouTube",
                    "type": "Teaser",
                    "key": "teaser456",
                },
            ]
        }
    }
    url = extract_youtube_trailer_url(raw_details)
    assert url == "https://www.youtube.com/watch?v=teaser456"


def test_extract_youtube_trailer_url_none_when_empty() -> None:
    assert extract_youtube_trailer_url({}) is None
    assert extract_youtube_trailer_url({"videos": None}) is None
    assert extract_youtube_trailer_url({"videos": {"results": []}}) is None


def test_season_summary_item_scores() -> None:
    item = SeasonSummaryItem(
        season_number=1,
        name="Season 1",
        episode_count=10,
        tmdb_vote_average=8.4,
        imdb_rating=8.7,
    )
    assert item.tmdb_vote_average == 8.4
    assert item.imdb_rating == 8.7


def test_movie_and_show_detail_trailer_url() -> None:
    import uuid

    movie = MovieDetailResponse(
        media_id=uuid.uuid4(),
        tmdb_id=123,
        title="Test Movie",
        tmdb_url="https://tmdb/123",
        trailer_url="https://www.youtube.com/watch?v=abc1234",
    )
    assert movie.trailer_url == "https://www.youtube.com/watch?v=abc1234"

    show = ShowDetailResponse(
        media_id=uuid.uuid4(),
        tmdb_id=456,
        name="Test Show",
        tmdb_url="https://tmdb/456",
        trailer_url="https://www.youtube.com/watch?v=def5678",
    )
    assert show.trailer_url == "https://www.youtube.com/watch?v=def5678"
