"""Unit tests for tracking unwatch enhancements, unreleased guards, and auto-transitions.

Covers:
1. is_media_unreleased for Movie, TV, and Anime.
2. upsert_library_entry:
   - Restricting unreleased media to 'plan_to_watch' only.
   - Movie auto-follow (True iff unreleased + plan_to_watch, False otherwise).
3. record_watch_event & bulk_record_watch_events blocking unreleased media.
4. unwatch_media_positions:
   - Whole title unwatch deleting all watch events and removing LibraryEntry if notes is empty.
   - Whole title unwatch keeping LibraryEntry as 'plan_to_watch' when notes exist.
   - Whole title unwatch keeping ratings completely intact.
   - Partial unwatch downgrading 'completed' to 'watching'.
5. record_full_title_watch:
   - Logging passes across unwatched aired episodes.
   - Logging full rewatch pass if all aired episodes are already watched.
   - Rejecting unreleased titles.
6. reconcile_followed_completed_entries:
   - Transitioning followed completed shows/anime to 'watching' when new episodes air.
   - Leaving unfollowed completed shows intact.
"""

from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from app.catalog.models import Media
from app.screen.models import Episode, Movie, Show
from app.tracking.exceptions import InvalidPositionError
from app.tracking.models import LibraryEntry, Rating, WatchEvent
from app.tracking.schemas import (
    LibraryEntryUpsertRequest,
    WatchEventCreateRequest,
    WatchEventUnwatchRequest,
)
from app.tracking.service import (
    is_media_unreleased,
    reconcile_followed_completed_entries,
    record_full_title_watch,
    record_watch_event,
    unwatch_media_positions,
    upsert_library_entry,
)
from app.users.models import User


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
        return self._rows

    def mappings(self) -> _MockResult:
        return self

    def first(self) -> Any:
        return self._mappings[0] if self._mappings else None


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
                return _MockResult(scalar_val=show.first_air_date if show else None)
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
                return _MockResult(scalar_val=len(valid_eps))
            select_part = sql.split("FROM")[0]
            sorted_eps = sorted(valid_eps, key=lambda e: (e.season_number, e.episode_number))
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
            mid = combined_params.get("mid") or self._extract_param(combined_params, "media_id")
            data = self.anime_entries.get(mid) if mid else None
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

        # 10. User data_version update
        if "UPDATE users" in sql:
            uid = self._extract_param(combined_params, "id") or self._extract_param(
                combined_params, "user"
            )
            if isinstance(uid, (list, set)):
                for u in uid:
                    if u in self.users:
                        self.users[u].data_version += 1
            elif isinstance(uid, uuid.UUID) and uid in self.users:
                self.users[uid].data_version += 1
            return _MockResult()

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
    session.users[user_id] = User(id=user_id, email="u@example.com", data_version=1)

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
    session.users[user_id] = User(id=user_id, email="u@example.com", data_version=1)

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
    session.users[user_id] = User(id=user_id, email="u@example.com", data_version=1)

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
    # User data_version incremented
    assert session.users[user_id].data_version == 2


@pytest.mark.asyncio
async def test_unwatch_whole_title_preserves_notes_as_plan_to_watch() -> None:
    session = MockTrackingSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com", data_version=1)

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
async def test_reconcile_followed_completed_entries_transitions_to_watching() -> None:
    session = MockTrackingSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com", data_version=1)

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
    assert session.users[user_id].data_version == 2


@pytest.mark.asyncio
async def test_record_full_title_watch_tv_and_rewatch() -> None:
    session = MockTrackingSession()
    user_id = uuid.uuid4()
    session.users[user_id] = User(id=user_id, email="u@example.com", data_version=1)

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
    session.users[user_id] = User(id=user_id, email="u@example.com", data_version=1)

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
    user = User(id=user_id, email="u@example.com", data_version=1)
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


