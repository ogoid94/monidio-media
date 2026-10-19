"""M6 Recommendations unit and failure tests (ROADMAP M6 & ARCHITECTURE §8)."""

from __future__ import annotations

import asyncio
import math
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.sql.dml import Delete, Update

from app.anime.models import (
    AnimeEntry,
    AnimeRecommendation,
    AnimeRelation,
    AnimeTag,
    MalStat,
)
from app.catalog.models import Media
from app.core.cache import clear_all_caches
from app.discovery.models import RecDismissal
from app.discovery.schemas import DismissalCreateRequest
from app.discovery.service import (
    _passes_screen_min_score,
    dismiss_media,
    get_for_you_recommendations,
    get_section_seeds,
    list_dismissals,
    resolve_earliest_unseen_prequel,
    undismiss_media,
)
from app.screen.models import ImdbRating, Movie, Show, TmdbExternal, TmdbOverride
from app.tracking.models import LibraryEntry, ListItem, Rating
from app.tracking.schemas import ListCreateRequest, ListItemAddRequest
from app.tracking.service import add_item_to_list, create_custom_list
from app.users.models import List, User, UserSettings
from app.users.schemas import AnimePreferences, UserPreferences, UserSettingsUpdate
from app.users.service import get_or_create_user, update_user_settings

# ===========================================================================
# In-Memory Test Double for M6
# ===========================================================================


class MockRow:
    """Mock row implementing sequence indexing and attribute access."""

    def __init__(self, values: tuple[Any, ...]) -> None:
        self._values = values

    def __iter__(self) -> Any:
        return iter(self._values)

    def __getitem__(self, item: int) -> Any:
        return self._values[item]


class InMemoryScalars:
    """Scalars iterable double."""

    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def all(self) -> list[Any]:
        return list(self._items)

    def first(self) -> Any:
        return self._items[0] if self._items else None


class InMemoryResult:
    """Mock result object for execute()."""

    def __init__(self, items: list[Any] | None = None, rowcount: int = 1) -> None:
        self._items = items or []
        self.rowcount = rowcount

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def scalar_one(self) -> Any:
        if not self._items:
            raise ValueError("No rows found")
        return self._items[0]

    def first(self) -> Any:
        return self._items[0] if self._items else None

    def scalars(self) -> InMemoryScalars:
        return InMemoryScalars(self._items)

    def all(self) -> list[Any]:
        return list(self._items)


class InMemoryM6Database:
    """Shared in-memory state for M6 tests."""

    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.users_by_email: dict[str, User] = {}
        self.user_settings: dict[uuid.UUID, UserSettings] = {}
        self.media: dict[uuid.UUID, Media] = {}
        self.anime_entries: dict[int, AnimeEntry] = {}
        self.mal_stats: dict[int, MalStat] = {}
        self.anime_recommendations: list[AnimeRecommendation] = []
        self.anime_relations: list[AnimeRelation] = []
        self.anime_tags: list[AnimeTag] = []
        self.movies: dict[int, Movie] = {}
        self.shows: dict[int, Show] = {}
        self.library_entries: dict[tuple[uuid.UUID, uuid.UUID], LibraryEntry] = {}
        self.ratings: list[Rating] = []
        self.rec_dismissals: dict[tuple[uuid.UUID, uuid.UUID], RecDismissal] = {}
        self.lists: dict[uuid.UUID, List] = {}
        self.list_items: list[ListItem] = []
        self.tmdb_external: dict[tuple[str, int], TmdbExternal] = {}
        self.tmdb_overrides: dict[tuple[str, int], TmdbOverride] = {}
        self.imdb_ratings: dict[str, ImdbRating] = {}


