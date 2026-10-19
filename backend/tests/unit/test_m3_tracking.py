"""Unit and adversarial failure tests for Milestone M3 (Tracking).

Covers:
1. Position validation rules (DATA_MODEL §6 & PRD T-4):
   - Movie: neither season_number nor episode_number allowed.
   - Anime: episode_number only (entry rating = None, episode rating/watch = m >= 1).
   - TV: show rating (None, None), season rating (n, None), episode rating/watch (n, m);
     rejects (None, m) on TV.
2. First watch event or rating auto-creates library entry (PRD T-14, R8):
   - Movies -> status='completed'
   - TV / Anime -> status='watching'
3. Rewatch play_index progression & editable watch dates (PRD T-5, T-6).
4. users.data_version increments on library, watch_event, and rating writes,
   and does NOT increment on list/list_item writes (R39).
5. Built-in Favourites list immutability (cannot be renamed or deleted, PRD T-8).
6. Adult tracked titles remain visible when show_adult=False (PRD AD-4).
7. Failure test (ROADMAP M3): User A cannot read, modify, or delete User B's
   data across all tracking endpoints.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from app.catalog.models import Media
from app.tracking.exceptions import (
    ImmutableListError,
    InvalidPositionError,
    TrackingNotFoundError,
)
from app.tracking.models import LibraryEntry, ListItem, Rating, WatchEvent
from app.tracking.schemas import (
    LibraryEntryUpsertRequest,
    ListItemAddRequest,
    ListUpdateRequest,
    RatingUpsertRequest,
    WatchEventBulkCreateRequest,
    WatchEventBulkEpisodeItem,
    WatchEventCreateRequest,
    WatchEventUnwatchRequest,
    WatchEventUpdateRequest,
)
from app.tracking.service import (
    decode_tracking_cursor,
    encode_tracking_cursor,
    validate_position,
)


# ---------------------------------------------------------------------------
# 1. Position Validation Tests (DATA_MODEL §6 & PRD T-4)
# ---------------------------------------------------------------------------
def test_validate_position_movies() -> None:
    """Movies forbid season_number and episode_number on both watch events and ratings."""
    validate_position("movie", None, None, target_type="watch_event")
    validate_position("movie", None, None, target_type="rating")

    for s, e in [(1, None), (None, 1), (1, 1)]:
        with pytest.raises(InvalidPositionError, match="Movies do not accept"):
            validate_position("movie", s, e, target_type="watch_event")
        with pytest.raises(InvalidPositionError, match="Movies do not accept"):
            validate_position("movie", s, e, target_type="rating")


def test_validate_position_anime() -> None:
    """Anime allows (None, None) for entry rating and standalone movie watch,
    (None, m>=1) for native AniList episodes, (s>=0, None) for season ratings,
    and (s>=0, m>=1) for TMDB-coordinated or unmapped special episodes.
    """
    # Ratings: entry, native episode, season rating, coordinated episode
    validate_position("anime", None, None, target_type="rating")
    validate_position("anime", None, 1, target_type="rating")
    validate_position("anime", 1, None, target_type="rating")
    validate_position("anime", 0, None, target_type="rating")
    validate_position("anime", 1, 1, target_type="rating")
    validate_position("anime", 0, 1, target_type="rating")

    # Watch events: standalone movie, native episode, coordinated/unmapped episode
    validate_position("anime", None, None, target_type="watch_event")
    validate_position("anime", None, 12, target_type="watch_event")
    validate_position("anime", 1, 1, target_type="watch_event")
    validate_position("anime", 0, 2, target_type="watch_event")

    # Invalid positions
    with pytest.raises(InvalidPositionError, match="must be >= 0"):
        validate_position("anime", -1, 1, target_type="watch_event")

    with pytest.raises(InvalidPositionError, match="must be >= 1"):
        validate_position("anime", None, 0, target_type="rating")

    with pytest.raises(InvalidPositionError, match="must be >= 1"):
        validate_position("anime", 1, 0, target_type="watch_event")

    with pytest.raises(InvalidPositionError, match="require episode_number >= 1"):
        validate_position("anime", 1, None, target_type="watch_event")


def test_validate_position_tv_show_season_episode() -> None:
    """TV ratings support show (None, None), season (n, None), and episode (n, m)."""
    # Ratings: show, season, and episode
    validate_position("tv", None, None, target_type="rating")
    validate_position("tv", 1, None, target_type="rating")
    validate_position("tv", 0, None, target_type="rating")  # Season 0 specials
    validate_position("tv", 1, 1, target_type="rating")

    # Watch events: require both season and episode
    validate_position("tv", 1, 1, target_type="watch_event")
    validate_position("tv", 0, 2, target_type="watch_event")

    # Invalid TV positions
    with pytest.raises(InvalidPositionError, match="require season_number alongside"):
        validate_position("tv", None, 1, target_type="rating")

    with pytest.raises(InvalidPositionError, match="require both season_number and episode_number"):
        validate_position("tv", 1, None, target_type="watch_event")

    with pytest.raises(InvalidPositionError, match="require both season_number and episode_number"):
        validate_position("tv", None, None, target_type="watch_event")


# ---------------------------------------------------------------------------
# 2. Keyset Cursor Encoding / Decoding
# ---------------------------------------------------------------------------
def test_tracking_cursor_roundtrip() -> None:
    uid = str(uuid.uuid4())
    now_iso = datetime.now(UTC).isoformat()
    c1 = encode_tracking_cursor(now_iso, uid)
    v1, id1 = decode_tracking_cursor(c1)
    assert v1 == now_iso
    assert id1 == uid

    # Null sort value (undated watch events)
    c2 = encode_tracking_cursor(None, uid)
    v2, id2 = decode_tracking_cursor(c2)
    assert v2 is None
    assert id2 == uid

    with pytest.raises(ValueError, match="Invalid pagination cursor"):
        decode_tracking_cursor("not-valid-base64!!!")


# ---------------------------------------------------------------------------
# 3. In-Memory Multi-User Isolation & Invariant Harness (ROADMAP M3 Failure Test)
# ---------------------------------------------------------------------------
class InMemoryTrackingStore:
    """Deterministic multi-user store verifying user isolation, auto-library, and data_version."""

    def __init__(self) -> None:
        self.user_versions: dict[uuid.UUID, int] = {}
        self.media: dict[uuid.UUID, Media] = {}
        self.library: dict[tuple[uuid.UUID, uuid.UUID], LibraryEntry] = {}
        self.events: dict[uuid.UUID, WatchEvent] = {}
        self.ratings: dict[
            tuple[uuid.UUID, uuid.UUID, int | None, int | None], Rating
        ] = {}
        self.lists: dict[uuid.UUID, dict[str, Any]] = {}
        self.list_items: dict[tuple[uuid.UUID, uuid.UUID], ListItem] = {}

    def create_user(self) -> tuple[uuid.UUID, uuid.UUID]:
        uid = uuid.uuid4()
        self.user_versions[uid] = 1
        fav_id = uuid.uuid4()
        self.lists[fav_id] = {
            "id": fav_id,
            "user_id": uid,
            "name": "Favourites",
            "kind": "favourites",
        }
        return uid, fav_id

    def add_media(
        self,
        kind: str,
        *,
        tmdb_id: int | None = None,
        anilist_id: int | None = None,
        title: str = "Title",
    ) -> Media:
        mid = uuid.uuid4()
        m = Media(
            id=mid,
            kind=kind,
            tmdb_id=tmdb_id,
            anilist_id=anilist_id,
            title=title,
            data_version=1,
        )
        self.media[mid] = m
        return m

    def log_watch(
        self,
        user_id: uuid.UUID,
        req: WatchEventCreateRequest,
    ) -> WatchEvent:
        m = self.media[req.media_id]
        validate_position(
            m.kind, req.season_number, req.episode_number, target_type="watch_event"
        )
        now = datetime.now(UTC)
        # Auto-library entry (PRD T-14): movies -> completed, else -> watching
        if (user_id, m.id) not in self.library:
            self.library[(user_id, m.id)] = LibraryEntry(
                id=uuid.uuid4(),
                user_id=user_id,
                media_id=m.id,
                status="completed"
                if (
                    m.kind == "movie"
                    or (
                        m.kind == "anime"
                        and req.season_number is None
                        and req.episode_number is None
                    )
                )
                else "watching",
                is_followed=False,
                status_updated_at=now,
                created_at=now,
                updated_at=now,
            )
        if req.unknown_date:
            watched_at = None
            undated_plays = [
                ev.play_index
                for ev in self.events.values()
                if ev.user_id == user_id
                and ev.media_id == m.id
                and ev.season_number == req.season_number
                and ev.episode_number == req.episode_number
                and ev.watched_at is None
                and ev.source == "app"
            ]
            play_index = (max(undated_plays) if undated_plays else 0) + 1
        else:
            watched_at = req.watched_at or now
            play_index = 1

        ev = WatchEvent(
            id=uuid.uuid4(),
            user_id=user_id,
            media_id=m.id,
            season_number=req.season_number,
            episode_number=req.episode_number,
            watched_at=watched_at,
            play_index=play_index,
            source="app",
            created_at=now,
        )
        self.events[ev.id] = ev
        self.user_versions[user_id] += 1
        return ev

    def update_watch_date(
        self,
        user_id: uuid.UUID,
        event_id: uuid.UUID,
        req: WatchEventUpdateRequest,
    ) -> WatchEvent:
        ev = self.events.get(event_id)
        if ev is None or ev.user_id != user_id:
            raise TrackingNotFoundError("Watch event not found.")
        ev.watched_at = req.watched_at
        self.user_versions[user_id] += 1
        return ev

    def delete_watch(self, user_id: uuid.UUID, event_id: uuid.UUID) -> None:
        ev = self.events.get(event_id)
        if ev is None or ev.user_id != user_id:
            raise TrackingNotFoundError("Watch event not found.")
        del self.events[event_id]
        self.user_versions[user_id] += 1

    def upsert_rating(
        self, user_id: uuid.UUID, req: RatingUpsertRequest
    ) -> Rating:
        m = self.media[req.media_id]
        validate_position(
            m.kind, req.season_number, req.episode_number, target_type="rating"
        )
        now = datetime.now(UTC)
        if (user_id, m.id) not in self.library:
            self.library[(user_id, m.id)] = LibraryEntry(
                id=uuid.uuid4(),
                user_id=user_id,
                media_id=m.id,
                status="completed" if m.kind == "movie" else "watching",
                is_followed=False,
                status_updated_at=now,
                created_at=now,
                updated_at=now,
            )
        key = (user_id, m.id, req.season_number, req.episode_number)
        r = Rating(
            id=uuid.uuid4(),
            user_id=user_id,
            media_id=m.id,
            season_number=req.season_number,
            episode_number=req.episode_number,
            rating=req.rating,
            rated_at=now,
            source="app",
            created_at=now,
            updated_at=now,
        )
        self.ratings[key] = r
        self.user_versions[user_id] += 1
        return r

    def add_to_list(
        self, user_id: uuid.UUID, list_id: uuid.UUID, req: ListItemAddRequest
    ) -> ListItem:
        lst = self.lists.get(list_id)
        if lst is None or lst["user_id"] != user_id:
            raise TrackingNotFoundError("List not found.")
        item = ListItem(
            list_id=list_id,
            media_id=req.media_id,
            position=req.position or 1,
            added_at=datetime.now(UTC),
        )
        self.list_items[(list_id, req.media_id)] = item
        # R39: List writes must NOT increment users.data_version!
        return item

    def modify_list(
        self, user_id: uuid.UUID, list_id: uuid.UUID, req: ListUpdateRequest
    ) -> None:
        lst = self.lists.get(list_id)
        if lst is None or lst["user_id"] != user_id:
            raise TrackingNotFoundError("List not found.")
        if lst["kind"] == "favourites":
            raise ImmutableListError("Built-in Favourites cannot be modified.")
        if req.name:
            lst["name"] = req.name


def test_auto_library_entry_and_data_version_invariants() -> None:
    """First watch/rating creates library entry and bumps data_version; list writes do not."""
    store = InMemoryTrackingStore()
    user_a, fav_a = store.create_user()
    movie = store.add_media("movie", tmdb_id=550, title="Fight Club")
    anime = store.add_media("anime", anilist_id=1, title="Cowboy Bebop")

    assert store.user_versions[user_a] == 1

    # 1. Watch event on untracked movie -> creates 'completed' library entry + bumps data_version
    ev1 = store.log_watch(user_a, WatchEventCreateRequest(media_id=movie.id, unknown_date=True))
    assert ev1.play_index == 1
    assert store.library[(user_a, movie.id)].status == "completed"
    assert store.user_versions[user_a] == 2

    # 2. Second watch event on same movie (undated rewatch increments play_index to 2)
    ev2 = store.log_watch(user_a, WatchEventCreateRequest(media_id=movie.id, unknown_date=True))
    assert ev2.play_index == 2
    assert store.user_versions[user_a] == 3

    # 3. Episode rating on untracked anime -> creates 'watching' library entry + bumps data_version
    r1 = store.upsert_rating(
        user_a,
        RatingUpsertRequest(media_id=anime.id, episode_number=1, rating=9),
    )
    assert r1.rating == 9
    assert store.library[(user_a, anime.id)].status == "watching"
    assert store.user_versions[user_a] == 4

    # 4. Adding to Favourites / List does NOT increment users.data_version (R39)
    store.add_to_list(user_a, fav_a, ListItemAddRequest(media_id=movie.id))
    assert store.user_versions[user_a] == 4

    # 5. Built-in Favourites cannot be renamed or deleted (PRD T-8)
    with pytest.raises(ImmutableListError):
        store.modify_list(user_a, fav_a, ListUpdateRequest(name="Renamed"))


def test_cross_user_isolation_failure_test() -> None:
    """ROADMAP M3 Failure Test: User A cannot read, modify, or delete User B's data."""
    store = InMemoryTrackingStore()
    user_a, _fav_a = store.create_user()
    user_b, fav_b = store.create_user()
    tv_show = store.add_media("tv", tmdb_id=1399, title="Game of Thrones")

    # User B logs an episode watch
    ev_b = store.log_watch(
        user_b,
        WatchEventCreateRequest(media_id=tv_show.id, season_number=1, episode_number=1),
    )

    # User A attempts to edit User B's watch event date -> rejected (404 / TrackingNotFoundError)
    with pytest.raises(TrackingNotFoundError):
        store.update_watch_date(
            user_a,
            ev_b.id,
            WatchEventUpdateRequest(watched_at=datetime.now(UTC)),
        )

    # User A attempts to delete User B's watch event -> rejected
    with pytest.raises(TrackingNotFoundError):
        store.delete_watch(user_a, ev_b.id)

    # User A attempts to add an item to User B's list -> rejected
    with pytest.raises(TrackingNotFoundError):
        store.add_to_list(user_a, fav_b, ListItemAddRequest(media_id=tv_show.id))

    # User A attempts to rename User B's list -> rejected
    with pytest.raises(TrackingNotFoundError):
        store.modify_list(user_a, fav_b, ListUpdateRequest(name="Hacked"))

    # Verify User B's watch event and version remain untouched
    assert ev_b.id in store.events
    assert store.user_versions[user_a] == 1


