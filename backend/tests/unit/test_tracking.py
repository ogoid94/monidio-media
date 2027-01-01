"""Consolidated domain and integration test suite for Tracking, Library, Ratings, and Watches."""

from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Media
from app.screen.models import Episode, Movie, Show
from app.tracking.exceptions import (
    InvalidPositionError,
)
from app.tracking.models import LibraryEntry, Rating, WatchEvent
from app.tracking.schemas import (
    LibraryEntryUpsertRequest,
    SortDir,
    WatchEventCreateRequest,
    WatchEventUnwatchRequest,
)
from app.tracking.service import (
    decode_tracking_cursor,
    encode_tracking_cursor,
    is_media_unreleased,
    list_library_entries,
    reconcile_followed_completed_entries,
    record_full_title_watch,
    record_watch_event,
    unwatch_media_positions,
    upsert_library_entry,
    validate_position,
)
from app.users.models import User

# ===========================================================================
# Section 1: Position Validation & Keyset Cursor Roundtrip
# ===========================================================================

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
    and (None, m>=1) for native AniList episodes. Season numbers are never accepted.
    """
    # Ratings: entry, native episode
    validate_position("anime", None, None, target_type="rating")
    validate_position("anime", None, 1, target_type="rating")

    # Watch events: standalone movie, native episode
    validate_position("anime", None, None, target_type="watch_event")
    validate_position("anime", None, 12, target_type="watch_event")

    # Invalid positions: anime positions do not accept season_number
    with pytest.raises(InvalidPositionError, match="must be None"):
        validate_position("anime", 1, None, target_type="rating")

    with pytest.raises(InvalidPositionError, match="must be None"):
        validate_position("anime", 0, None, target_type="rating")

    with pytest.raises(InvalidPositionError, match="must be None"):
        validate_position("anime", 1, 1, target_type="rating")

    with pytest.raises(InvalidPositionError, match="must be None"):
        validate_position("anime", 1, 1, target_type="watch_event")

    with pytest.raises(InvalidPositionError, match="must be None"):
        validate_position("anime", 0, 2, target_type="watch_event")

    with pytest.raises(InvalidPositionError, match="must be >= 1"):
        validate_position("anime", None, 0, target_type="rating")

    with pytest.raises(InvalidPositionError, match="must be >= 1"):
        validate_position("anime", None, 0, target_type="watch_event")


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



# ===========================================================================
# Section 2: Unwatch Enhancements & Auto-Transitions
# ===========================================================================

class _MockMappingRow(dict[str, Any]):
    """Dict-like row simulating SQLAlchemy RowMapping."""
    pass


class _MockResult:
    """Mock result returning scalars, scalar_one, mappings, or rows."""

    def __init__(
        self,
        *,
        rows: list[Any] | None = None,
        scalar_val: Any = None,
        mappings_data: list[dict[str, Any]] | None = None,
        rowcount: int = 0,
    ) -> None:
        self._rows = rows or []
        self._scalar = scalar_val
        self._mappings = [_MockMappingRow(d) for d in (mappings_data or [])]
        self.rowcount = rowcount

    def scalar_one_or_none(self) -> Any:
        return self._scalar

    def scalar_one(self) -> Any:
        return self._scalar

    def scalars(self) -> _MockResult:
        return self

    def all(self) -> list[Any]:
        return self._mappings or self._rows

    def mappings(self) -> _MockResult:
        return self

    def first(self) -> Any:
        return self._mappings[0] if self._mappings else (self._rows[0] if self._rows else None)


class MockTrackingSession:
    """In-memory session simulating database interactions for tracking operations."""

    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.media: dict[uuid.UUID, Media] = {}
        self.movies: dict[uuid.UUID, Movie] = {}
        self.shows: dict[uuid.UUID, Show] = {}
        self.episodes: list[Episode] = []
        self.anime_entries: dict[uuid.UUID, dict[str, Any]] = {}
        self.library_entries: dict[tuple[uuid.UUID, uuid.UUID], LibraryEntry] = {}
        self.watch_events: list[WatchEvent] = []
        self.ratings: list[Rating] = []

    def add(self, instance: Any) -> None:
        if isinstance(instance, LibraryEntry):
            if instance.id is None:
                instance.id = uuid.uuid4()
            self.library_entries[(instance.user_id, instance.media_id)] = instance
        elif isinstance(instance, WatchEvent):
            if instance.id is None:
                instance.id = uuid.uuid4()
            self.watch_events.append(instance)
        elif isinstance(instance, Rating):
            if instance.id is None:
                instance.id = uuid.uuid4()
            self.ratings.append(instance)

    async def get(self, model: Any, ident: Any) -> Any:
        if model is Media:
            return self.media.get(ident)
        if model is User:
            return self.users.get(ident)
        return None

    async def delete(self, instance: Any) -> None:
        if isinstance(instance, LibraryEntry):
            key = (instance.user_id, instance.media_id)
            self.library_entries.pop(key, None)
        elif isinstance(instance, WatchEvent):
            self.watch_events = [ev for ev in self.watch_events if ev.id != instance.id]

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def execute(self, stmt: Any, params: Any = None) -> _MockResult:
        sql = str(stmt)
        params = params or {}
        compiled_params: dict[str, Any] = {}
        if hasattr(stmt, "compile"):
            with contextlib.suppress(Exception):
                compiled_params = stmt.compile().params
        combined_params = {**compiled_params, **params}

        # 0. LibraryEntry reconcile update
        if "UPDATE library_entries" in sql:
            updated_users: list[uuid.UUID] = []
            for entry in self.library_entries.values():
                if entry.status == "completed" and entry.is_followed:
                    entry.status = "watching"
                    updated_users.append(entry.user_id)
            return _MockResult(rows=updated_users)

        # 1. Media query
        if "FROM media" in sql:
            mid = self._extract_param(combined_params, "id") or self._extract_param(
                combined_params, "media"
            )
            if isinstance(mid, list):
                matched = [self.media[i] for i in mid if i in self.media]
                return _MockResult(rows=matched)
            if isinstance(mid, uuid.UUID) and mid in self.media:
                return _MockResult(scalar_val=self.media[mid], rows=[self.media[mid]])
            return _MockResult(rows=list(self.media.values()))

        # 2. Movie query
        if "FROM movies" in sql:
            mid = self._extract_param(combined_params, "media_id") or self._extract_param(
                combined_params, "id"
            )
            if isinstance(mid, list):
                matched_movies = [self.movies[i] for i in mid if i in self.movies]
                return _MockResult(rows=matched_movies)
            movie = self.movies.get(mid) if isinstance(mid, uuid.UUID) else None
            if "movies.release_date" in sql:
                return _MockResult(scalar_val=movie.release_date if movie else None)
            if "movies.media_id" in sql:
                return _MockResult(scalar_val=movie.media_id if movie else None)
            return _MockResult(scalar_val=movie, rows=[movie] if movie else [])

        # 3. Show query
        if "FROM shows" in sql:
            mid = self._extract_param(combined_params, "media_id") or self._extract_param(
                combined_params, "id"
            )
            if isinstance(mid, list):
                matched_shows = [self.shows[i] for i in mid if i in self.shows]
                return _MockResult(rows=matched_shows)
            show = self.shows.get(mid) if isinstance(mid, uuid.UUID) else None
            if "shows.first_air_date" in sql:
                row = show and (show.first_air_date, show.status, show.next_episode_air_date)
                return _MockResult(rows=[row] if row else [])
            if "shows.media_id" in sql:
                return _MockResult(scalar_val=show.media_id if show else None)
            return _MockResult(scalar_val=show, rows=[show] if show else [])

        # 4. Episode count / query
        if "FROM episodes" in sql:
            mid = self._extract_param(
                combined_params, "show_media_id"
            ) or self._extract_param(combined_params, "media_id")
            today = datetime.now(UTC).date()
            valid_eps = [
                ep for ep in self.episodes
                if ep.show_media_id == mid
                and ep.season_number > 0
                and ep.air_date is not None
                and ep.air_date <= today
            ]
            if "count" in sql.lower():
                return _MockResult(scalar_val=len(valid_eps), rows=[(mid, len(valid_eps))])
            select_part = sql.split("FROM")[0]
            sorted_eps = sorted(valid_eps, key=lambda e: (e.season_number, e.episode_number))
            if "episodes.season_number" not in select_part:
                return _MockResult(rows=[e.air_date for e in sorted_eps])
            if "episodes.air_date" in select_part:
                return _MockResult(
                    rows=[
                        (e.season_number, e.episode_number, e.air_date)
                        for e in sorted_eps
                    ]
                )
            if "episodes.season_number" in select_part and "episodes.episode_number" in select_part:
                return _MockResult(rows=[(e.season_number, e.episode_number) for e in sorted_eps])

        # 5. Anime entry queries (text or select)
        if "FROM anime_entries" in sql:
            mids = combined_params.get("mids") or [combined_params.get("mid")]
            data = self.anime_entries.get(mids[0])
            if data:
                data = {
                    "media_id": mids[0],
                    "status": None,
                    "episodes": None,
                    "next_airing_episode": None,
                    "aired": data.get("episodes"),
                    **data,
                }
            return _MockResult(mappings_data=[data] if data else [])

        # 6. LibraryEntry select
        if "FROM library_entries" in sql:
            if (
                "library_entries.status = :status_1" in sql
                and "library_entries.is_followed IS true" in sql
            ):
                # Reconcile query: returns (id, user_id, media_id, notes, kind)
                res_rows = []
                for entry in self.library_entries.values():
                    m = self.media.get(entry.media_id)
                    if (
                        entry.status == "completed"
                        and entry.is_followed
                        and m
                        and m.kind in ("tv", "anime")
                    ):
                        res_rows.append(
                            (entry.id, entry.user_id, entry.media_id, entry.notes, m.kind)
                        )
                return _MockResult(rows=res_rows)

            uid = self._extract_param(combined_params, "user_id")
            mid = self._extract_param(combined_params, "media_id")
            if uid and mid:
                entry = self.library_entries.get((uid, mid))
                return _MockResult(scalar_val=entry, rows=[entry] if entry else [])

        # 7. Ratings query
        if "FROM ratings" in sql:
            uid = self._extract_param(combined_params, "user_id")
            mid = self._extract_param(combined_params, "media_id")
            mids = mid if isinstance(mid, (list, set)) else ([mid] if mid else [])
            matching_ratings = [
                r for r in self.ratings
                if (uid is None or r.user_id == uid)
                and (not mids or r.media_id in mids)
            ]
            return _MockResult(rows=matching_ratings)

        # 8. Delete WatchEvent
        if "DELETE FROM watch_events" in sql:
            uid = self._extract_param(combined_params, "user_id")
            mid = self._extract_param(combined_params, "media_id")
            s_num = self._extract_param(combined_params, "season_number")
            e_num = self._extract_param(combined_params, "episode_number")

            before = len(self.watch_events)
            kept: list[WatchEvent] = []
            for ev in self.watch_events:
                if ev.user_id == uid and ev.media_id == mid:
                    if s_num is not None and e_num is not None:
                        if ev.season_number == s_num and ev.episode_number == e_num:
                            continue
                    elif s_num is not None:
                        if ev.season_number == s_num:
                            continue
                    else:
                        continue  # delete all
                kept.append(ev)
            self.watch_events = kept
            removed = before - len(kept)
            return _MockResult(rowcount=removed)

        # 9. Count / Fetch WatchEvents
        if "FROM watch_events" in sql:
            uid = self._extract_param(combined_params, "user_id")
            mid = self._extract_param(combined_params, "media_id")
            mids = mid if isinstance(mid, (list, set)) else ([mid] if mid else [])
            matching = [
                ev for ev in self.watch_events
                if (uid is None or ev.user_id == uid)
                and (not mids or ev.media_id in mids)
            ]
            if "count" in sql.lower():
                if "distinct" in sql.lower():
                    distinct_positions = {(ev.season_number, ev.episode_number) for ev in matching}
                    return _MockResult(scalar_val=len(distinct_positions))
                return _MockResult(scalar_val=len(matching))
            select_part = sql.split("FROM")[0]
            if (
                "watch_events.media_id" in select_part
                and "watch_events.season_number" in select_part
            ):
                return _MockResult(
                    rows=[
                        (ev.media_id, ev.season_number, ev.episode_number)
                        for ev in matching
                    ]
                )
            if (
                "watch_events.season_number" in select_part
                and "watch_events.play_index" in select_part
            ):
                return _MockResult(
                    rows=[
                        (ev.season_number, ev.episode_number, ev.play_index)
                        for ev in matching
                    ]
                )
            if (
                "watch_events.season_number" in select_part
                and "watch_events.episode_number" in select_part
            ):
                return _MockResult(
                    rows=[(ev.season_number, ev.episode_number) for ev in matching]
                )
            if "watch_events.episode_number" in select_part:
                return _MockResult(
                    rows=[
                        (ev.episode_number,)
                        for ev in matching
                        if ev.episode_number is not None
                    ]
                )
            return _MockResult(rows=matching)

        # 10. LibraryEntry update (bulk reconcile)
        if "UPDATE library_entries" in sql:
            for entry in self.library_entries.values():
                if entry.status == "completed" and entry.is_followed:
                    entry.status = "watching"
            return _MockResult()

        return _MockResult()

    def _extract_param(self, params: dict[str, Any], prefix: str) -> Any:
        for k, v in params.items():
            if prefix in k:
                return v
        return None


# ---------------------------------------------------------------------------
# Test Suite
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_is_media_unreleased_movie() -> None:
    session = MockTrackingSession()
    today = datetime.now(UTC).date()

    # Unreleased movie (future release)
    future_mid = uuid.uuid4()
    future_media = Media(id=future_mid, kind="movie", title="Future Movie")
    session.media[future_mid] = future_media
    session.movies[future_mid] = Movie(media_id=future_mid, release_date=today + timedelta(days=30))

    # Released movie (past release)
    past_mid = uuid.uuid4()
    past_media = Media(id=past_mid, kind="movie", title="Past Movie")
    session.media[past_mid] = past_media
    session.movies[past_mid] = Movie(media_id=past_mid, release_date=today - timedelta(days=10))

    # Undated movie
    none_mid = uuid.uuid4()
    none_media = Media(id=none_mid, kind="movie", title="Undated Movie")
    session.media[none_mid] = none_media
    session.movies[none_mid] = Movie(media_id=none_mid, release_date=None)

    assert await is_media_unreleased(session, future_media) is True  # type: ignore[arg-type]
    assert await is_media_unreleased(session, past_media) is False  # type: ignore[arg-type]
    assert await is_media_unreleased(session, none_media) is True  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_is_media_unreleased_tv() -> None:
    session = MockTrackingSession()
    today = datetime.now(UTC).date()

    # TV with future first air date and no aired episodes
    future_mid = uuid.uuid4()
    future_media = Media(id=future_mid, kind="tv", title="Future Show")
    session.media[future_mid] = future_media
    session.shows[future_mid] = Show(media_id=future_mid, first_air_date=today + timedelta(days=10))

    # TV with past first air date
    past_mid = uuid.uuid4()
    past_media = Media(id=past_mid, kind="tv", title="Past Show")
    session.media[past_mid] = past_media
    session.shows[past_mid] = Show(media_id=past_mid, first_air_date=today - timedelta(days=10))

    assert await is_media_unreleased(session, future_media) is True  # type: ignore[arg-type]
    assert await is_media_unreleased(session, past_media) is False  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_is_media_unreleased_anime() -> None:
    session = MockTrackingSession()

    # NOT_YET_RELEASED status
    mid1 = uuid.uuid4()
    m1 = Media(id=mid1, kind="anime", title="Anime 1")
    session.media[mid1] = m1
    session.anime_entries[mid1] = {"status": "NOT_YET_RELEASED", "start_date": "2027-01-01"}

    # Future start date with RELEASING
    mid2 = uuid.uuid4()
    m2 = Media(id=mid2, kind="anime", title="Anime 2")
    session.media[mid2] = m2
    session.anime_entries[mid2] = {"status": "RELEASING", "start_date": "2099-01-01"}

    # Aired anime
    mid3 = uuid.uuid4()
    m3 = Media(id=mid3, kind="anime", title="Anime 3")
    session.media[mid3] = m3
    session.anime_entries[mid3] = {"status": "FINISHED", "start_date": "2020-01-01"}

    assert await is_media_unreleased(session, m1) is True  # type: ignore[arg-type]
    assert await is_media_unreleased(session, m2) is True  # type: ignore[arg-type]
    assert await is_media_unreleased(session, m3) is False  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_upsert_library_entry_unreleased_and_movie_autofollow() -> None:
    session = MockTrackingSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com")

    today = datetime.now(UTC).date()
    mid = uuid.uuid4()
    media = Media(id=mid, kind="movie", tmdb_id=12345, title="Upcoming Movie")
    session.media[mid] = media
    session.movies[mid] = Movie(media_id=mid, release_date=today + timedelta(days=20))

    # Reject 'watching' or 'completed' for unreleased
    with pytest.raises(InvalidPositionError, match="plan_to_watch"):
        await upsert_library_entry(
            session,  # type: ignore[arg-type]
            user_id,
            LibraryEntryUpsertRequest(media_id=mid, status="watching"),
        )

    with pytest.raises(InvalidPositionError, match="plan_to_watch"):
        await upsert_library_entry(
            session,  # type: ignore[arg-type]
            user_id,
            LibraryEntryUpsertRequest(media_id=mid, status="completed"),
        )

    # Allow 'plan_to_watch'; movie auto-follow should trigger (is_followed = True)
    entry = await upsert_library_entry(
        session,  # type: ignore[arg-type]
        user_id,
        LibraryEntryUpsertRequest(media_id=mid, status="plan_to_watch"),
    )
    assert entry.status == "plan_to_watch"
    assert entry.is_followed is True


@pytest.mark.asyncio
async def test_watch_event_blocks_unreleased() -> None:
    session = MockTrackingSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com")

    today = datetime.now(UTC).date()
    mid = uuid.uuid4()
    media = Media(id=mid, kind="movie", tmdb_id=12345, title="Future Movie")
    session.media[mid] = media
    session.movies[mid] = Movie(media_id=mid, release_date=today + timedelta(days=20))

    with pytest.raises(InvalidPositionError, match="unreleased"):
        await record_watch_event(
            session,  # type: ignore[arg-type]
            user_id,
            WatchEventCreateRequest(media_id=mid),
        )


@pytest.mark.asyncio
async def test_unwatch_whole_title_deletes_entry_without_notes_preserves_ratings() -> None:
    session = MockTrackingSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com")

    mid = uuid.uuid4()
    media = Media(id=mid, kind="movie", tmdb_id=12345, title="Watched Movie")
    session.media[mid] = media
    session.movies[mid] = Movie(media_id=mid, release_date=date(2023, 1, 1))

    # Add watch event, library entry without notes, and a rating
    now = datetime.now(UTC)
    session.library_entries[(user_id, mid)] = LibraryEntry(
        id=uuid.uuid4(),
        user_id=user_id,
        media_id=mid,
        status="completed",
        notes=None,
        status_updated_at=now,
        created_at=now,
        updated_at=now,
    )
    ev = WatchEvent(
        id=uuid.uuid4(),
        user_id=user_id,
        media_id=mid,
        season_number=None,
        episode_number=None,
        watched_at=now,
        play_index=1,
        source="app",
        created_at=now,
    )
    session.watch_events.append(ev)
    rating = Rating(
        id=uuid.uuid4(),
        user_id=user_id,
        media_id=mid,
        season_number=None,
        episode_number=None,
        rating=9,
        created_at=now,
        updated_at=now,
    )
    session.ratings.append(rating)

    # Unwatch entire title
    removed = await unwatch_media_positions(
        session,  # type: ignore[arg-type]
        user_id,
        WatchEventUnwatchRequest(media_id=mid),
    )
    assert removed == 1
    assert len(session.watch_events) == 0
    # LibraryEntry deleted (resets to no status)
    assert (user_id, mid) not in session.library_entries
    # Ratings must remain strictly intact
    assert len(session.ratings) == 1
    assert session.ratings[0].rating == 9


@pytest.mark.asyncio
async def test_unwatch_whole_title_preserves_notes_as_plan_to_watch() -> None:
    session = MockTrackingSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com")

    mid = uuid.uuid4()
    media = Media(id=mid, kind="movie", tmdb_id=12345, title="Watched Movie with Notes")
    session.media[mid] = media
    session.movies[mid] = Movie(media_id=mid, release_date=date(2023, 1, 1))

    now = datetime.now(UTC)
    entry = LibraryEntry(
        id=uuid.uuid4(),
        user_id=user_id,
        media_id=mid,
        status="completed",
        notes="Great cinematography!",
        status_updated_at=now,
        created_at=now,
        updated_at=now,
    )
    session.library_entries[(user_id, mid)] = entry
    session.watch_events.append(
        WatchEvent(
            id=uuid.uuid4(),
            user_id=user_id,
            media_id=mid,
            season_number=None,
            episode_number=None,
            watched_at=now,
            play_index=1,
            source="app",
            created_at=now,
        )
    )

    removed = await unwatch_media_positions(
        session,  # type: ignore[arg-type]
        user_id,
        WatchEventUnwatchRequest(media_id=mid),
    )
    assert removed == 1
    assert len(session.watch_events) == 0
    # LibraryEntry preserved with notes and status set to 'plan_to_watch'
    assert (user_id, mid) in session.library_entries
    assert session.library_entries[(user_id, mid)].status == "plan_to_watch"
    assert session.library_entries[(user_id, mid)].notes == "Great cinematography!"


@pytest.mark.asyncio
async def test_delete_single_watch_event_resyncs_library_status() -> None:
    from app.tracking.watches import delete_watch_event

    class _EventLookupSession(MockTrackingSession):
        async def execute(self, stmt: Any, params: Any = None) -> _MockResult:
            sql = str(stmt)
            if "FROM watch_events" in sql and "watch_events.id = " in sql:
                ev_id = self._extract_param(stmt.compile().params, "id")
                match = next((ev for ev in self.watch_events if ev.id == ev_id), None)
                return _MockResult(scalar_val=match, rows=[match] if match else [])
            return await super().execute(stmt, params)

    session = _EventLookupSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com")

    mid = uuid.uuid4()
    session.media[mid] = Media(id=mid, kind="movie", tmdb_id=555, title="Twice Watched")
    session.movies[mid] = Movie(media_id=mid, release_date=date(2023, 1, 1))

    now = datetime.now(UTC)
    session.library_entries[(user_id, mid)] = LibraryEntry(
        id=uuid.uuid4(),
        user_id=user_id,
        media_id=mid,
        status="completed",
        notes=None,
        status_updated_at=now,
        created_at=now,
        updated_at=now,
    )
    events = [
        WatchEvent(
            id=uuid.uuid4(),
            user_id=user_id,
            media_id=mid,
            season_number=None,
            episode_number=None,
            watched_at=now,
            play_index=1,
            source="app",
            created_at=now,
        )
        for _ in range(2)
    ]
    session.watch_events.extend(events)

    # Removing one of two plays keeps the movie completed.
    await delete_watch_event(session, user_id, events[0].id)  # type: ignore[arg-type]
    assert len(session.watch_events) == 1
    assert session.library_entries[(user_id, mid)].status == "completed"

    # Removing the last play behaves like unwatch: entry without notes is removed.
    await delete_watch_event(session, user_id, events[1].id)  # type: ignore[arg-type]
    assert len(session.watch_events) == 0
    assert (user_id, mid) not in session.library_entries


@pytest.mark.asyncio
async def test_reconcile_followed_completed_entries_transitions_to_watching() -> None:
    session = MockTrackingSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com")

    mid = uuid.uuid4()
    media = Media(id=mid, kind="tv", tmdb_id=9876, title="Ongoing TV Show")
    session.media[mid] = media
    session.shows[mid] = Show(media_id=mid, first_air_date=date(2023, 1, 1))

    # Show had 2 episodes, both watched, status='completed', is_followed=True
    now = datetime.now(UTC)
    session.library_entries[(user_id, mid)] = LibraryEntry(
        id=uuid.uuid4(),
        user_id=user_id,
        media_id=mid,
        status="completed",
        is_followed=True,
        status_updated_at=now,
        created_at=now,
        updated_at=now,
    )
    for ep in [1, 2]:
        session.episodes.append(
            Episode(
                show_media_id=mid,
                season_number=1,
                episode_number=ep,
                air_date=date(2023, 1, ep),
            )
        )
        session.watch_events.append(
            WatchEvent(
                id=uuid.uuid4(),
                user_id=user_id,
                media_id=mid,
                season_number=1,
                episode_number=ep,
                watched_at=now,
                play_index=1,
                source="app",
                created_at=now,
            )
        )

    # Now episode 3 airs
    session.episodes.append(
        Episode(
            show_media_id=mid,
            season_number=1,
            episode_number=3,
            air_date=date(2023, 1, 3),
        )
    )

    reconciled_count = await reconcile_followed_completed_entries(session)  # type: ignore[arg-type]
    assert reconciled_count == 1
    assert session.library_entries[(user_id, mid)].status == "watching"


@pytest.mark.asyncio
async def test_record_full_title_watch_tv_and_rewatch() -> None:
    session = MockTrackingSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com")

    mid = uuid.uuid4()
    media = Media(id=mid, kind="tv", tmdb_id=1122, title="Multi-Ep TV")
    session.media[mid] = media
    session.shows[mid] = Show(media_id=mid, first_air_date=date(2023, 1, 1))

    # 3 aired episodes
    for ep in [1, 2, 3]:
        session.episodes.append(
            Episode(
                show_media_id=mid,
                season_number=1,
                episode_number=ep,
                air_date=date(2023, 1, ep),
            )
        )

    # User already watched episode 1
    session.watch_events.append(
        WatchEvent(
            id=uuid.uuid4(),
            user_id=user_id,
            media_id=mid,
            season_number=1,
            episode_number=1,
            watched_at=datetime.now(UTC),
            play_index=1,
            source="app",
            created_at=datetime.now(UTC),
        )
    )

    # First pass: should log episodes 2 and 3 (count = 2)
    created = await record_full_title_watch(session, user_id, mid)  # type: ignore[arg-type]
    assert created == 2

    # Second pass: all 3 episodes are now watched, so full rewatch pass is logged (count = 3)
    rewatch_created = await record_full_title_watch(session, user_id, mid)  # type: ignore[arg-type]
    assert rewatch_created == 3


@pytest.mark.asyncio
async def test_record_full_title_watch_unreleased_blocks() -> None:
    session = MockTrackingSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com")

    today = datetime.now(UTC).date()
    mid = uuid.uuid4()
    media = Media(id=mid, kind="tv", tmdb_id=3344, title="Future TV")
    session.media[mid] = media
    session.shows[mid] = Show(media_id=mid, first_air_date=today + timedelta(days=10))

    with pytest.raises(InvalidPositionError, match="unreleased"):
        await record_full_title_watch(session, user_id, mid)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_put_library_entry_router_raises_422_on_unreleased_invalid_status() -> None:
    from fastapi import HTTPException

    from app.tracking.router import put_library_entry

    session = MockTrackingSession()
    user_id = uuid.uuid4()
    user = User(id=user_id, email="u@example.com")
    session.users[user_id] = user

    today = datetime.now(UTC).date()
    mid = uuid.uuid4()
    media = Media(id=mid, kind="movie", tmdb_id=12345, title="Upcoming Movie")
    session.media[mid] = media
    session.movies[mid] = Movie(media_id=mid, release_date=today + timedelta(days=20))

    with pytest.raises(HTTPException) as exc_info:
        await put_library_entry(
            LibraryEntryUpsertRequest(media_id=mid, status="watching"),
            current_user=user,
            session=session,  # type: ignore[arg-type]
        )
    assert exc_info.value.status_code == 422




# ===========================================================================
# Section: Real Database Multi-User Isolation & Invariants (T-1..T-14)
# ===========================================================================

@pytest.mark.asyncio
async def test_db_watch_and_rating_auto_create_library_entry(
    db_session: AsyncSession,
    sample_user: User,
    sample_catalog_media: dict[str, Media],
) -> None:
    """Watch event on Movie auto-creates LibraryEntry with 'completed', TV with 'watching'."""
    movie = sample_catalog_media["movie"]
    tv = sample_catalog_media["tv"]

    # 1. Movie watch -> auto library entry with 'completed'
    ev_movie = await record_watch_event(
        db_session,
        user_id=sample_user.id,
        req=WatchEventCreateRequest(
            media_id=movie.id,
            season_number=None,
            episode_number=None,
        ),
    )
    assert ev_movie.id is not None

    entry_movie = (
        await db_session.execute(
            select(LibraryEntry).where(
                LibraryEntry.user_id == sample_user.id,
                LibraryEntry.media_id == movie.id,
            )
        )
    ).scalar_one()
    assert entry_movie.status == "completed"

    # 2. TV episode watch -> auto library entry with 'watching'
    ev_tv = await record_watch_event(
        db_session,
        user_id=sample_user.id,
        req=WatchEventCreateRequest(
            media_id=tv.id,
            season_number=1,
            episode_number=1,
        ),
    )
    assert ev_tv.id is not None

    entry_tv = (
        await db_session.execute(
            select(LibraryEntry).where(
                LibraryEntry.user_id == sample_user.id,
                LibraryEntry.media_id == tv.id,
            )
        )
    ).scalar_one()
    assert entry_tv.status == "watching"


@pytest.mark.asyncio
async def test_db_cross_user_isolation(
    db_session: AsyncSession,
    sample_user: User,
    second_user: User,
    sample_catalog_media: dict[str, Media],
) -> None:
    """User B cannot see or alter User A's library data."""
    movie = sample_catalog_media["movie"]

    # User A creates library entry
    await upsert_library_entry(
        db_session,
        user_id=sample_user.id,
        req=LibraryEntryUpsertRequest(media_id=movie.id, status="completed"),
    )

    # User B queries library -> empty
    user_b_library = await list_library_entries(db_session, user_id=second_user.id)
    assert len(user_b_library.items) == 0

    # User A queries library -> 1 item
    user_a_library = await list_library_entries(db_session, user_id=sample_user.id)
    assert len(user_a_library.items) == 1
    assert user_a_library.items[0].media_id == movie.id