class InMemoryM6Session:
    """AsyncSession double providing isolated in-memory state for M6 test suite."""

    def __init__(self, db: InMemoryM6Database) -> None:
        self.db = db
        self._pending_add: list[Any] = []

    async def __aenter__(self) -> InMemoryM6Session:
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass

    def add(self, obj: Any) -> None:
        self._pending_add.append(obj)

    def add_all(self, objs: list[Any]) -> None:
        self._pending_add.extend(objs)

    async def flush(self) -> None:
        items = list(self._pending_add)
        self._pending_add.clear()
        for obj in items:
            if isinstance(obj, User):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                if getattr(obj, "data_version", None) is None:
                    obj.data_version = 1
                self.db.users[obj.id] = obj
                self.db.users_by_email[obj.email.lower()] = obj
            elif isinstance(obj, UserSettings):
                self.db.user_settings[obj.user_id] = obj
            elif isinstance(obj, Media):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.db.media[obj.id] = obj
            elif isinstance(obj, AnimeEntry):
                self.db.anime_entries[obj.anilist_id] = obj
            elif isinstance(obj, MalStat):
                self.db.mal_stats[obj.mal_id] = obj
            elif isinstance(obj, AnimeRecommendation):
                self.db.anime_recommendations.append(obj)
            elif isinstance(obj, AnimeRelation):
                self.db.anime_relations.append(obj)
            elif isinstance(obj, AnimeTag):
                self.db.anime_tags.append(obj)
            elif isinstance(obj, Movie):
                self.db.movies[obj.tmdb_id] = obj
            elif isinstance(obj, Show):
                self.db.shows[obj.tmdb_id] = obj
            elif isinstance(obj, LibraryEntry):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.db.library_entries[(obj.user_id, obj.media_id)] = obj
            elif isinstance(obj, Rating):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.db.ratings.append(obj)
            elif isinstance(obj, RecDismissal):
                self.db.rec_dismissals[(obj.user_id, obj.media_id)] = obj
            elif isinstance(obj, List):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.db.lists[obj.id] = obj
            elif isinstance(obj, ListItem):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.db.list_items.append(obj)
            elif isinstance(obj, TmdbExternal):
                self.db.tmdb_external[(obj.kind, obj.tmdb_id)] = obj
            elif isinstance(obj, TmdbOverride):
                self.db.tmdb_overrides[(obj.kind, obj.tmdb_id)] = obj
            elif isinstance(obj, ImdbRating):
                self.db.imdb_ratings[obj.tconst] = obj

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending_add.clear()

    async def refresh(self, obj: Any, attribute_names: list[str] | None = None) -> None:
        await self.flush()
        if isinstance(obj, User) and obj.id in self.db.user_settings:
            obj.settings = self.db.user_settings[obj.id]

    async def execute(self, stmt: Any, params: Any = None) -> InMemoryResult:
        await self.flush()

        sql_str = str(stmt)

        # 1. DELETE
        if isinstance(stmt, Delete) or "DELETE FROM rec_dismissals" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            mid = next((v for k, v in p.items() if "media_id" in k), None)
            if (uid, mid) in self.db.rec_dismissals:
                del self.db.rec_dismissals[(uid, mid)]
                return InMemoryResult(rowcount=1)
            return InMemoryResult(rowcount=0)

        # 2. UPDATE
        if isinstance(stmt, Update) or "UPDATE users" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "id" in k or "user_id" in k), None)
            if uid and uid in self.db.users:
                self.db.users[uid].data_version += 1
            return InMemoryResult()

        # 3. SELECT users / user_settings
        if "FROM users" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            email_val = next((v for k, v in p.items() if "email" in k), None)
            if email_val:
                u = self.db.users_by_email.get(str(email_val).lower())
                return InMemoryResult([u] if u else [])
            uid_val = next((v for k, v in p.items() if "id" in k), None)
            if uid_val and uid_val in self.db.users:
                return InMemoryResult([self.db.users[uid_val]])
            return InMemoryResult(list(self.db.users.values()))

        if "FROM user_settings" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid_val = next((v for k, v in p.items() if "user_id" in k), None)
            if uid_val and uid_val in self.db.user_settings:
                return InMemoryResult([self.db.user_settings[uid_val]])
            return InMemoryResult(list(self.db.user_settings.values()))

        # 4. Seeds queries
        if "FROM library_entries" in sql_str and "JOIN media" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            kind = next((v for k, v in p.items() if "kind" in k), None)
            rows = []
            for (entry_uid, mid), entry in self.db.library_entries.items():
                if entry_uid == uid:
                    m = self.db.media.get(mid)
                    if m and m.kind == kind:
                        rows.append(
                            MockRow(
                                (
                                    entry.media_id,
                                    entry.status,
                                    entry.status_updated_at,
                                    m.tmdb_id,
                                    m.anilist_id,
                                )
                            )
                        )
            return InMemoryResult(rows)

        if "FROM ratings" in sql_str and "JOIN media" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            kind = next((v for k, v in p.items() if "kind" in k), None)
            rows = []
            for r in self.db.ratings:
                if (
                    r.user_id == uid
                    and r.season_number is None
                    and r.episode_number is None
                ):
                    m = self.db.media.get(r.media_id)
                    if m and m.kind == kind:
                        rows.append(
                            MockRow(
                                (
                                    r.media_id,
                                    r.rating,
                                    r.rated_at,
                                    m.tmdb_id,
                                    m.anilist_id,
                                )
                            )
                        )
            return InMemoryResult(rows)

        # 5. Exclusions queries (Anime & Screen)
        if "FROM media" in sql_str and "JOIN library_entries" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            kind = next((v for k, v in p.items() if "kind" in k), None)
            rows = []
            for (entry_uid, mid), entry in self.db.library_entries.items():
                if entry_uid == uid:
                    m = self.db.media.get(mid)
                    if m and m.kind == kind:
                        if kind == "anime":
                            rows.append(MockRow((m.anilist_id, entry.status)))
                        else:
                            rows.append(MockRow((m.tmdb_id,)))
            return InMemoryResult(rows)

        if "FROM media" in sql_str and "JOIN rec_dismissals" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            kind = next((v for k, v in p.items() if "kind" in k), None)
            rows = []
            for (dis_uid, mid), _ in self.db.rec_dismissals.items():
                if dis_uid == uid:
                    m = self.db.media.get(mid)
                    if m and m.kind == kind:
                        if kind == "anime":
                            rows.append(MockRow((m.anilist_id,)))
                        else:
                            rows.append(MockRow((m.tmdb_id,)))
            return InMemoryResult(rows)

        # 6. Anime Recommendations, Relations & Tags
        if "FROM anime_recommendations" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            seed_ids = set()
            for k, v in p.items():
                if "anilist_id" in k:
                    if isinstance(v, (list, set, tuple)):
                        seed_ids.update(v)
                    else:
                        seed_ids.add(v)
            rows = [
                MockRow((rec.anilist_id, rec.rec_anilist_id, rec.rating))
                for rec in self.db.anime_recommendations
                if rec.anilist_id in seed_ids and (rec.rating or 0) > 0
            ]
            return InMemoryResult(rows)

        if "FROM anime_relations" in sql_str:
            rows = [
                MockRow((rel.anilist_id, rel.related_anilist_id))
                for rel in self.db.anime_relations
                if rel.relation_type == "PREQUEL"
            ]
            return InMemoryResult(rows)

        if "FROM anime_tags" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            target_ids = set()
            for k, v in p.items():
                if "anilist_id" in k:
                    if isinstance(v, (list, set, tuple)):
                        target_ids.update(v)
                    else:
                        target_ids.add(v)
            rows = [
                MockRow((tag.anilist_id, tag.tag))
                for tag in self.db.anime_tags
                if tag.anilist_id in target_ids
            ]
            return InMemoryResult(rows)

        # 7. Anime Entries & MalStats
        if "FROM anime_entries" in sql_str and "mal_stats" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            target_ids = set()
            for k, v in p.items():
                if "anilist_id" in k:
                    if isinstance(v, (list, set, tuple)):
                        target_ids.update(v)
                    else:
                        target_ids.add(v)
            rows = []
            for entry in self.db.anime_entries.values():
                if target_ids and entry.anilist_id not in target_ids:
                    continue
                mal = self.db.mal_stats.get(entry.mal_id or 0)
                mal_score = mal.score if mal else None
                mal_members = mal.members if mal else None
                rows.append(MockRow((entry, mal_score, mal_members)))
            return InMemoryResult(rows)

        if "FROM anime_entries" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            mids = set()
            for k, v in p.items():
                if "media_id" in k:
                    if isinstance(v, (list, set, tuple)):
                        mids.update(v)
                    else:
                        mids.add(v)
            rows = []
            for entry in self.db.anime_entries.values():
                if not mids or entry.media_id in mids:
                    rows.append(
                        MockRow(
                            (
                                entry.media_id,
                                entry.title_english,
                                entry.title_romaji,
                                entry.title_native,
                                entry.season_year,
                                entry.cover_image,
                            )
                        )
                    )
            return InMemoryResult(rows)

        # 8. Media table
        if "FROM media" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            tmdb_ids = set()
            for k, v in p.items():
                if "tmdb_id" in k:
                    if isinstance(v, (list, set, tuple)):
                        tmdb_ids.update(v)
                    elif v is not None:
                        tmdb_ids.add(v)
            if tmdb_ids:
                return InMemoryResult(
                    [
                        MockRow((m.tmdb_id, m.id))
                        for m in self.db.media.values()
                        if m.tmdb_id in tmdb_ids
                    ]
                )

            mids = set()
            for k, v in p.items():
                if "id" in k:
                    if isinstance(v, (list, set, tuple)):
                        mids.update(v)
                    elif v is not None:
                        mids.add(v)
            if mids:
                return InMemoryResult([m for m in self.db.media.values() if m.id in mids])
            return InMemoryResult(list(self.db.media.values()))

        # 9. Dismissals table
        if "FROM rec_dismissals" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            mid = next((v for k, v in p.items() if "media_id" in k), None)
            if uid and mid:
                d = self.db.rec_dismissals.get((uid, mid))
                return InMemoryResult([d] if d else [])
            items = [d for (d_uid, _), d in self.db.rec_dismissals.items() if d_uid == uid]
            items.sort(key=lambda x: x.dismissed_at, reverse=True)
            return InMemoryResult(items)

        # 10. Screen tables (movies, shows, tmdb_overrides, tmdb_external, imdb_ratings)
        if "FROM movies" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            mids = set()
            for k, v in p.items():
                if "media_id" in k and isinstance(v, (list, set, tuple)):
                    mids.update(v)
            rows = [
                MockRow((mv.media_id, mv.title, mv.release_date, mv.poster_path))
                for mv in self.db.movies.values()
                if not mids or mv.media_id in mids
            ]
            return InMemoryResult(rows)

        if "FROM shows" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            mids = set()
            for k, v in p.items():
                if "media_id" in k and isinstance(v, (list, set, tuple)):
                    mids.update(v)
            rows = [
                MockRow((sh.media_id, sh.name, sh.first_air_date, sh.poster_path))
                for sh in self.db.shows.values()
                if not mids or sh.media_id in mids
            ]
            return InMemoryResult(rows)

        if "FROM tmdb_overrides" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            kind = next((v for k, v in p.items() if "kind" in k), None)
            rows = [
                MockRow((ov.tmdb_id, ov.action))
                for ov in self.db.tmdb_overrides.values()
                if kind is None or ov.kind == kind
            ]
            return InMemoryResult(rows)

        if "FROM tmdb_external" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            kind = next((v for k, v in p.items() if "kind" in k), None)
            tmdb_id = next((v for k, v in p.items() if "tmdb_id" in k), None)
            if (kind, tmdb_id) in self.db.tmdb_external:
                return InMemoryResult([self.db.tmdb_external[(kind, tmdb_id)]])
            return InMemoryResult([])

        if "FROM imdb_ratings" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            tconsts = set()
            for k, v in p.items():
                if "tconst" in k and isinstance(v, (list, set, tuple)):
                    tconsts.update(v)
            rows = [
                MockRow((r.tconst, r.rating, r.votes))
                for r in self.db.imdb_ratings.values()
                if not tconsts or r.tconst in tconsts
            ]
            return InMemoryResult(rows)

        # 11. lists and list_items
        if "FROM lists" in sql_str:
            return InMemoryResult(list(self.db.lists.values()))

        if "list_items" in sql_str:
            if "max" in sql_str.lower() or "coalesce" in sql_str.lower():
                return InMemoryResult([0])
            return InMemoryResult(self.db.list_items)

        return InMemoryResult([])


