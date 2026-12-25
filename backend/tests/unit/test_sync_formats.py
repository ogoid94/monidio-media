"""The formats of Stremio and Nuvio (INGESTION §8)."""

from __future__ import annotations

import base64
import zlib
from datetime import UTC, datetime
from typing import Any

import pytest

from app.sync.cinemeta import Video, parse_series
from app.sync.remote import from_millis, parse_ref
from app.sync.stremio import parse_item, read_watched, write_watched

NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)


def _videos(count: int, *, first: int = 1) -> list[Video]:
    return [Video(f"tt1:1:{n}", 1, n, "2020") for n in range(first, first + count)]


def test_watched_list_known_value() -> None:
    """Bits count from the lowest one; 0b00010111 = episodes 1, 2, 3 and 5."""
    value = "tt1:1:5:5:" + base64.b64encode(zlib.compress(b"\x17\x00")).decode()
    assert read_watched(value, _videos(9)) == {0, 1, 2, 4}


@pytest.mark.parametrize("watched", [{0}, {0, 1, 2}, {8}, {3, 7, 8, 15, 16, 19}])
def test_watched_list_round_trip(watched: set[int]) -> None:
    videos = _videos(20)
    assert read_watched(write_watched(watched, videos), videos) == watched


def test_watched_list_follows_a_changed_episode_list() -> None:
    value = write_watched({2, 4}, _videos(9))
    with_two_more_in_front = [Video("a", 0, 1, ""), Video("b", 0, 2, ""), *_videos(12)]
    assert read_watched(value, with_two_more_in_front) == {4, 6}
    without_the_first = _videos(8, first=2)
    assert read_watched(value, without_the_first) == {1, 3}


@pytest.mark.parametrize(
    "value",
    [
        "", "tt1:1:5", "tt1:1:5:x:AAAA", "tt1:1:5:5:not base64!", "tt1:1:5:5:AAAA",
        "gone:9:9:5:" + base64.b64encode(zlib.compress(b"\x17")).decode(),
    ],
)
def test_unreadable_watched_list(value: str) -> None:
    assert read_watched(value, _videos(9)) is None


def test_watched_list_cannot_fill_the_memory() -> None:
    bomb = base64.b64encode(zlib.compress(b"\xff" * 50_000_000)).decode()
    assert read_watched(f"tt1:1:5:5:{bomb}", _videos(9)) == set(range(9))


def _item(**changes: Any) -> dict[str, Any]:
    state = changes.pop("state", {})
    return {"_id": "tt1", "type": "series", "name": "Show", "state": state, **changes}


def _parse(item: dict[str, Any], synced_at: datetime | None = None) -> Any:
    version = round(datetime(2026, 12, 24, tzinfo=UTC).timestamp() * 1000)
    return parse_item(item, version, _videos(5), synced_at=synced_at, now=NOW)


def test_only_the_last_played_episode_has_a_date_at_first() -> None:
    state = {
        "watched": write_watched({0, 1, 2}, _videos(5)),
        "video_id": "tt1:1:3",
        "lastWatched": "2026-12-20T20:00:00Z",
    }
    played = datetime(2026, 12, 20, 20, tzinfo=UTC)
    title = _parse(_item(state=state))
    assert title.watched == {"1:1": None, "1:2": None, "1:3": played}
    # Later, what is new since the last sync was watched around then
    title = _parse(_item(state=state), synced_at=datetime(2026, 12, 19, tzinfo=UTC))
    assert title.watched["1:2"] == played


def test_library_flags_and_movie_counts() -> None:
    assert _parse(_item()).in_library
    assert not _parse(_item(removed=True)).in_library
    assert not _parse(_item(temp=True)).in_library
    movie = _parse(_item(type="movie", state={"timesWatched": 2, "lastWatched": ""}))
    assert (movie.plays, movie.watched) == (2, {"": None})
    marked = _parse(_item(type="movie", state={"flaggedWatched": 1}))
    assert marked.watched == {"": None}
    assert _parse(_item(type="movie", state={"timeOffset": 5000})).watched == {}


def test_unclear_history_is_a_problem_not_a_guess() -> None:
    title = _parse(_item(state={"watched": "gone:1:1:3:eJwTBQAAFwAX"}))
    assert title.watched == {} and title.problem


def test_dates_of_other_devices() -> None:
    assert from_millis(0, NOW) is None
    assert from_millis("x", NOW) is None
    assert from_millis(10**18, NOW) is None
    assert from_millis(round(NOW.timestamp() * 1000) + 60_000, NOW) == NOW


def test_ids() -> None:
    def parse(external_id: str) -> Any:
        ref = parse_ref(external_id, "movie", "x")
        return ref and (ref.imdb_id, ref.tmdb_id)

    assert parse("tt0133093") == ("tt0133093", None)
    assert parse("tmdb:603") == parse("tmdb:movie:603") == (None, 603)
    assert parse("kitsu:7442") is None
    assert parse("tmdb:abc") is None


def test_catalogue_order_and_gaps() -> None:
    series = parse_series(
        {
            "name": "Show",
            "videos": [
                {"id": "c", "season": 1, "number": 2, "released": "2020"},
                {"id": "a", "season": 0, "episode": 1},
                {"id": "b", "season": 1, "episode": 1},
                {"id": "x", "season": None, "episode": 3},
                {"season": 1, "episode": 4},
                "broken",
            ],
        }
    )
    assert [video.id for video in series.videos] == ["x", "a", "b", "c"]
    state = {"watched": write_watched({0, 2}, series.videos)}  # "x" counts but is no episode
    assert set(
        parse_item(_item(state=state), 1, series.videos, synced_at=None, now=NOW).watched
    ) == {"1:1"}