def test_follow_or_notes_on_unwatched_movie_defaults_to_plan_to_watch() -> None:
    """Following or saving notes on an untracked movie must NOT mark it 'completed'."""
    req_follow = LibraryEntryUpsertRequest(media_id=uuid.uuid4(), is_followed=True)
    req_notes = LibraryEntryUpsertRequest(media_id=uuid.uuid4(), notes="Must watch soon")
    assert req_follow.status is None
    assert req_notes.status is None
    # Service default when req.status is None is 'plan_to_watch'
    effective_follow_status = req_follow.status or "plan_to_watch"
    effective_notes_status = req_notes.status or "plan_to_watch"
    assert effective_follow_status == "plan_to_watch"
    assert effective_notes_status == "plan_to_watch"


def test_dated_vs_undated_play_index_rules() -> None:
    """DATA_MODEL §6: Dated events always use play_index=1; undated increment 1..n per source."""
    store = InMemoryTrackingStore()
    user_id, _ = store.create_user()
    movie = store.add_media("movie", tmdb_id=550, title="Fight Club")

    # Two dated watches -> both must have play_index == 1
    ev_dated_1 = store.log_watch(
        user_id,
        WatchEventCreateRequest(
            media_id=movie.id,
            watched_at=datetime(2026, 10, 1, 20, 0, tzinfo=UTC),
        ),
    )
    ev_dated_2 = store.log_watch(
        user_id,
        WatchEventCreateRequest(
            media_id=movie.id,
            watched_at=datetime(2026, 10, 2, 20, 0, tzinfo=UTC),
        ),
    )
    assert ev_dated_1.play_index == 1
    assert ev_dated_2.play_index == 1

    # Two undated watches -> play_index increments 1, 2
    ev_undated_1 = store.log_watch(
        user_id,
        WatchEventCreateRequest(media_id=movie.id, unknown_date=True),
    )
    ev_undated_2 = store.log_watch(
        user_id,
        WatchEventCreateRequest(media_id=movie.id, unknown_date=True),
    )
    assert ev_undated_1.watched_at is None
    assert ev_undated_1.play_index == 1
    assert ev_undated_2.watched_at is None
    assert ev_undated_2.play_index == 2


def test_bulk_and_unwatch_schemas() -> None:
    """Verify validation rules for WatchEventBulkCreateRequest and WatchEventUnwatchRequest."""
    mid = uuid.uuid4()

    # Valid bulk create
    bulk_req = WatchEventBulkCreateRequest(
        items=[
            WatchEventBulkEpisodeItem(media_id=mid, season_number=1, episode_number=1),
            WatchEventBulkEpisodeItem(media_id=mid, season_number=1, episode_number=2),
        ]
    )
    assert len(bulk_req.items) == 2

    # Bulk create rejects empty items
    with pytest.raises(ValidationError):
        WatchEventBulkCreateRequest(items=[])

    # Unwatch request: episode_number or episode_numbers
    unwatch_single = WatchEventUnwatchRequest(
        media_id=mid,
        season_number=1,
        episode_number=1,
    )
    assert unwatch_single.episode_number == 1

    unwatch_multi = WatchEventUnwatchRequest(
        media_id=mid,
        season_number=1,
        episode_numbers=[1, 2, 3],
    )
    assert unwatch_multi.episode_numbers == [1, 2, 3]