@pytest.fixture
def db_session() -> AsyncGenerator[InMemoryM6Session, None]:
    """Provide an isolated in-memory AsyncSession double for M6 tests."""
    db = InMemoryM6Database()
    session = InMemoryM6Session(db)
    yield session


# ===========================================================================
# M6 Unit & Acceptance Tests
# ===========================================================================


def test_prequel_walk_earliest_unseen_and_cycle_safe() -> None:
    """D-4: Prequel rule walks back to earliest uncompleted entry and handles cycles safely."""
    # Chain: S1 (100) <- S2 (200) <- S3 (300)
    prequel_map = {
        300: [200],
        200: [100],
    }
    # Neither S1 nor S2 completed -> returns S1 (100)
    assert resolve_earliest_unseen_prequel(300, prequel_map, completed_ids=set()) == 100
    # S1 completed, S2 not completed -> returns S2 (200)
    assert resolve_earliest_unseen_prequel(300, prequel_map, completed_ids={100}) == 200
    # Both S1 and S2 completed -> keeps S3 (300)
    assert resolve_earliest_unseen_prequel(300, prequel_map, completed_ids={100, 200}) == 300

    # Cycle safety: 10 <-> 20
    cyclic_map = {10: [20], 20: [10]}
    resolved = resolve_earliest_unseen_prequel(10, cyclic_map, completed_ids=set())
    assert resolved in (10, 20)


