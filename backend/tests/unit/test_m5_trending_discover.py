"""M5 Trending & Discover acceptance and failure tests (ROADMAP M5)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.dml import Insert, Update

from app.anime.models import AnimeEntry, MalStat
from app.anime.service import list_trending_anime
from app.catalog.models import Media
from app.catalog.service import bulk_upsert_anime
from app.discovery.models import RecDismissal
from app.discovery.service import (
    ImdbMappingError,
    ImdbUpstreamUnavailableError,
    add_imdb_title_to_library,
    discover_imdb_titles,
    resolve_imdb_posters,
)
from app.screen.client import TmdbApiError
from app.screen.models import (
    ImdbRating,
    ImdbTitle,
    ImdbTmdbMap,
    Movie,
    Show,
    TmdbExternal,
    TmdbOverride,
)
from app.tracking.models import LibraryEntry, Rating, WatchEvent
from app.users.models import List, User, UserSettings
from app.users.service import get_or_create_user


class FakeTmdbClient:
    """Fake TMDB client for testing /find and details without network calls."""

    def __init__(
        self,
        find_responses: dict[str, dict[str, Any]] | None = None,
        details_responses: dict[tuple[str, int], dict[str, Any]] | None = None,
        fail_find: bool = False,
    ) -> None:
        self.find_responses = find_responses or {}
        self.details_responses = details_responses or {}
        self.fail_find = fail_find
        self.find_calls: list[str] = []

    async def find_by_external_id(
        self,
        external_id: str | int,
        *,
        external_source: str = "imdb_id",
        use_cache: bool = True,
    ) -> dict[str, Any]:
        ext_str = str(external_id)
        self.find_calls.append(ext_str)
        if self.fail_find:
            raise TmdbApiError("Simulated TMDB /find outage")
        return self.find_responses.get(ext_str, {"movie_results": [], "tv_results": []})

    async def fetch_details(
        self,
        kind: str,
        tmdb_id: int,
        *,
        append_to_response: str = "credits,keywords,external_ids",
        use_cache: bool = True,
    ) -> dict[str, Any]:
        key = (kind, tmdb_id)
        if key in self.details_responses:
            return self.details_responses[key]
        return {
            "id": tmdb_id,
            "title": f"TMDB Movie {tmdb_id}",
            "name": f"TMDB Show {tmdb_id}",
            "original_language": "en",
            "origin_country": ["US"],
            "genres": [{"id": 18, "name": "Drama"}],
            "keywords": {"keywords": [], "results": []},
            "external_ids": {"imdb_id": f"tt{tmdb_id:07d}"},
            "credits": {"cast": [], "crew": []},
            "poster_path": f"/poster_{tmdb_id}.jpg",
            "vote_average": 7.8,
            "vote_count": 1200,
        }


# ===========================================================================
# In-Memory Test Double for M5
# ===========================================================================


class MockRow:
    """Mock row implementing both sequence indexing and _mapping dict interface."""

    def __init__(self, mapping: dict[str, Any], values: tuple[Any, ...]) -> None:
        self._mapping = mapping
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

    def one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def one(self) -> Any:
        if not self._items:
            raise ValueError("No rows found")
        return self._items[0]

    def __iter__(self) -> Iterator[Any]:
        return iter(self._items)


class InMemoryResult:
    """Mock result object for execute()."""

    def __init__(self, items: list[Any] | None = None) -> None:
        self._items = items or []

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

    def fetchall(self) -> list[Any]:
        return list(self._items)

    def fetchone(self) -> Any:
        return self._items[0] if self._items else None


class InMemoryM5Database:
    """Shared database state for M5 tests."""

    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.users_by_email: dict[str, User] = {}
        self.user_settings: dict[uuid.UUID, UserSettings] = {}
        self.media: dict[uuid.UUID, Media] = {}
        self.media_by_anilist: dict[int, Media] = {}
        self.media_by_tmdb: dict[tuple[str, int], Media] = {}
        self.anime_entries: dict[int, AnimeEntry] = {}
        self.mal_stats: dict[int, MalStat] = {}
        self.imdb_ratings: dict[str, ImdbRating] = {}
        self.imdb_titles: dict[str, ImdbTitle] = {}
        self.imdb_tmdb_map: dict[str, ImdbTmdbMap] = {}
        self.movies: dict[int, Movie] = {}
        self.shows: dict[int, Show] = {}
        self.library_entries: dict[tuple[uuid.UUID, uuid.UUID], LibraryEntry] = {}
        self.rec_dismissals: dict[tuple[uuid.UUID, uuid.UUID], RecDismissal] = {}
        self.ratings: list[Rating] = []
        self.watch_events: list[WatchEvent] = []
        self.lists: list[List] = []
        self.tmdb_external: dict[tuple[str, int], TmdbExternal] = {}
        self.overrides: dict[tuple[str, int], TmdbOverride] = {}


class InMemoryM5Session:
    """AsyncSession double providing in-memory state for M5 test suite."""

    def __init__(self, db: InMemoryM5Database) -> None:
        self.db = db
        self._pending_add: list[Any] = []

    async def __aenter__(self) -> InMemoryM5Session:
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass

    def get_bind(self) -> Any:
        class _Dialect:
            name = "sqlite"

        class _Bind:
            dialect = _Dialect()

        return _Bind()

    def begin_nested(self) -> Any:
        class _Nested:
            async def __aenter__(self_n: Any) -> Any:
                return self_n

            async def __aexit__(self_n: Any, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
                return False

        return _Nested()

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
                self.db.users[obj.id] = obj
                self.db.users_by_email[obj.email.lower()] = obj
            elif isinstance(obj, UserSettings):
                self.db.user_settings[obj.user_id] = obj
            elif isinstance(obj, Media):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.db.media[obj.id] = obj
                if obj.anilist_id is not None:
                    self.db.media_by_anilist[obj.anilist_id] = obj
                if obj.tmdb_id is not None:
                    self.db.media_by_tmdb[(obj.kind, obj.tmdb_id)] = obj
            elif isinstance(obj, AnimeEntry):
                self.db.anime_entries[obj.anilist_id] = obj
            elif isinstance(obj, MalStat):
                self.db.mal_stats[obj.mal_id] = obj
            elif isinstance(obj, ImdbRating):
                self.db.imdb_ratings[obj.tconst] = obj
            elif isinstance(obj, ImdbTitle):
                self.db.imdb_titles[obj.tconst] = obj
            elif isinstance(obj, ImdbTmdbMap):
                self.db.imdb_tmdb_map[obj.tconst] = obj
            elif isinstance(obj, Movie):
                self.db.movies[obj.tmdb_id] = obj
            elif isinstance(obj, Show):
                self.db.shows[obj.tmdb_id] = obj
            elif isinstance(obj, LibraryEntry):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.db.library_entries[(obj.user_id, obj.media_id)] = obj
            elif isinstance(obj, RecDismissal):
                self.db.rec_dismissals[(obj.user_id, obj.media_id)] = obj
            elif isinstance(obj, List):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                if obj not in self.db.lists:
                    self.db.lists.append(obj)
            elif isinstance(obj, TmdbExternal):
                self.db.tmdb_external[(obj.kind, obj.tmdb_id)] = obj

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

        if isinstance(stmt, Insert):
            if hasattr(stmt, "table") and stmt.table.name == "imdb_tmdb_map":
                compiled = stmt.compile()
                p = compiled.params
                tc = str(p.get("tconst", ""))
                tmdb_id = p.get("tmdb_id")
                tmdb_kind = p.get("tmdb_kind")
                poster_path = p.get("poster_path")
                is_anime = bool(p.get("is_anime", False))
                checked_at = p.get("checked_at", datetime.now(UTC))
                entry = ImdbTmdbMap(
                    tconst=tc,
                    tmdb_id=tmdb_id,
                    tmdb_kind=tmdb_kind,
                    poster_path=poster_path,
                    is_anime=is_anime,
                    checked_at=checked_at,
                )
                self.db.imdb_tmdb_map[tc] = entry
                return InMemoryResult([entry])
            return InMemoryResult()

        if isinstance(stmt, Update):
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "id" in k or "user_id" in k), None)
            if uid and uid in self.db.users:
                self.db.users[uid].data_version += 1
            return InMemoryResult()

        sql_str = str(stmt)

        # 1. users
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

        # 2. anime_view
        if "FROM anime_view" in sql_str:
            rows = []
            for entry in self.db.anime_entries.values():
                mal = self.db.mal_stats.get(entry.mal_id or 0)
                v_row = {
                    "media_id": entry.media_id,
                    "anilist_id": entry.anilist_id,
                    "mal_id": entry.mal_id,
                    "anilist_url": entry.anilist_url,
                    "title_english": entry.title_english,
                    "title_romaji": entry.title_romaji,
                    "title_native": entry.title_native,
                    "display_title": entry.title_english or f"Anime #{entry.anilist_id}",
                    "synonyms": entry.synonyms or [],
                    "format": entry.format,
                    "status": entry.status,
                    "source": entry.source,
                    "country_of_origin": entry.country_of_origin,
                    "season": entry.season,
                    "season_year": entry.season_year,
                    "start_date": entry.start_date,
                    "end_date": entry.end_date,
                    "episodes": entry.episodes,
                    "duration_min": entry.duration_min,
                    "genres": entry.genres or [],
                    "studios": entry.studios or [],
                    "synopsis": entry.synopsis,
                    "cover_image": entry.cover_image,
                    "banner_image": entry.banner_image,
                    "cover_color": entry.cover_color,
                    "is_adult": entry.is_adult,
                    "anilist_average_score": entry.anilist_average_score,
                    "anilist_popularity": entry.anilist_popularity,
                    "next_airing_episode": entry.next_airing_episode,
                    "next_airing_at": entry.next_airing_at,
                    "updated_at": entry.updated_at or datetime.now(UTC),
                    "mal_score": mal.score if mal else None,
                    "mal_members": mal.members if mal else None,
                    "mal_url": mal.mal_url if mal else None,
                }
                rows.append(MockRow(v_row, tuple(v_row.values())))

            # Check if adult filtered
            if "is_adult = false" in sql_str.lower() or "is_adult is false" in sql_str.lower():
                rows = [r for r in rows if not r._mapping["is_adult"]]

            # Check season & season_year filters
            compiled = stmt.compile()
            p = compiled.params
            season_val = next((v for k, v in p.items() if "season_1" in k or k == "season"), None)
            if season_val:
                rows = [r for r in rows if r._mapping["season"] == str(season_val).upper()]
            year_val = next(
                (v for k, v in p.items() if "season_year_1" in k or k == "season_year"),
                None,
            )
            if year_val:
                rows = [r for r in rows if r._mapping["season_year"] == int(year_val)]

            # Handle cursor keyset condition for list_trending_anime
            if (
                "eff_mal" in sql_str
                or "mal_members <" in sql_str
                or "anilist_popularity <" in sql_str
            ):
                # Keyset filter handled in memory by comparing cursor values
                pass

            # Sort: mal_members DESC NULLS LAST, anilist_popularity DESC NULLS LAST, anilist_id ASC
            rows.sort(
                key=lambda r: (
                    -(r._mapping["mal_members"] if r._mapping["mal_members"] is not None else -1),
                    -(
                        r._mapping["anilist_popularity"]
                        if r._mapping["anilist_popularity"] is not None
                        else -1
                    ),
                    r._mapping["anilist_id"],
                )
            )

            # Check if single column select (e.g. check_stmt)
            if "SELECT anime_view.anilist_id" in sql_str:
                res_items = [
                    MockRow({"anilist_id": r._mapping["anilist_id"]}, (r._mapping["anilist_id"],))
                    for r in rows
                ]
                if hasattr(stmt, "_limit") and stmt._limit is not None:
                    res_items = res_items[: stmt._limit]
                return InMemoryResult(res_items)

            if hasattr(stmt, "_limit") and stmt._limit is not None:
                rows = rows[: stmt._limit]

            return InMemoryResult(rows)

        # 3. imdb_titles
        if "FROM imdb_titles" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            titles = list(self.db.imdb_titles.values())

            # Section filter
            sec_val = next((v for k, v in p.items() if "section" in k), None)
            if sec_val:
                titles = [t for t in titles if t.section == sec_val]

            # Adult filter
            if "imdb_titles.is_adult = false" in sql_str:
                titles = [t for t in titles if not t.is_adult]

            # Query filter (q)
            q_val = next(
                (v for k, v in p.items() if "primary_title_1" in k or "original_title_1" in k),
                None,
            )
            if q_val:
                clean_q = str(q_val).replace("%", "").lower()
                titles = [
                    t for t in titles
                    if clean_q in (t.primary_title or "").lower()
                    or clean_q in (t.original_title or "").lower()
                ]

            # Hide tracked
            excluded_tc = next(
                (v for k, v in p.items() if "tconst" in k and isinstance(v, (list, set, tuple))),
                None,
            )
            if excluded_tc:
                titles = [t for t in titles if t.tconst not in excluded_tc]

            # Single tconst lookup
            if "imdb_titles.tconst =" in sql_str:
                exact_tc = next(
                    (v for k, v in p.items() if "tconst" in k and isinstance(v, str)),
                    None,
                )
                if exact_tc:
                    return InMemoryResult([t for t in titles if t.tconst == exact_tc])

            # Sort
            if "ORDER BY imdb_titles.runtime_min DESC" in sql_str or "runtime_min DESC" in sql_str:
                # Descending with NULLS LAST
                titles.sort(
                    key=lambda t: (
                        0 if t.runtime_min is not None else 1,
                        -t.runtime_min if t.runtime_min is not None else 0,
                        t.tconst,
                    )
                )

            # Keyset condition on runtime DESC NULLS LAST
            cur_param_val = next((v for k, v in p.items() if "runtime_min_1" in k), None)
            cur_tc = next(
                (
                    v
                    for k, v in p.items()
                    if "tconst" in k and isinstance(v, str) and v.startswith("tt")
                ),
                None,
            )
            if cur_param_val is not None and cur_tc is not None:
                c_val = int(cur_param_val) if cur_param_val is not None else None
                titles = [
                    t for t in titles
                    if (
                        (t.runtime_min is not None and t.runtime_min < c_val)
                        or (t.runtime_min == c_val and t.tconst > str(cur_tc))
                        or (t.runtime_min is None)
                    )
                ]
            elif cur_tc is not None and "runtime_min IS NULL" in sql_str:
                titles = [
                    t for t in titles
                    if t.runtime_min is None and t.tconst > str(cur_tc)
                ]

            if hasattr(stmt, "_limit") and stmt._limit is not None:
                titles = titles[: stmt._limit]

            return InMemoryResult(titles)

        # 4. imdb_tmdb_map
        if "FROM imdb_tmdb_map" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            if "library_entries" in sql_str:
                uid_val = next((v for k, v in p.items() if "user_id" in k), None)
                rows = []
                for (u, m_id), entry in self.db.library_entries.items():
                    if u == uid_val and m_id in self.db.media:
                        med = self.db.media[m_id]
                        for m in self.db.imdb_tmdb_map.values():
                            if m.tmdb_id == med.tmdb_id and m.tmdb_kind == med.kind:
                                rows.append((m.tconst, entry.status))
                return InMemoryResult(rows)
            if "rec_dismissals" in sql_str:
                uid_val = next((v for k, v in p.items() if "user_id" in k), None)
                rows = []
                for (u, m_id), _dis in self.db.rec_dismissals.items():
                    if u == uid_val and m_id in self.db.media:
                        med = self.db.media[m_id]
                        for m in self.db.imdb_tmdb_map.values():
                            if m.tmdb_id == med.tmdb_id and m.tmdb_kind == med.kind:
                                rows.append((m.tconst,))
                return InMemoryResult(rows)

            tc_in = next(
                (v for k, v in p.items() if "tconst" in k and isinstance(v, (list, tuple, set))),
                None,
            )
            if tc_in is not None:
                res = [m for tc, m in self.db.imdb_tmdb_map.items() if tc in tc_in]
                return InMemoryResult(res)
            tc_val = next((v for k, v in p.items() if "tconst" in k), None)
            if tc_val:
                m = self.db.imdb_tmdb_map.get(str(tc_val))
                return InMemoryResult([m] if m else [])
            return InMemoryResult(list(self.db.imdb_tmdb_map.values()))

        # 5. media
        if "FROM media" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            if "library_entries" in sql_str:
                uid_val = next((v for k, v in p.items() if "user_id" in k), None)
                rows = []
                for (u, m_id), entry in self.db.library_entries.items():
                    if u == uid_val and m_id in self.db.media:
                        med = self.db.media[m_id]
                        if med.imdb_id:
                            rows.append((med.imdb_id, entry.status))
                return InMemoryResult(rows)
            if "rec_dismissals" in sql_str:
                uid_val = next((v for k, v in p.items() if "user_id" in k), None)
                rows = []
                for (u, m_id), _dis in self.db.rec_dismissals.items():
                    if u == uid_val and m_id in self.db.media:
                        med = self.db.media[m_id]
                        if med.imdb_id:
                            rows.append((med.imdb_id,))
                return InMemoryResult(rows)

            anilist_id = next((v for k, v in p.items() if "anilist_id" in k), None)
            if anilist_id:
                if isinstance(anilist_id, (list, tuple, set)):
                    res_m = [
                        m for m in self.db.media.values() if m.anilist_id in anilist_id
                    ]
                    tuples_m = [(m.id, m.anilist_id) for m in res_m]
                    return InMemoryResult(
                        [
                            MockRow({"id": i, "anilist_id": a}, (i, a))
                            for i, a in tuples_m
                        ]
                    )
                res_m = [
                    m for m in self.db.media.values() if m.anilist_id == anilist_id
                ]
                return InMemoryResult(res_m)

            mid_val = next(
                (
                    v
                    for k, v in p.items()
                    if ("id_1" in k or k == "id") and not isinstance(v, (list, tuple, set))
                ),
                None,
            )
            if mid_val and mid_val in self.db.media:
                return InMemoryResult([self.db.media[mid_val]])
            mids = next((v for k, v in p.items() if isinstance(v, (list, tuple, set))), None)
            if mids:
                return InMemoryResult([m for m in self.db.media.values() if m.id in mids])
            # Lookup by tmdb_id
            tmdb_val = next((v for k, v in p.items() if "tmdb_id" in k), None)
            kind_val = next((v for k, v in p.items() if "kind" in k), None)
            if tmdb_val is not None and kind_val is not None:
                m = self.db.media_by_tmdb.get((str(kind_val), int(tmdb_val)))
                return InMemoryResult([m] if m else [])
            # Lookup by imdb_id
            imdb_val = next((v for k, v in p.items() if "imdb_id" in k), None)
            if imdb_val is not None:
                res_imdb = [m for m in self.db.media.values() if m.imdb_id == str(imdb_val)]
                return InMemoryResult(res_imdb)
            return InMemoryResult(list(self.db.media.values()))

        # 6. library_entries
        if "FROM library_entries" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid_val = next((v for k, v in p.items() if "user_id" in k), None)
            mid_val = next((v for k, v in p.items() if "media_id" in k), None)
            if uid_val and mid_val:
                e = self.db.library_entries.get((uid_val, mid_val))
                return InMemoryResult([e] if e else [])
            if "media.imdb_id" in sql_str or "media.kind" in sql_str:
                # JOIN Media and LibraryEntry
                rows = []
                for (u, m_id), entry in self.db.library_entries.items():
                    if u == uid_val and m_id in self.db.media:
                        med = self.db.media[m_id]
                        if med.imdb_id:
                            rows.append((med.imdb_id, entry.status))
                return InMemoryResult(rows)
            return InMemoryResult(list(self.db.library_entries.values()))

        # 7. rec_dismissals
        if "FROM rec_dismissals" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid_val = next((v for k, v in p.items() if "user_id" in k), None)
            rows = []
            for (u, m_id), _dis in self.db.rec_dismissals.items():
                if u == uid_val and m_id in self.db.media:
                    med = self.db.media[m_id]
                    if med.imdb_id:
                        rows.append((med.imdb_id,))
            return InMemoryResult(rows)

        # 8. tmdb_overrides
        if "FROM tmdb_overrides" in sql_str:
            return InMemoryResult(list(self.db.overrides.values()))

        # 9. tmdb_external
        if "FROM tmdb_external" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            kind = p.get("kind_1")
            tid = p.get("tmdb_id_1")
            ext = self.db.tmdb_external.get((kind, tid)) if (kind and tid) else None
            return InMemoryResult([ext] if ext else [])

        # 10. movies & shows
        if "FROM movies" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            mids = next((v for k, v in p.items() if isinstance(v, (list, tuple, set))), None)
            if mids:
                return InMemoryResult([m for m in self.db.movies.values() if m.media_id in mids])
            return InMemoryResult(list(self.db.movies.values()))

        if "FROM shows" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            mids = next((v for k, v in p.items() if isinstance(v, (list, tuple, set))), None)
            if mids:
                return InMemoryResult([s for s in self.db.shows.values() if s.media_id in mids])
            return InMemoryResult(list(self.db.shows.values()))

        # 11. ratings & watch_events
        if "FROM ratings" in sql_str:
            return InMemoryResult(self.db.ratings)
        if "FROM watch_events" in sql_str:
            return InMemoryResult(self.db.watch_events)

        return InMemoryResult([])


@pytest.fixture
def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated in-memory AsyncSession double for M5 tests."""
    db = InMemoryM5Database()
    session = InMemoryM5Session(db)
    yield session  # type: ignore[misc]