@pytest.mark.asyncio
async def test_regression_4_library_list_executes_zero_updates() -> None:
    """4. list_library_entries issues read-only queries with zero UPDATEs."""
    mock_session = AsyncMock(spec=AsyncSession)
    executed_statements: list[str] = []

    async def fake_execute(stmt: Any, *args: Any, **kwargs: Any) -> Any:
        sql = str(stmt).strip().upper()
        executed_statements.append(sql)
        mock_res = MagicMock()
        mock_res.scalars.return_value.all.return_value = []
        return mock_res

    mock_session.execute = fake_execute
    user_id = uuid.uuid4()
    await list_library_entries(mock_session, user_id=user_id)

    for stmt in executed_statements:
        assert not stmt.startswith("UPDATE"), f"Found forbidden UPDATE statement: {stmt}"


def test_regression_6_anime_position_validation() -> None:
    """6. validate_position rejects season_number on anime items."""
    with pytest.raises(InvalidPositionError):
        validate_position("anime", 1, 5, target_type="watch_event")

    validate_position("anime", None, 5, target_type="watch_event")
    validate_position("tv", 1, 5, target_type="watch_event")


@pytest.mark.asyncio
async def test_list_library_entries_sort_last_watched_and_created_at(
    db_session: AsyncSession,
    sample_user: User,
    sample_catalog_media: dict[str, Media],
) -> None:
    """list_library_entries supports sort_by='last_watched' and 'created_at'."""
    tv = sample_catalog_media["tv"]
    anime = sample_catalog_media["anime"]

    # Add TV first, Anime second (so Anime has newer created_at)
    e_tv = await upsert_library_entry(
        db_session,
        user_id=sample_user.id,
        req=LibraryEntryUpsertRequest(media_id=tv.id, status="watching"),
    )
    e_anime = await upsert_library_entry(
        db_session,
        user_id=sample_user.id,
        req=LibraryEntryUpsertRequest(media_id=anime.id, status="watching"),
    )
    t_old = datetime(2026, 1, 1, tzinfo=UTC)
    t_new = datetime(2026, 6, 1, tzinfo=UTC)
    e_tv.created_at = t_old
    e_anime.created_at = t_new

    # Watch Anime earlier, TV later -> TV should come first for last_watched desc
    db_session.add_all(
        [
            WatchEvent(
                user_id=sample_user.id,
                media_id=anime.id,
                episode_number=1,
                watched_at=datetime(2026, 5, 1, tzinfo=UTC),
                play_index=1,
                source="app",
            ),
            WatchEvent(
                user_id=sample_user.id,
                media_id=tv.id,
                season_number=1,
                episode_number=1,
                watched_at=datetime(2026, 7, 1, tzinfo=UTC),
                play_index=1,
                source="app",
            ),
        ]
    )
    await db_session.flush()

    by_last_watched = await list_library_entries(
        db_session,
        user_id=sample_user.id,
        status="watching",
        sort_by="last_watched",
        sort_dir="desc",
    )
    assert [it.media_id for it in by_last_watched.items] == [tv.id, anime.id]

    by_created = await list_library_entries(
        db_session,
        user_id=sample_user.id,
        status="watching",
        sort_by="created_at",
        sort_dir="desc",
    )
    assert [it.media_id for it in by_created.items] == [anime.id, tv.id]