def test_min_score_source_rule_r15() -> None:
    """R15: IMDb rating if available, else TMDB vote_average if >= 50 votes, else fails."""
    assert _passes_screen_min_score(
        7.5, imdb_rating=8.0, tmdb_vote_average=6.0, tmdb_vote_count=1000
    )
    assert not _passes_screen_min_score(
        7.5, imdb_rating=7.0, tmdb_vote_average=9.0, tmdb_vote_count=1000
    )
    # No IMDb -> fallback to TMDB only when vote_count >= 50
    assert _passes_screen_min_score(
        7.5, imdb_rating=None, tmdb_vote_average=7.8, tmdb_vote_count=50
    )
    assert not _passes_screen_min_score(
        7.5, imdb_rating=None, tmdb_vote_average=8.5, tmdb_vote_count=49
    )
    assert not _passes_screen_min_score(
        7.5, imdb_rating=None, tmdb_vote_average=None, tmdb_vote_count=None
    )


@pytest.mark.asyncio
async def test_seeds_rules_and_season_episode_exclusion(db_session: Any) -> None:
    """Seeds = title-level >= 7 + unrated Completed (=7); rated < 7 or ep ratings excluded."""
    user = await get_or_create_user(db_session, email="seeds-m6@example.com")
    now = datetime.now(UTC)

    # 1. Rated 8 (eligible)
    m1 = Media(id=uuid.uuid4(), kind="tv", tmdb_id=101, title="Show 1")
    # 2. Completed & unrated (eligible, counts as 7)
    m2 = Media(id=uuid.uuid4(), kind="tv", tmdb_id=102, title="Show 2")
    # 3. Completed but rated 6 (excluded!)
    m3 = Media(id=uuid.uuid4(), kind="tv", tmdb_id=103, title="Show 3")
    # 4. Watching with only season/episode rating = 10 (excluded!)
    m4 = Media(id=uuid.uuid4(), kind="tv", tmdb_id=104, title="Show 4")
    db_session.add_all([m1, m2, m3, m4])
    await db_session.flush()

    db_session.add_all(
        [
            LibraryEntry(
                user_id=user.id,
                media_id=m1.id,
                status="watching",
                status_updated_at=now - timedelta(days=5),
            ),
            LibraryEntry(
                user_id=user.id,
                media_id=m2.id,
                status="completed",
                status_updated_at=now - timedelta(days=1),
            ),
            LibraryEntry(
                user_id=user.id,
                media_id=m3.id,
                status="completed",
                status_updated_at=now,
            ),
            LibraryEntry(
                user_id=user.id,
                media_id=m4.id,
                status="watching",
                status_updated_at=now,
            ),
            Rating(
                user_id=user.id,
                media_id=m1.id,
                season_number=None,
                episode_number=None,
                rating=9,
                rated_at=now - timedelta(days=2),
            ),
            Rating(
                user_id=user.id,
                media_id=m3.id,
                season_number=None,
                episode_number=None,
                rating=6,
                rated_at=now,
            ),
            Rating(
                user_id=user.id,
                media_id=m4.id,
                season_number=1,
                episode_number=None,
                rating=10,
                rated_at=now,
            ),
            Rating(
                user_id=user.id,
                media_id=m4.id,
                season_number=1,
                episode_number=1,
                rating=10,
                rated_at=now,
            ),
        ]
    )
    await db_session.commit()

    seeds = await get_section_seeds(db_session, user.id, "tv")
    assert [s.tmdb_id for s in seeds] == [102, 101]
    assert seeds[0].rating == 7.0
    assert seeds[1].rating == 9.0