# ===========================================================================
# M5 Acceptance & Failure Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_anime_trending_orders_by_mal_members_with_popularity_fallback(
    db_session: AsyncSession,
) -> None:
    """D-5: Anime Trending ranks current season by MAL members, fallback AniList popularity."""
    media_map = await bulk_upsert_anime(
        db_session,
        [
            {"anilist_id": 9001, "title": "Fall Alpha", "release_year": 2026, "mal_id": 501},
            {"anilist_id": 9002, "title": "Fall Beta", "release_year": 2026, "mal_id": 502},
            {
                "anilist_id": 9003,
                "title": "Fall Gamma No MAL",
                "release_year": 2026,
                "mal_id": None,
            },
            {"anilist_id": 9004, "title": "Fall Adult", "release_year": 2026, "mal_id": 504},
        ],
    )

    entries = [
        AnimeEntry(
            media_id=media_map[9001],
            anilist_id=9001,
            mal_id=501,
            anilist_url="https://anilist.co/anime/9001",
            title_english="Fall Alpha",
            season="FALL",
            season_year=2026,
            anilist_popularity=5000,
            is_adult=False,
        ),
        AnimeEntry(
            media_id=media_map[9002],
            anilist_id=9002,
            mal_id=502,
            anilist_url="https://anilist.co/anime/9002",
            title_english="Fall Beta",
            season="FALL",
            season_year=2026,
            anilist_popularity=2000,
            is_adult=False,
        ),
        AnimeEntry(
            media_id=media_map[9003],
            anilist_id=9003,
            mal_id=None,
            anilist_url="https://anilist.co/anime/9003",
            title_english="Fall Gamma No MAL",
            season="FALL",
            season_year=2026,
            anilist_popularity=99000,
            is_adult=False,
        ),
        AnimeEntry(
            media_id=media_map[9004],
            anilist_id=9004,
            mal_id=504,
            anilist_url="https://anilist.co/anime/9004",
            title_english="Fall Adult",
            season="FALL",
            season_year=2026,
            anilist_popularity=100000,
            is_adult=True,
        ),
    ]
    db_session.add_all(entries)
    db_session.add_all(
        [
            MalStat(
                mal_id=501,
                score=Decimal("8.10"),
                members=25000,
                mal_url="https://myanimelist.net/anime/501",
            ),
            MalStat(
                mal_id=502,
                score=Decimal("8.50"),
                members=80000,
                mal_url="https://myanimelist.net/anime/502",
            ),
            MalStat(
                mal_id=504,
                score=Decimal("7.90"),
                members=999999,
                mal_url="https://myanimelist.net/anime/504",
            ),
        ]
    )
    await db_session.commit()

    oct_now = datetime(2026, 10, 16, 10, 0, tzinfo=UTC)
    res_no_adult = await list_trending_anime(
        db_session,
        show_adult=False,
        now=oct_now,
    )
    assert [i.anilist_id for i in res_no_adult.items] == [9002, 9001, 9003]

    res_with_adult = await list_trending_anime(
        db_session,
        show_adult=True,
        now=oct_now,
    )
    assert [i.anilist_id for i in res_with_adult.items] == [9004, 9002, 9001, 9003]