@pytest.mark.asyncio
async def test_last_watched_ignores_the_import_day_of_undated_plays(
    db_session: AsyncSession,
    sample_user: User,
    sample_catalog_media: dict[str, Media],
) -> None:
    """Undated plays go last; a title just set to Watching counts from that moment (R135)."""
    tv = sample_catalog_media["tv"]
    anime = sample_catalog_media["anime"]
    for media in (tv, anime):
        await upsert_library_entry(
            db_session,
            user_id=sample_user.id,
            req=LibraryEntryUpsertRequest(media_id=media.id, status="watching"),
        )
    db_session.add(
        WatchEvent(
            user_id=sample_user.id,
            media_id=tv.id,
            season_number=1,
            episode_number=1,
            watched_at=datetime(2026, 5, 1, tzinfo=UTC),
            play_index=1,
            source="app",
        )
    )
    await db_session.flush()

    async def order(sort_dir: SortDir) -> list[uuid.UUID]:
        page = await list_library_entries(
            db_session,
            user_id=sample_user.id,
            status="watching",
            sort_by="last_watched",
            sort_dir=sort_dir,
        )
        return [item.media_id for item in page.items]

    # Not played yet, but set to Watching after the other title was watched
    assert await order("desc") == [anime.id, tv.id]
    assert await order("asc") == [tv.id, anime.id]

    # Imported today without a date
    db_session.add(
        WatchEvent(
            user_id=sample_user.id,
            media_id=anime.id,
            episode_number=1,
            watched_at=None,
            play_index=1,
            source="mal",
        )
    )
    await db_session.flush()
    assert await order("desc") == [tv.id, anime.id]
    assert await order("asc") == [tv.id, anime.id]