@pytest.mark.asyncio
async def test_anime_for_you_starter_and_personal_scoring_and_invalidation(
    db_session: Any,
) -> None:
    """Verify Starter picks (<3 seeds), personal scoring formula, prequel swap, and cache key."""
    clear_all_caches()
    user = await get_or_create_user(db_session, email="anime-m6@example.com")
    await update_user_settings(
        db_session,
        user=user,
        update_data=UserSettingsUpdate(
            preferences=UserPreferences(
                anime=AnimePreferences(liked_genres=["Sci-Fi"])
            )
        ),
    )

    # Create 3 seed anime + 2 candidate anime (where candidate 502 has uncompleted prequel 501)
    entries_data = [
        (401, "Seed A", ["Action"], 80),
        (402, "Seed B", ["Action"], 82),
        (403, "Seed C", ["Drama"], 85),
        (501, "Candidate S1", ["Sci-Fi", "Action"], 88),
        (502, "Candidate S2", ["Sci-Fi", "Action"], 91),
    ]
    media_by_aid: dict[int, Media] = {}
    for aid, title, genres, score in entries_data:
        m = Media(id=uuid.uuid4(), kind="anime", anilist_id=aid, mal_id=aid, title=title)
        db_session.add(m)
        await db_session.flush()
        media_by_aid[aid] = m
        db_session.add(
            AnimeEntry(
                media_id=m.id,
                anilist_id=aid,
                mal_id=aid,
                anilist_url=f"https://anilist.co/anime/{aid}",
                title_english=title,
                format="TV",
                status="FINISHED",
                season="FALL",
                season_year=2025,
                genres=genres,
                anilist_average_score=score,
                anilist_popularity=1000,
            )
        )
        db_session.add(
            MalStat(
                mal_id=aid,
                score=Decimal("8.50"),
                members=50000 + aid,
                mal_url=f"https://myanimelist.net/anime/{aid}",
            )
        )
    await db_session.commit()

    # 1. With 0 seeds -> mode == "starter"
    starter_resp = await get_for_you_recommendations(
        db_session, user=user, section="anime"
    )
    assert starter_resp.mode == "starter"
    assert starter_resp.seeds_used == 0
    assert len(starter_resp.items) > 0

    # 2. Add 3 seeds (ratings 8, 9, 7) recommending 502 (which has uncompleted PREQUEL 501)
    now = datetime.now(UTC)
    for aid, r_val in [(401, 8), (402, 9), (403, 7)]:
        db_session.add(
            Rating(
                user_id=user.id,
                media_id=media_by_aid[aid].id,
                rating=r_val,
                rated_at=now,
            )
        )
        db_session.add(
            AnimeRecommendation(anilist_id=aid, rec_anilist_id=502, rating=10)
        )
    db_session.add(
        AnimeRelation(anilist_id=502, related_anilist_id=501, relation_type="PREQUEL")
    )
    user.data_version += 1
    await db_session.commit()

    personal_resp = await get_for_you_recommendations(
        db_session, user=user, section="anime"
    )
    assert personal_resp.mode == "personal"
    assert personal_resp.seeds_used == 3
    assert len(personal_resp.items) == 1
    top = personal_resp.items[0]
    # 502 replaced by uncompleted prequel 501
    assert top.anilist_id == 501
    assert top.replaced_from_anilist_id == 502

    # Score check: (8-5)+(9-5)+(7-5) = 9, + 2*(1 liked Sci-Fi) = 2, + 3*ln(1+10)
    expected_score = 9.0 + 2.0 + 3.0 * math.log(11.0)
    assert math.isclose(top.score, round(expected_score, 4), rel_tol=1e-4)

    # 3. List write does NOT bump data_version or invalidate cache
    v_before = user.data_version
    lst = await create_custom_list(
        db_session, user.id, ListCreateRequest(name="Watch Later")
    )
    await add_item_to_list(
        db_session,
        user.id,
        lst.id,
        ListItemAddRequest(media_id=media_by_aid[401].id),
    )
    await db_session.commit()
    assert user.data_version == v_before

    # 4. Dismissing 501 bumps data_version, excludes 501, and undo restores it
    dismissed_item = await dismiss_media(
        db_session,
        user.id,
        DismissalCreateRequest(media_id=media_by_aid[501].id),
    )
    await db_session.commit()
    await db_session.refresh(user)
    assert user.data_version == v_before + 1
    assert dismissed_item.anilist_id == 501

    after_dismiss = await get_for_you_recommendations(
        db_session, user=user, section="anime"
    )
    assert after_dismiss.items == []

    dismissals_list = await list_dismissals(db_session, user.id)
    assert [d.media_id for d in dismissals_list] == [media_by_aid[501].id]

    await undismiss_media(db_session, user.id, media_by_aid[501].id)
    await db_session.commit()
    await db_session.refresh(user)

    after_undo = await get_for_you_recommendations(
        db_session, user=user, section="anime"
    )
    assert len(after_undo.items) == 1
    assert after_undo.items[0].anilist_id == 501