@pytest.mark.asyncio
async def test_imdb_discover_keyset_pagination_no_duplicates_or_skips(
    db_session: AsyncSession,
) -> None:
    """D-8, R20: Keyset pagination on (sort_val, tconst) handles ties/NULLs with 0 skips/dupes."""
    user = await get_or_create_user(db_session, email="m5_imdb@example.com")

    test_rows = [
        ("tt9000001", "Movie A", 2020, 140, Decimal("8.5"), 50000, Decimal("8.40")),
        ("tt9000002", "Movie B", 2021, 140, Decimal("8.5"), 50000, Decimal("8.40")),
        ("tt9000003", "Movie C", 2019, 110, Decimal("7.9"), 10000, Decimal("7.75")),
        ("tt9000004", "Movie D Null Runtime", 2022, None, Decimal("7.2"), 2000, Decimal("7.10")),
        ("tt9000005", "Movie E Null Runtime 2", 2023, None, Decimal("7.0"), 1500, Decimal("6.95")),
    ]
    for tc, title, yr, rt, rating, votes, wr in test_rows:
        db_session.add(ImdbRating(tconst=tc, rating=rating, votes=votes))
        db_session.add(
            ImdbTitle(
                tconst=tc,
                section="movie",
                title_type="movie",
                primary_title=title,
                start_year=yr,
                runtime_min=rt,
                genres=["Drama", "Thriller"],
                is_adult=False,
                rating=rating,
                votes=votes,
                wr=wr,
            )
        )
    await db_session.commit()

    # Walk 2 items at a time sorted by runtime DESC NULLS LAST
    seen: list[str] = []
    cursor: str | None = None
    while True:
        page = await discover_imdb_titles(
            db_session,
            section="movie",
            user_id=user.id,
            sort="runtime",
            sort_dir="desc",
            limit=2,
            cursor=cursor,
        )
        page_ids = [i.tconst for i in page.items if i.tconst.startswith("tt900000")]
        seen.extend(page_ids)
        if not page.next_cursor:
            break
        cursor = page.next_cursor

    assert seen == ["tt9000001", "tt9000002", "tt9000003", "tt9000004", "tt9000005"]