class _StubTmdbClient:
    """Stub TMDB client simulating slow/failing seeds and 30-seed cold cache."""

    def __init__(self, mode: str) -> None:
        self.mode = mode

    async def get_recommendations(
        self, kind: str, tmdb_id: int, *, page: int = 1
    ) -> dict[str, Any]:
        if self.mode == "all_fail":
            raise RuntimeError("TMDB 500 error")
        if self.mode == "one_timeout" and tmdb_id == 1:
            await asyncio.sleep(5.0)
        if self.mode == "thirty_seeds":
            await asyncio.sleep(0.05)
        return {
            "results": [
                {
                    "id": 9000 + tmdb_id,
                    "title": f"Rec Movie {9000 + tmdb_id}",
                    "release_date": "2024-05-01",
                    "genre_ids": [28],
                    "original_language": "en",
                    "vote_average": 7.8,
                    "vote_count": 200,
                    "poster_path": "/rec.jpg",
                    "adult": False,
                }
            ]
        }


@pytest.mark.asyncio
async def test_screen_seed_timeout_and_all_fail_degraded_modes(
    db_session: Any,
) -> None:
    """Failure tests: 30 seeds < 3s; 1 seed timing out -> degraded=True; all failing -> empty."""
    clear_all_caches()
    user = await get_or_create_user(db_session, email="degraded-m6@example.com")
    now = datetime.now(UTC)

    for tid in range(1, 31):
        m = Media(id=uuid.uuid4(), kind="movie", tmdb_id=tid, title=f"Seed {tid}")
        db_session.add(m)
        await db_session.flush()
        db_session.add(
            Movie(
                media_id=m.id,
                tmdb_id=tid,
                title=f"Seed {tid}",
                fetched_at=now,
            )
        )
        db_session.add(
            Rating(
                user_id=user.id,
                media_id=m.id,
                rating=8,
                rated_at=now - timedelta(minutes=tid),
            )
        )
        db_session.add(
            TmdbExternal(
                kind="movie",
                tmdb_id=9000 + tid,
                imdb_id=None,
                has_anime_keyword=False,
                checked_at=now,
            )
        )
    await db_session.commit()

    # 1. 30 seeds cold cache completes well under 3s
    clear_all_caches()
    t0 = asyncio.get_running_loop().time()
    resp_30 = await get_for_you_recommendations(
        db_session,
        user=user,
        section="movie",
        tmdb_client=_StubTmdbClient("thirty_seeds"),  # type: ignore[arg-type]
    )
    elapsed = asyncio.get_running_loop().time() - t0
    assert elapsed < 3.0
    assert resp_30.mode == "personal"
    assert not resp_30.degraded
    assert resp_30.seeds_used == 30
    assert len(resp_30.items) == 30

    # 2. One seed timing out -> returns from the other 29 with degraded=True
    clear_all_caches()
    resp_partial = await get_for_you_recommendations(
        db_session,
        user=user,
        section="movie",
        tmdb_client=_StubTmdbClient("one_timeout"),  # type: ignore[arg-type]
    )
    assert resp_partial.degraded is True
    assert resp_partial.seeds_used == 29
    assert len(resp_partial.items) == 29

    # 3. All seeds failing -> empty list with degraded=True, no exception
    clear_all_caches()
    resp_fail = await get_for_you_recommendations(
        db_session,
        user=user,
        section="movie",
        tmdb_client=_StubTmdbClient("all_fail"),  # type: ignore[arg-type]
    )
    assert resp_fail.degraded is True
    assert resp_fail.seeds_used == 0
    assert resp_fail.items == []