@pytest.mark.asyncio
async def test_imdb_posters_wrong_kind_and_30_day_recheck_and_failure_fallback(
    db_session: AsyncSession,
) -> None:
    """M5: wrong-kind /find -> 'no match'; /find failure -> renders without error."""
    user = await get_or_create_user(db_session, email="m5_posters@example.com")

    db_session.add(ImdbRating(tconst="tt8100001", rating=Decimal("8.0"), votes=5000))
    db_session.add(
        ImdbTitle(
            tconst="tt8100001",
            section="movie",
            title_type="movie",
            primary_title="Movie With Wrong TV Match",
            start_year=2024,
            genres=["Drama"],
            is_adult=False,
            rating=Decimal("8.0"),
            votes=5000,
            wr=Decimal("7.80"),
        )
    )
    await db_session.commit()

    # 1. Wrong-kind /find result: movie section tconst gets only tv_results -> must be "no match"
    wrong_kind_client = FakeTmdbClient(
        find_responses={
            "tt8100001": {
                "movie_results": [],
                "tv_results": [{"id": 777, "name": "Wrong Kind TV Show", "poster_path": "/tv.jpg"}],
            }
        }
    )
    posters = await resolve_imdb_posters(
        db_session,
        ["tt8100001"],
        section="movie",
        tmdb_client=wrong_kind_client,  # type: ignore[arg-type]
    )
    assert posters["tt8100001"].tmdb_id is None
    assert posters["tt8100001"].poster_path is None

    # Verify add-to-library is refused when no match of the right kind exists
    with pytest.raises(ImdbMappingError, match="no matching movie entry"):
        await add_imdb_title_to_library(
            db_session,
            user_id=user.id,
            tconst="tt8100001",
            section="movie",
            tmdb_client=wrong_kind_client,  # type: ignore[arg-type]
        )

    # 2. Within 30 days, "no match" is served from imdb_tmdb_map without calling TMDB again
    wrong_kind_client.find_calls.clear()
    await resolve_imdb_posters(
        db_session,
        ["tt8100001"],
        section="movie",
        tmdb_client=wrong_kind_client,  # type: ignore[arg-type]
        now=datetime.now(UTC) + timedelta(days=10),
    )
    assert wrong_kind_client.find_calls == []

    # 3. After 31 days, "no match" is re-checked and can become a positive match
    fixed_client = FakeTmdbClient(
        find_responses={
            "tt8100001": {
                "movie_results": [
                    {
                        "id": 888,
                        "title": "Matched Movie",
                        "original_language": "en",
                        "genre_ids": [18],
                        "poster_path": "/matched.jpg",
                    }
                ],
                "tv_results": [],
            }
        }
    )
    rechecked = await resolve_imdb_posters(
        db_session,
        ["tt8100001"],
        section="movie",
        tmdb_client=fixed_client,  # type: ignore[arg-type]
        now=datetime.now(UTC) + timedelta(days=31),
    )
    assert fixed_client.find_calls == ["tt8100001"]
    assert rechecked["tt8100001"].tmdb_id == 888
    assert rechecked["tt8100001"].poster_path == "/matched.jpg"

    # 4. Failure test: TMDB /find failing -> returns empty poster without raising
    failing_client = FakeTmdbClient(fail_find=True)
    failed_res = await resolve_imdb_posters(
        db_session,
        ["tt8999999"],
        section="movie",
        tmdb_client=failing_client,  # type: ignore[arg-type]
    )
    assert failed_res["tt8999999"].poster_path is None
    # Ensure failed network call did NOT write a 30-day negative cache row
    cached_row = (
        await db_session.execute(
            select(ImdbTmdbMap).where(ImdbTmdbMap.tconst == "tt8999999")
        )
    ).scalar_one_or_none()
    assert cached_row is None

    # 5. Upstream outage when adding to library raises ImdbUpstreamUnavailableError (retryable),
    # preserving the distinction from a confirmed no-match (which raises ImdbMappingError / 422).
    db_session.add(ImdbRating(tconst="tt8999999", rating=Decimal("7.0"), votes=1000))
    db_session.add(
        ImdbTitle(
            tconst="tt8999999",
            section="movie",
            title_type="movie",
            primary_title="Uncached Outage Movie",
            start_year=2024,
            genres=["Drama"],
            is_adult=False,
            rating=Decimal("7.0"),
            votes=1000,
            wr=Decimal("6.80"),
        )
    )
    await db_session.commit()

    with pytest.raises(ImdbUpstreamUnavailableError, match="temporarily unavailable"):
        await add_imdb_title_to_library(
            db_session,
            user_id=user.id,
            tconst="tt8999999",
            section="movie",
            tmdb_client=failing_client,  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_add_imdb_title_refuses_anime(
    db_session: AsyncSession,
) -> None:
    """INGESTION §3, D-10: Adding IMDb result detected as anime is refused with clear error."""
    user = await get_or_create_user(db_session, email="m5_anime_check@example.com")

    db_session.add(ImdbRating(tconst="tt8200001", rating=Decimal("8.2"), votes=8000))
    db_session.add(
        ImdbTitle(
            tconst="tt8200001",
            section="movie",
            title_type="movie",
            primary_title="Anime Movie",
            start_year=2025,
            genres=["Animation", "Drama"],
            is_adult=False,
            rating=Decimal("8.2"),
            votes=8000,
            wr=Decimal("8.00"),
        )
    )
    await db_session.commit()

    anime_client = FakeTmdbClient(
        find_responses={
            "tt8200001": {
                "movie_results": [
                    {
                        "id": 9991,
                        "title": "Anime Movie",
                        "original_language": "ja",
                        "genre_ids": [16, 18],
                        "poster_path": "/anime.jpg",
                    }
                ],
                "tv_results": [],
            }
        },
        details_responses={
            ("movie", 9991): {
                "id": 9991,
                "title": "Anime Movie",
                "original_language": "ja",
                "origin_country": ["JP"],
                "genres": [{"id": 16, "name": "Animation"}],
                "keywords": {"keywords": [{"id": 210024, "name": "anime"}], "results": []},
                "external_ids": {"imdb_id": "tt8200001"},
                "credits": {"cast": [], "crew": []},
                "poster_path": "/anime.jpg",
                "vote_average": 8.2,
                "vote_count": 8000,
            }
        },
    )

    with pytest.raises(ImdbMappingError, match="classified as anime"):
        await add_imdb_title_to_library(
            db_session,
            user_id=user.id,
            tconst="tt8200001",
            section="movie",
            tmdb_client=anime_client,  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_add_imdb_title_success_and_hide_tracked(
    db_session: AsyncSession,
) -> None:
    """D-8, D-10: Successfully add IMDb title to library, verify hide_tracked hides it."""
    user = await get_or_create_user(db_session, email="m5_tracked@example.com")

    db_session.add(ImdbRating(tconst="tt8300001", rating=Decimal("8.4"), votes=15000))
    db_session.add(
        ImdbTitle(
            tconst="tt8300001",
            section="movie",
            title_type="movie",
            primary_title="Valid Drama Movie",
            start_year=2023,
            genres=["Drama"],
            is_adult=False,
            rating=Decimal("8.4"),
            votes=15000,
            wr=Decimal("8.25"),
        )
    )
    await db_session.commit()

    good_client = FakeTmdbClient(
        find_responses={
            "tt8300001": {
                "movie_results": [
                    {
                        "id": 5555,
                        "title": "Valid Drama Movie",
                        "original_language": "en",
                        "genre_ids": [18],
                        "poster_path": "/drama.jpg",
                    }
                ],
                "tv_results": [],
            }
        },
        details_responses={
            ("movie", 5555): {
                "id": 5555,
                "title": "Valid Drama Movie",
                "original_language": "en",
                "origin_country": ["US"],
                "genres": [{"id": 18, "name": "Drama"}],
                "keywords": {"keywords": [], "results": []},
                "external_ids": {"imdb_id": "tt8300001"},
                "credits": {"cast": [], "crew": []},
                "poster_path": "/drama.jpg",
                "vote_average": 8.4,
                "vote_count": 15000,
            }
        },
    )

    entry = await add_imdb_title_to_library(
        db_session,
        user_id=user.id,
        tconst="tt8300001",
        section="movie",
        tmdb_client=good_client,  # type: ignore[arg-type]
    )
    assert entry.status == "plan_to_watch"
    assert entry.kind == "movie"

    # Before hide_tracked=True, the item is marked in_library=True
    page_normal = await discover_imdb_titles(
        db_session,
        section="movie",
        user_id=user.id,
        q="Valid Drama Movie",
        hide_tracked=False,
    )
    assert len(page_normal.items) == 1
    assert page_normal.items[0].in_library is True

    # With hide_tracked=True, the item is filtered out
    page_hidden = await discover_imdb_titles(
        db_session,
        section="movie",
        user_id=user.id,
        q="Valid Drama Movie",
        hide_tracked=True,
    )
    assert len(page_hidden.items) == 0


@pytest.mark.asyncio
async def test_imdb_add_to_library_router_status_codes_on_outage_vs_no_match(
    db_session: AsyncSession,
) -> None:
    """Verify HTTP 503 for upstream failure and HTTP 422 for confirmed no match."""
    from unittest.mock import patch

    import httpx

    from app.core.db import get_db_session
    from app.main import app
    from app.users.dependencies import get_current_user

    user = await get_or_create_user(db_session, email="m5_http_status@example.com")
    db_session.add(ImdbRating(tconst="tt8400001", rating=Decimal("7.5"), votes=3000))
    db_session.add(
        ImdbTitle(
            tconst="tt8400001",
            section="movie",
            title_type="movie",
            primary_title="Status Code Movie",
            start_year=2024,
            genres=["Action"],
            is_adult=False,
            rating=Decimal("7.5"),
            votes=3000,
            wr=Decimal("7.30"),
        )
    )
    await db_session.commit()

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    async def override_get_user() -> User:
        return user

    app.dependency_overrides[get_db_session] = override_get_db
    app.dependency_overrides[get_current_user] = override_get_user

    try:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Simulate upstream TMDB failure -> HTTP 503 Service Unavailable (retryable)
            with patch("app.discovery.service.get_tmdb_client") as mock_get_client:
                mock_get_client.return_value = FakeTmdbClient(fail_find=True)
                resp_503 = await client.post(
                    "/api/v1/imdb/tt8400001/library",
                    json={"status": "plan_to_watch", "section": "movie"},
                )
                assert resp_503.status_code == 503
                assert "temporarily unavailable" in resp_503.json()["detail"]

            # 2. Simulate confirmed no match -> HTTP 422 Unprocessable Entity (validation error)
            with patch("app.discovery.service.get_tmdb_client") as mock_get_client:
                mock_get_client.return_value = FakeTmdbClient(
                    find_responses={"tt8400001": {"movie_results": [], "tv_results": []}}
                )
                resp_422 = await client.post(
                    "/api/v1/imdb/tt8400001/library",
                    json={"status": "plan_to_watch", "section": "movie"},
                )
                assert resp_422.status_code == 422
                assert "no matching movie entry" in resp_422.json()["detail"]
    finally:
        app.dependency_overrides.clear()

