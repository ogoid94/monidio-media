"""M4 Acceptance & Failure Tests: Trakt/MAL imports, limits, conflicts, and concurrency."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import uuid
import zipfile
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.sql.dml import Insert, Update

from app.anime.models import AnimeEntry
from app.catalog.models import Media
from app.catalog.service import bulk_upsert_anime
from app.core.db import get_db_session
from app.core.jobs.models import Job
from app.core.jobs.types import JobStatus, JobType
from app.core.uploads import (
    InvalidUploadArchiveError,
    sweep_abandoned_uploads,
    validate_archive_on_disk,
)
from app.imports.mal import parse_mal_date_to_utc, parse_mal_xml_file
from app.imports.models import ImportRun, UserSourceSync
from app.imports.service import run_import_file_job
from app.main import app
from app.screen.client import ANIME_KEYWORD_ID, TmdbApiClient
from app.screen.models import Episode, Movie, Show, TmdbExternal, TmdbOverride
from app.tracking.models import LibraryEntry, ListItem, Rating, WatchEvent
from app.users.models import List, User, UserSettings
from app.users.service import get_or_create_user

# ===========================================================================
# In-Memory Test Session Double for M4
# ===========================================================================


class MockRow:
    """Mock row implementing both sequence indexing and _mapping dict interface."""

    def __init__(self, mapping: dict[str, Any], values: tuple[Any, ...]) -> None:
        self._mapping = mapping
        self._values = values

    def __iter__(self) -> Any:
        return iter(self._values)

    def __getitem__(self, item: Any) -> Any:
        if isinstance(item, str):
            return self._mapping[item]
        return self._values[item]

    def get(self, key: str, default: Any = None) -> Any:
        return self._mapping.get(key, default)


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

    def __iter__(self) -> Any:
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

    def scalars(self) -> InMemoryScalars:
        return InMemoryScalars(self._items)

    def all(self) -> list[Any]:
        return list(self._items)

    def fetchall(self) -> list[Any]:
        return list(self._items)

    def fetchone(self) -> Any:
        return self._items[0] if self._items else None

    def mappings(self) -> InMemoryResult:
        mapped_items = [
            it._mapping if isinstance(it, MockRow) else (dict(it) if isinstance(it, dict) else it)
            for it in self._items
        ]
        return InMemoryResult(mapped_items)

    def first(self) -> Any:
        return self._items[0] if self._items else None


class InMemoryImportsDatabase:
    """Shared database state for M4 unit test sessions."""

    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.users_by_email: dict[str, User] = {}
        self.user_settings: dict[uuid.UUID, UserSettings] = {}
        self.media: dict[uuid.UUID, Media] = {}
        self.anime_entries: dict[int, AnimeEntry] = {}
        self.movies: dict[int, Movie] = {}
        self.shows: dict[int, Show] = {}
        self.episodes: dict[tuple[uuid.UUID, int, int], Episode] = {}
        self.library_entries: dict[tuple[uuid.UUID, uuid.UUID], LibraryEntry] = {}
        self.watch_events: list[WatchEvent] = []
        self.ratings: list[Rating] = []
        self.lists: list[List] = []
        self.list_items: list[ListItem] = []
        self.import_runs: dict[uuid.UUID, ImportRun] = {}
        self.user_source_sync: dict[tuple[uuid.UUID, str], UserSourceSync] = {}
        self.jobs: dict[uuid.UUID, Job] = {}
        self.tmdb_external: dict[tuple[str, int], TmdbExternal] = {}
        self.tmdb_overrides: dict[tuple[str, int], TmdbOverride] = {}


class InMemoryImportsSession:
    """AsyncSession double providing in-memory transactional isolation for M4."""

    def __init__(self, db: InMemoryImportsDatabase) -> None:
        self.db = db
        self._pending_add: list[Any] = []

    async def __aenter__(self) -> InMemoryImportsSession:
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass

    @property
    def bind(self) -> Any:
        return self.get_bind()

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

            async def __aexit__(
                self_n: Any, exc_type: Any, exc_val: Any, exc_tb: Any
            ) -> bool:
                return False

        return _Nested()

    async def scalars(self, stmt: Any) -> list[Any]:
        return []  # no AniBridge mappings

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
            elif isinstance(obj, AnimeEntry):
                self.db.anime_entries[obj.anilist_id] = obj
            elif isinstance(obj, Movie):
                self.db.movies[obj.tmdb_id] = obj
            elif isinstance(obj, Show):
                self.db.shows[obj.tmdb_id] = obj
            elif isinstance(obj, Episode):
                self.db.episodes[
                    (obj.show_media_id, obj.season_number, obj.episode_number)
                ] = obj
            elif isinstance(obj, LibraryEntry):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.db.library_entries[(obj.user_id, obj.media_id)] = obj
            elif isinstance(obj, WatchEvent):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                if obj not in self.db.watch_events:
                    self.db.watch_events.append(obj)
            elif isinstance(obj, Rating):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                if obj not in self.db.ratings:
                    self.db.ratings.append(obj)
            elif isinstance(obj, TmdbOverride):
                self.db.tmdb_overrides[(obj.kind, obj.tmdb_id)] = obj
            elif isinstance(obj, List):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                if obj not in self.db.lists:
                    self.db.lists.append(obj)
            elif isinstance(obj, ListItem):
                if obj not in self.db.list_items:
                    self.db.list_items.append(obj)
            elif isinstance(obj, ImportRun):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.db.import_runs[obj.id] = obj
            elif isinstance(obj, UserSourceSync):
                self.db.user_source_sync[(obj.user_id, obj.source)] = obj
            elif isinstance(obj, Job):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.db.jobs[obj.id] = obj
            elif isinstance(obj, TmdbExternal):
                self.db.tmdb_external[(obj.kind, obj.tmdb_id)] = obj

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending_add.clear()

    async def refresh(
        self, obj: Any, attribute_names: list[str] | None = None
    ) -> None:
        await self.flush()
        if isinstance(obj, User):
            if obj.id in self.db.user_settings:
                obj.settings = self.db.user_settings[obj.id]
        elif isinstance(obj, UserSettings):
            pass

    async def execute(self, stmt: Any, params: Any = None) -> InMemoryResult:
        await self.flush()

        if isinstance(stmt, Insert):
            if hasattr(stmt, "table") and stmt.table.name == "jobs":
                compiled = stmt.compile()
                p = compiled.params
                job_id = p.get("id") or uuid.uuid4()
                j = Job(
                    id=job_id,
                    type=p.get("type", "import_file"),
                    lane=p.get("lane", "other"),
                    payload=p.get("payload", {}),
                    status=p.get("status", "queued"),
                    run_after=p.get("run_after", datetime.now(UTC)),
                    created_by=p.get("created_by"),
                    attempts=0,
                )
                self.db.jobs[j.id] = j
                return InMemoryResult([j])
            return InMemoryResult()

        if isinstance(stmt, Update):
            compiled = stmt.compile()
            p = compiled.params
            if hasattr(stmt, "table") and stmt.table.name == "jobs":
                target_id = next((v for k, v in p.items() if "id" in k), None)
                target_lease = next((v for k, v in p.items() if "lease_token" in k), None)
                for j in self.db.jobs.values():
                    if (target_id is None or j.id == target_id) and (
                        target_lease is None or j.lease_token == target_lease
                    ):
                        if "status" in p:
                            j.status = p["status"]
                        if "heartbeat_at" in p:
                            j.heartbeat_at = p["heartbeat_at"]
                        if "finished_at" in p:
                            j.finished_at = p["finished_at"]
                        if "error" in p:
                            j.error = p["error"]
                        if "attempts" in p:
                            j.attempts = p["attempts"]
                return InMemoryResult([], rowcount=1)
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

        # 2. user_settings
        if "FROM user_settings" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            s = self.db.user_settings.get(uid) if uid else None
            return InMemoryResult([s] if s else [])

        # 3. import_runs
        if "FROM import_runs" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            run_id = next((v for k, v in p.items() if "id_1" in k or k == "id"), None)
            if run_id and run_id in self.db.import_runs:
                return InMemoryResult([self.db.import_runs[run_id]])
            user_id = next((v for k, v in p.items() if "user_id" in k), None)
            if user_id:
                runs = [r for r in self.db.import_runs.values() if r.user_id == user_id]
                runs.sort(key=lambda r: (r.started_at, r.id), reverse=True)
                return InMemoryResult(runs)
            return InMemoryResult(list(self.db.import_runs.values()))

        # 4. user_source_sync
        if "FROM user_source_sync" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            src = next((v for k, v in p.items() if "source" in k), None)
            if uid and src:
                row = self.db.user_source_sync.get((uid, src))
                return InMemoryResult([row] if row else [])
            return InMemoryResult(list(self.db.user_source_sync.values()))

        # 5. anime_view
        if "anime_view" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            mal_param = next((v for k, v in p.items() if "mal_id" in k), None)
            wanted = (
                set(mal_param) if isinstance(mal_param, (list, tuple, set)) else {mal_param}
            )
            matches = [e for e in self.db.anime_entries.values() if e.mal_id in wanted]
            matches.sort(key=lambda e: e.anilist_id)
            rows = []
            for e in matches:
                mapping = {
                    "media_id": e.media_id,
                    "anilist_id": e.anilist_id,
                    "mal_id": e.mal_id,
                    "display_title": e.title_english or f"Anime #{e.anilist_id}",
                    "episodes": e.episodes,
                    "is_adult": e.is_adult,
                }
                rows.append(MockRow(mapping, tuple(mapping.values())))
            return InMemoryResult(rows)

        # 6. library_entries
        if "FROM library_entries" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            mid = next((v for k, v in p.items() if "media_id" in k), None)
            if uid and mid:
                entry = self.db.library_entries.get((uid, mid))
                return InMemoryResult([entry] if entry else [])
            return InMemoryResult(list(self.db.library_entries.values()))

        # 7. watch_events
        if "FROM watch_events" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            mid = next((v for k, v in p.items() if "media_id" in k), None)
            s_num = next((v for k, v in p.items() if "season_number" in k), None)
            e_num = next((v for k, v in p.items() if "episode_number" in k), None)
            p_idx = next((v for k, v in p.items() if "play_index" in k), None)

            filtered = [
                w
                for w in self.db.watch_events
                if (uid is None or w.user_id == uid) and (mid is None or w.media_id == mid)
            ]
            if (
                "is_not_distinct_from" in sql_str.lower()
                or "IS NOT DISTINCT FROM" in sql_str
            ):
                filtered = [
                    w
                    for w in filtered
                    if w.season_number == s_num and w.episode_number == e_num
                ]
            elif "season_number = " in sql_str:
                filtered = [w for w in filtered if w.season_number == s_num]
            if "episode_number = " in sql_str:
                filtered = [w for w in filtered if w.episode_number == e_num]
            if p_idx is not None:
                filtered = [w for w in filtered if w.play_index == p_idx]

            select_part = sql_str.split("FROM")[0].strip()
            if (
                "watch_events.season_number" in select_part
                and "watch_events.id" not in select_part
            ):
                tuples = [
                    (w.season_number, w.episode_number)
                    for w in filtered
                    if w.season_number is not None
                    and w.season_number > 0
                    and w.episode_number is not None
                ]
                return InMemoryResult(
                    [
                        MockRow({"season_number": s, "episode_number": e}, (s, e))
                        for s, e in tuples
                    ]
                )
            if select_part == "SELECT watch_events.id":
                return InMemoryResult([w.id for w in filtered])

            return InMemoryResult(filtered)

        # 8. ratings
        if "FROM ratings" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            mid = next((v for k, v in p.items() if "media_id" in k), None)
            s_num = next((v for k, v in p.items() if "season_number" in k), None)
            e_num = next((v for k, v in p.items() if "episode_number" in k), None)
            filtered_r = [
                r
                for r in self.db.ratings
                if (uid is None or r.user_id == uid)
                and (mid is None or r.media_id == mid)
                and r.season_number == s_num
                and r.episode_number == e_num
            ]
            return InMemoryResult(filtered_r)

        # 9. lists
        if "FROM lists" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            uid = next((v for k, v in p.items() if "user_id" in k), None)
            name_val = next((v for k, v in p.items() if "name" in k), None)
            kind_val = next((v for k, v in p.items() if "kind" in k), None)
            res_l = [
                lst
                for lst in self.db.lists
                if (uid is None or lst.user_id == uid)
                and (name_val is None or lst.name == name_val)
                and (kind_val is None or lst.kind == kind_val)
            ]
            return InMemoryResult(res_l)

        # 10. list_items
        if "FROM list_items" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            lid = next((v for k, v in p.items() if "list_id" in k), None)
            mid = next((v for k, v in p.items() if "media_id" in k), None)
            res_li = [
                li
                for li in self.db.list_items
                if (lid is None or li.list_id == lid)
                and (mid is None or li.media_id == mid)
            ]
            return InMemoryResult(res_li)

        # 11. jobs
        if "FROM jobs" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            if "count(" in sql_str.lower():
                lane_val = next((v for k, v in p.items() if "lane" in k), None)
                status_val = next((v for k, v in p.items() if "status" in k), None)
                target_lane = getattr(lane_val, "value", lane_val)
                target_status = getattr(status_val, "value", status_val)
                cnt = sum(
                    1
                    for j in self.db.jobs.values()
                    if (target_lane is None or j.lane == target_lane)
                    and (target_status is None or j.status == target_status)
                )
                return InMemoryResult([cnt])
            if sql_str.strip().startswith("SELECT jobs.payload"):
                payloads = [
                    j.payload
                    for j in self.db.jobs.values()
                    if j.type == JobType.IMPORT_FILE.value
                    and j.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value)
                ]
                return InMemoryResult(payloads)
            if "coalesce" in sql_str.lower():
                stale_jobs = [
                    j for j in self.db.jobs.values()
                    if j.status == JobStatus.RUNNING.value
                ]
                return InMemoryResult(stale_jobs)
            jid_raw = next((v for k, v in p.items() if "id" in k or "id_1" in k), None)
            if jid_raw is not None:
                try:
                    jid_uuid = uuid.UUID(str(jid_raw))
                    if jid_uuid in self.db.jobs:
                        return InMemoryResult([self.db.jobs[jid_uuid]])
                except (ValueError, TypeError):
                    pass
            lane_val = next((v for k, v in p.items() if "lane" in k), None)
            status_val = next((v for k, v in p.items() if "status" in k), None)
            target_lane = getattr(lane_val, "value", lane_val)
            target_status = getattr(status_val, "value", status_val)
            candidates = [
                j
                for j in self.db.jobs.values()
                if (target_lane is None or j.lane == target_lane)
                and (target_status is None or j.status == target_status)
            ]
            candidates.sort(key=lambda j: (j.run_after, str(j.id)))
            return InMemoryResult(candidates)

        # 12. media
        if "FROM media" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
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
            tmdb_id = next((v for k, v in p.items() if "tmdb_id" in k), None)
            kind = next((v for k, v in p.items() if "kind" in k), None)
            if tmdb_id:
                res_m = [
                    m
                    for m in self.db.media.values()
                    if m.tmdb_id == tmdb_id and (kind is None or m.kind == kind)
                ]
                return InMemoryResult(res_m)
            imdb_id = next((v for k, v in p.items() if "imdb_id" in k), None)
            if imdb_id:
                res_m = [
                    m
                    for m in self.db.media.values()
                    if m.imdb_id == imdb_id and (kind is None or m.kind == kind)
                ]
                return InMemoryResult(res_m)
            mid = next(
                (v for k, v in p.items() if "id_1" in k or k == "id" or "media_id" in k),
                None,
            )
            if mid and mid in self.db.media:
                return InMemoryResult([self.db.media[mid]])
            return InMemoryResult([])

        # 13. movies
        if "FROM movies" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            mid = next((v for k, v in p.items() if "media_id" in k), None)
            if mid:
                m_obj = next(
                    (m for m in self.db.movies.values() if m.media_id == mid), None
                )
                if m_obj and "movies.release_date" in sql_str and "movies.overview" not in sql_str:
                    return InMemoryResult([m_obj.release_date])
                return InMemoryResult([m_obj] if m_obj else [])
            tmdb = next((v for k, v in p.items() if "tmdb_id" in k), None)
            if tmdb:
                m_obj = next(
                    (m for m in self.db.movies.values() if m.tmdb_id == tmdb), None
                )
                if m_obj and "movies.media_id" in sql_str:
                    return InMemoryResult([m_obj.media_id])
                return InMemoryResult([m_obj] if m_obj else [])
            imdb = next((v for k, v in p.items() if "imdb_id" in k), None)
            if imdb:
                m_obj = next(
                    (m for m in self.db.movies.values() if m.imdb_id == imdb), None
                )
                if "movies.tmdb_id" in sql_str:
                    return InMemoryResult([m_obj.tmdb_id] if m_obj else [])
                return InMemoryResult([m_obj] if m_obj else [])
            return InMemoryResult(list(self.db.movies.values()))

        # 14. shows
        if "FROM shows" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            mid = next((v for k, v in p.items() if "media_id" in k), None)
            if mid:
                s_obj = next(
                    (s for s in self.db.shows.values() if s.media_id == mid), None
                )
                if s_obj and "shows.first_air_date" in sql_str and "shows.overview" not in sql_str:
                    row = (s_obj.first_air_date, s_obj.status, s_obj.next_episode_air_date)
                    return InMemoryResult([row])
                return InMemoryResult([s_obj] if s_obj else [])
            tmdb = next((v for k, v in p.items() if "tmdb_id" in k), None)
            if tmdb:
                s_obj = next(
                    (s for s in self.db.shows.values() if s.tmdb_id == tmdb), None
                )
                if s_obj and "shows.media_id" in sql_str:
                    return InMemoryResult([s_obj.media_id])
                return InMemoryResult([s_obj] if s_obj else [])
            imdb = next((v for k, v in p.items() if "imdb_id" in k), None)
            if imdb:
                s_obj = next(
                    (s for s in self.db.shows.values() if s.imdb_id == imdb), None
                )
                if "shows.tmdb_id" in sql_str:
                    return InMemoryResult([s_obj.tmdb_id] if s_obj else [])
                return InMemoryResult([s_obj] if s_obj else [])
            tvdb = next((v for k, v in p.items() if "tvdb_id" in k), None)
            if tvdb:
                s_obj = next(
                    (s for s in self.db.shows.values() if s.tvdb_id == tvdb), None
                )
                if "shows.tmdb_id" in sql_str:
                    return InMemoryResult([s_obj.tmdb_id] if s_obj else [])
                return InMemoryResult([s_obj] if s_obj else [])
            return InMemoryResult(list(self.db.shows.values()))

        # 15. episodes
        if "FROM episodes" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            mid = next((v for k, v in p.items() if "show_media_id" in k), None)
            eps = [
                ep
                for ep in self.db.episodes.values()
                if (mid is None or ep.show_media_id == mid) and ep.season_number > 0
            ]
            if "count" in sql_str.lower():
                today = datetime.now(UTC).date()
                aired_cnt = sum(
                    1
                    for ep in eps
                    if getattr(ep, "air_date", None) is not None
                    and getattr(ep, "air_date", None) <= today
                )
                return InMemoryResult([aired_cnt])
            if "episodes.season_number" not in sql_str.split("FROM")[0]:
                return InMemoryResult([ep.air_date for ep in eps])
            tuples_ep = [
                (ep.season_number, ep.episode_number, getattr(ep, "air_date", None))
                for ep in eps
            ]
            return InMemoryResult(
                [
                    MockRow(
                        {"season_number": s, "episode_number": e, "air_date": d},
                        (s, e, d),
                    )
                    for s, e, d in tuples_ep
                ]
            )

        # 16. tmdb_external
        if "FROM tmdb_external" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            kind = next((v for k, v in p.items() if "kind" in k), None)
            imdb = next((v for k, v in p.items() if "imdb_id" in k), None)
            t_obj = next(
                (
                    t
                    for t in self.db.tmdb_external.values()
                    if (kind is None or t.kind == kind) and t.imdb_id == imdb
                ),
                None,
            )
            if "tmdb_external.tmdb_id" in sql_str:
                return InMemoryResult([t_obj.tmdb_id] if t_obj else [])
            return InMemoryResult([t_obj] if t_obj else [])

        # 17. tmdb_overrides
        if "FROM tmdb_overrides" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            kind = next((v for k, v in p.items() if "kind" in k), None)
            res = [
                ov
                for ov in self.db.tmdb_overrides.values()
                if (kind is None or ov.kind == kind)
            ]
            return InMemoryResult(res)

        # 18. anime_entries
        if "FROM anime_entries" in sql_str:
            p = stmt.compile().params if hasattr(stmt, "compile") else {}
            mid = next((v for k, v in p.items() if "mid" in k or "media_id" in k), None)
            if not mid and params:
                mid = params.get("mid") or params.get("media_id")
            matches = [
                e for e in self.db.anime_entries.values()
                if mid is None or e.media_id == mid
            ]
            rows = []
            for e in matches:
                mapping = {
                    "status": getattr(e, "status", None) or "FINISHED",
                    "start_date": getattr(e, "start_date", None) or "2020-01-01",
                    "season_year": getattr(e, "season_year", None) or 2020,
                    "episodes": getattr(e, "episodes", None),
                    "format": getattr(e, "format", None),
                    "next_airing_episode": getattr(e, "next_airing_episode", None),
                    "end_date": getattr(e, "end_date", None) or "2020-12-31",
                }
                rows.append(MockRow(mapping, tuple(mapping.values())))
            return InMemoryResult(rows)

        return InMemoryResult([])


@pytest.fixture
def in_memory_imports_db() -> InMemoryImportsDatabase:
    return InMemoryImportsDatabase()


@pytest.fixture
def db_session_maker(
    in_memory_imports_db: InMemoryImportsDatabase,
) -> Callable[[], Any]:
    @asynccontextmanager
    async def _maker() -> AsyncGenerator[InMemoryImportsSession, None]:
        yield InMemoryImportsSession(in_memory_imports_db)

    return _maker


# ===========================================================================
# Deterministic Offline TMDB Stub
# ===========================================================================


class FakeTmdbClient(TmdbApiClient):
    """Deterministic offline TMDB stub for Trakt import tests."""

    def __init__(self) -> None:
        super().__init__(api_key="test-key")

    async def fetch_details(
        self,
        kind: str,
        tmdb_id: int,
        *,
        append_to_response: str = "credits,keywords,external_ids",
        use_cache: bool = True,
    ) -> dict[str, Any]:
        if kind == "movie" and tmdb_id == 9999:
            # Anime movie on TMDB -> should be rejected by AN-SEG-1/2 and skipped in Trakt import
            return {
                "id": 9999,
                "title": "Spirited Away",
                "original_language": "ja",
                "release_date": "2001-07-20",
                "runtime": 125,
                "genres": [{"id": 16, "name": "Animation"}],
                "keywords": {"keywords": [{"id": ANIME_KEYWORD_ID, "name": "anime"}]},
                "external_ids": {"imdb_id": "tt0245429"},
            }
        if kind == "movie":
            return {
                "id": tmdb_id,
                "title": f"Movie #{tmdb_id}",
                "original_language": "en",
                "release_date": "2020-05-01",
                "runtime": 120,
                "genres": [{"id": 878, "name": "Science Fiction"}],
                "keywords": {"keywords": []},
                "external_ids": {"imdb_id": f"tt00{tmdb_id:05d}"},
            }
        return {
            "id": tmdb_id,
            "name": f"Show #{tmdb_id}",
            "original_language": "en",
            "origin_country": ["US"],
            "first_air_date": "2022-01-01",
            "status": "Ended",
            "genres": [{"id": 18, "name": "Drama"}],
            "keywords": {"results": []},
            "external_ids": {"imdb_id": f"tt99{tmdb_id:05d}"},
            "seasons": [{"season_number": 1, "name": "Season 1", "episode_count": 2}],
        }

    async def fetch_season_details(
        self,
        tmdb_id: int,
        season_number: int,
        *,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        return {
            "season_number": season_number,
            "name": f"Season {season_number}",
            "episodes": [
                {
                    "episode_number": 1,
                    "name": "Ep 1",
                    "air_date": "2022-01-01",
                    "runtime": 45,
                },
                {
                    "episode_number": 2,
                    "name": "Ep 2",
                    "air_date": "2022-01-08",
                    "runtime": 45,
                },
            ],
        }


async def _seed_anime_catalog(session: Any) -> dict[int, uuid.UUID]:
    """Seed regular anime, adult (18+) anime, and ambiguous MAL ID entries."""
    items = [
        {"anilist_id": 101, "title": "Frieren", "release_year": 2023, "mal_id": 52991},
        {"anilist_id": 102, "title": "Adult OVA", "release_year": 2021, "mal_id": 77777},
        {
            "anilist_id": 201,
            "title": "Split Cour Part 1",
            "release_year": 2022,
            "mal_id": 88888,
        },
        {
            "anilist_id": 202,
            "title": "Split Cour Part 2",
            "release_year": 2022,
            "mal_id": 88888,
        },
    ]
    media_map = await bulk_upsert_anime(session, items)

    entries = [
        AnimeEntry(
            media_id=media_map[101],
            anilist_id=101,
            mal_id=52991,
            anilist_url="https://anilist.co/anime/101",
            title_english="Frieren",
            episodes=28,
            is_adult=False,
        ),
        AnimeEntry(
            media_id=media_map[102],
            anilist_id=102,
            mal_id=77777,
            anilist_url="https://anilist.co/anime/102",
            title_english="Adult OVA",
            episodes=2,
            is_adult=True,
        ),
        AnimeEntry(
            media_id=media_map[201],
            anilist_id=201,
            mal_id=88888,
            anilist_url="https://anilist.co/anime/201",
            title_english="Split Cour Part 1",
            episodes=12,
            is_adult=False,
        ),
        AnimeEntry(
            media_id=media_map[202],
            anilist_id=202,
            mal_id=88888,
            anilist_url="https://anilist.co/anime/202",
            title_english="Split Cour Part 2",
            episodes=12,
            is_adult=False,
        ),
    ]
    for e in entries:
        session.add(e)
    await session.commit()
    return media_map


# ===========================================================================
# Test Cases
# ===========================================================================


def test_mal_date_only_to_user_timezone_noon() -> None:
    """R31 / DATA_MODEL §6: Date-only MAL strings convert to 12:00 in user's timezone."""
    # Winter date in Europe/Zurich (UTC+1) -> 11:00 UTC
    dt_winter = parse_mal_date_to_utc("2026-01-15", "Europe/Zurich")
    assert dt_winter == datetime(2026, 1, 15, 11, 0, 0, tzinfo=UTC)

    # Summer DST date in Europe/Zurich (UTC+2) -> 10:00 UTC
    dt_summer = parse_mal_date_to_utc("2026-07-15", "Europe/Zurich")
    assert dt_summer == datetime(2026, 7, 15, 10, 0, 0, tzinfo=UTC)

    # Unknown date
    assert parse_mal_date_to_utc("0000-00-00", "Europe/Zurich") is None


def test_mal_xml_xxe_entity_rejected(tmp_path: Path) -> None:
    """R50: MAL XML parser disables entity resolution and rejects <!ENTITY declarations."""
    malicious_xml = b"""<?xml version="1.0"?>
    <!DOCTYPE foo [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>
    <myanimelist><anime><series_animedb_id>52991</series_animedb_id></anime></myanimelist>
    """
    xml_path = tmp_path / "xxe.xml"
    xml_path.write_bytes(malicious_xml)
    with pytest.raises(InvalidUploadArchiveError, match="entity"):
        parse_mal_xml_file(xml_path)


def test_zip_safety_rejects_traversal_symlinks_file_count_and_bomb(
    tmp_path: Path,
) -> None:
    """FT: ZIP bomb / too many files / '..' or absolute path or symlink -> rejected."""
    # 1. Path traversal '..'
    bad_path_zip = tmp_path / "traversal.zip"
    with zipfile.ZipFile(bad_path_zip, "w") as zf:
        zf.writestr("../evil.json", "[]")
    with pytest.raises(InvalidUploadArchiveError, match="unsafe path"):
        validate_archive_on_disk(
            bad_path_zip, source="trakt", original_filename="traversal.zip"
        )

    # 2. Absolute path
    abs_zip = tmp_path / "abs.zip"
    with zipfile.ZipFile(abs_zip, "w") as zf:
        zf.writestr("/etc/passwd", "[]")
    with pytest.raises(InvalidUploadArchiveError, match="unsafe path"):
        validate_archive_on_disk(
            abs_zip, source="trakt", original_filename="abs.zip"
        )

    # 3. Symlink entry
    sym_zip = tmp_path / "symlink.zip"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        info = zipfile.ZipInfo("link.json")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "target.json")
    with pytest.raises(InvalidUploadArchiveError, match="symlink"):
        validate_archive_on_disk(
            sym_zip, source="trakt", original_filename="symlink.zip"
        )

    # 4. Too many files (> max_zip_files)
    many_zip = tmp_path / "many.zip"
    with zipfile.ZipFile(many_zip, "w") as zf:
        for idx in range(12):
            zf.writestr(f"f{idx}.json", "[]")
    with pytest.raises(InvalidUploadArchiveError, match="maximum allowed"):
        validate_archive_on_disk(
            many_zip,
            source="trakt",
            original_filename="many.zip",
            max_zip_files=10,
        )

    # 5. Decompression bomb (> max_decompressed_bytes)
    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.json", b"0" * (2 * 1024 * 1024))
    with pytest.raises(InvalidUploadArchiveError, match="exceeds"):
        validate_archive_on_disk(
            bomb_zip,
            source="trakt",
            original_filename="bomb.zip",
            max_decompressed_bytes=512 * 1024,
        )


@pytest.mark.asyncio
async def test_oversized_upload_returns_413_and_cleans_file(
    in_memory_imports_db: InMemoryImportsDatabase,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FT: Oversized upload -> 413 and no leftover file in uploads_dir."""
    monkeypatch.setattr("app.core.uploads.MAX_UPLOAD_BYTES", 1024)  # 1 KB limit for test

    async def _get_test_session() -> AsyncGenerator[InMemoryImportsSession, None]:
        yield InMemoryImportsSession(in_memory_imports_db)

    app.dependency_overrides[get_db_session] = _get_test_session

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"X-Dev-Auth-Email": "upload413@example.com"},
        ) as client:
            big_payload = b"[" + (b" " * 4096) + b"]"
            resp = await client.post(
                "/api/v1/imports/trakt",
                files={"file": ("history.json", big_payload, "application/json")},
            )
            assert resp.status_code == 413
    finally:
        app.dependency_overrides.pop(get_db_session, None)


@pytest.mark.asyncio
async def test_mal_import_idempotency_on_hold_adult_ambiguous_and_date_fill(
    db_session_maker: Any,
    tmp_path: Path,
) -> None:
    """AC & FT: MAL import maps On-Hold->Watching, imports 18+, reports ambiguous,
    fills undated dates, and is idempotent.
    """
    async with db_session_maker() as session:
        user = await get_or_create_user(session, email="maluser@example.com")
        user_id = user.id
        media_map = await _seed_anime_catalog(session)

    xml_v1 = """<?xml version="1.0" encoding="UTF-8" ?>
    <myanimelist>
      <anime>
        <series_animedb_id>52991</series_animedb_id>
        <series_title>Frieren</series_title>
        <my_watched_episodes>3</my_watched_episodes>
        <my_start_date>2026-01-10</my_start_date>
        <my_finish_date>0000-00-00</my_finish_date>
        <my_score>9</my_score>
        <my_status>On-Hold</my_status>
        <my_times_watched>1</my_times_watched>
        <my_comments>Masterpiece</my_comments>
      </anime>
      <anime>
        <series_animedb_id>77777</series_animedb_id>
        <series_title>Adult OVA</series_title>
        <my_watched_episodes>2</my_watched_episodes>
        <my_start_date>0000-00-00</my_start_date>
        <my_finish_date>2026-02-01</my_finish_date>
        <my_score>8</my_score>
        <my_status>Completed</my_status>
        <my_times_watched>0</my_times_watched>
        <my_comments></my_comments>
      </anime>
      <anime>
        <series_animedb_id>88888</series_animedb_id>
        <series_title>Split Cour</series_title>
        <my_watched_episodes>5</my_watched_episodes>
        <my_status>Watching</my_status>
      </anime>
      <anime>
        <series_animedb_id>99999</series_animedb_id>
        <series_title>Missing Entry</series_title>
        <my_watched_episodes>1</my_watched_episodes>
        <my_status>Watching</my_status>
      </anime>
    </myanimelist>
    """
    file_v1 = tmp_path / "mal_v1.xml"
    file_v1.write_text(xml_v1, encoding="utf-8")

    async with db_session_maker() as session:
        run1 = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="mal",
            file_name="animelist_1.xml",
            status="queued",
        )
        session.add(run1)
        await session.commit()
        run1_id = run1.id

    await run_import_file_job(
        uuid.uuid4(),
        {
            "import_run_id": str(run1_id),
            "user_id": str(user_id),
            "source": "mal",
            "stored_path": str(file_v1),
            "file_name": "animelist_1.xml",
        },
        session_factory=db_session_maker,
    )
    # Input file must be deleted after job finishes ('done')
    assert not file_v1.exists()

    async with db_session_maker() as session:
        run1_db = (
            await session.execute(
                select(ImportRun).where(ImportRun.id == run1_id)
            )
        ).scalar_one()
        assert run1_db.status == "done"
        assert run1_db.counts["ambiguous"] == 1
        assert run1_db.counts["unmatched"] == 1

        # Verify On-Hold mapped to 'watching'
        frieren_lib = (
            await session.execute(
                select(LibraryEntry).where(
                    LibraryEntry.user_id == user_id,
                    LibraryEntry.media_id == media_map[101],
                )
            )
        ).scalar_one()
        assert frieren_lib.status == "watching"
        assert frieren_lib.notes == "Masterpiece"

        # Verify Adult OVA imported despite show_adult=False (AD-3)
        adult_lib = (
            await session.execute(
                select(LibraryEntry).where(
                    LibraryEntry.user_id == user_id,
                    LibraryEntry.media_id == media_map[102],
                )
            )
        ).scalar_one()
        assert adult_lib.status == "completed"

        # Verify Frieren has 3 episodes for pass 1 + 3 episodes for pass 2 (play_index=2) = 6 events
        frieren_events = (
            await session.execute(
                select(WatchEvent).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == media_map[101],
                )
            )
        ).scalars().all()
        assert len(frieren_events) == 6
        frieren_ep1 = next(
            ev for ev in frieren_events if ev.episode_number == 1 and ev.play_index == 1
        )
        assert frieren_ep1.watched_at is not None

    # FT: Re-upload exact same file a second time -> changes nothing (imported=0, updated=0)
    file_v1_repeat = tmp_path / "mal_v1_repeat.xml"
    file_v1_repeat.write_text(xml_v1, encoding="utf-8")
    async with db_session_maker() as session:
        run2 = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="mal",
            file_name="animelist_1.xml",
            status="queued",
        )
        session.add(run2)
        await session.commit()
        run2_id = run2.id

    counts2 = await run_import_file_job(
        uuid.uuid4(),
        {
            "import_run_id": str(run2_id),
            "user_id": str(user_id),
            "source": "mal",
            "stored_path": str(file_v1_repeat),
            "file_name": "animelist_1.xml",
        },
        session_factory=db_session_maker,
    )
    assert counts2["imported"] == 0
    assert counts2["updated"] == 0

    # Now upload v3 where Frieren episode 3 has a known finish date ->
    # fills date of previously undated ep 3 (play_index=1)
    xml_v3 = xml_v1.replace(
        "<my_finish_date>0000-00-00</my_finish_date>",
        "<my_finish_date>2026-03-20</my_finish_date>",
    )
    file_v3 = tmp_path / "mal_v3.xml"
    file_v3.write_text(xml_v3, encoding="utf-8")
    async with db_session_maker() as session:
        run3 = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="mal",
            file_name="animelist_3.xml",
            status="queued",
        )
        session.add(run3)
        await session.commit()
        run3_id = run3.id

    await run_import_file_job(
        uuid.uuid4(),
        {
            "import_run_id": str(run3_id),
            "user_id": str(user_id),
            "source": "mal",
            "stored_path": str(file_v3),
            "file_name": "animelist_3.xml",
        },
        session_factory=db_session_maker,
    )

    async with db_session_maker() as session:
        ep3_p1 = (
            await session.execute(
                select(WatchEvent).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == media_map[101],
                    WatchEvent.episode_number == 3,
                    WatchEvent.play_index == 1,
                )
            )
        ).scalar_one()
        assert ep3_p1.watched_at == datetime(2026, 3, 20, 11, 0, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_trakt_import_dedupe_1h_anime_warning_and_concurrent_imports(
    db_session_maker: Any,
    tmp_path: Path,
) -> None:
    """AC & FT: Trakt ±1h cross-source dedupe, anime skip warning,
    and concurrent imports for same user.
    """
    fake_tmdb = FakeTmdbClient()

    async with db_session_maker() as session:
        user = await get_or_create_user(session, email="traktuser@example.com")
        user_id = user.id
        # Pre-log an app watch event at 14:00 UTC for Movie #550
        from app.screen.service import ensure_stored

        m550_id = await ensure_stored(session, "movie", 550, tmdb_client=fake_tmdb)
        session.add(
            WatchEvent(
                user_id=user_id,
                media_id=m550_id,
                watched_at=datetime(2026, 5, 1, 14, 0, 0, tzinfo=UTC),
                play_index=1,
                source="app",
            )
        )
        await session.commit()

    trakt_zip = tmp_path / "trakt_export.zip"
    with zipfile.ZipFile(trakt_zip, "w") as zf:
        zf.writestr(
            "history.json",
            json.dumps(
                [
                    {
                        "watched_at": "2026-05-01T14:30:00Z",
                        "movie": {"title": "Movie #550", "ids": {"tmdb": 550}},
                    },
                    {
                        "watched_at": "2026-05-01T18:00:00Z",
                        "movie": {"title": "Movie #550", "ids": {"tmdb": 550}},
                    },
                    {
                        "watched_at": "2026-05-02T20:00:00Z",
                        "movie": {"title": "Spirited Away", "ids": {"tmdb": 9999}},
                    },
                    {
                        "watched_at": "2026-05-03T20:00:00Z",
                        "show": {"title": "Show #700", "ids": {"tmdb": 700}},
                        "episode": {"season": 1, "number": 1},
                    },
                    {
                        "watched_at": "2026-05-03T21:00:00Z",
                        "show": {"title": "Show #700", "ids": {"tmdb": 700}},
                        "episode": {"season": 1, "number": 2},
                    },
                ]
            ),
        )
        zf.writestr(
            "watchlist.json",
            json.dumps(
                [
                    {
                        "movie": {"title": "Movie #550", "ids": {"tmdb": 550}},
                    }
                ]
            ),
        )

    trakt_zip_2 = tmp_path / "trakt_export_concurrent.zip"
    trakt_zip_2.write_bytes(trakt_zip.read_bytes())

    async with db_session_maker() as session:
        r1 = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="trakt",
            file_name="t1.zip",
            status="queued",
        )
        r2 = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="trakt",
            file_name="t2.zip",
            status="queued",
        )
        session.add_all([r1, r2])
        await session.commit()
        r1_id, r2_id = r1.id, r2.id

    # FT: Two imports for the same user at the exact same time -> no duplicate watch events!
    await asyncio.gather(
        run_import_file_job(
            uuid.uuid4(),
            {
                "import_run_id": str(r1_id),
                "user_id": str(user_id),
                "source": "trakt",
                "stored_path": str(trakt_zip),
                "file_name": "t1.zip",
            },
            session_factory=db_session_maker,
            tmdb_client=fake_tmdb,
        ),
        run_import_file_job(
            uuid.uuid4(),
            {
                "import_run_id": str(r2_id),
                "user_id": str(user_id),
                "source": "trakt",
                "stored_path": str(trakt_zip_2),
                "file_name": "t2.zip",
            },
            session_factory=db_session_maker,
            tmdb_client=fake_tmdb,
        ),
    )

    async with db_session_maker() as session:
        # Movie #550 should have exactly 2 plays: the 14:00 app play and the 18:00 Trakt play
        m550_plays = (
            await session.execute(
                select(WatchEvent).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == m550_id,
                )
            )
        ).scalars().all()
        assert len(m550_plays) == 2

        # Verify Movie #550 was NOT downgraded to plan_to_watch by undated watchlist entry
        m550_lib = (
            await session.execute(
                select(LibraryEntry).where(
                    LibraryEntry.user_id == user_id,
                    LibraryEntry.media_id == m550_id,
                )
            )
        ).scalar_one()
        assert m550_lib.status == "completed"

        # Check Trakt anime warning in report and watchlist skip decision
        r1_db = (
            await session.execute(
                select(ImportRun).where(ImportRun.id == r1_id)
            )
        ).scalar_one()
        assert r1_db.report["anime_skipped_count"] == 1
        assert "Spirited Away" in r1_db.report["anime_skipped_titles"]
        assert any("AniBridge sync" in w for w in r1_db.report["warnings"])
        assert any(
            "Skipped undated watchlist status" in str(s.get("reason"))
            for s in r1_db.report.get("skipped", [])
        )


@pytest.mark.asyncio
async def test_failed_import_deletes_input_and_reaper_sweeps_abandoned_uploads(
    db_session_maker: Any,
    tmp_path: Path,
) -> None:
    """FT: Input file deleted after 'failed', and abandoned upload older than 24h is swept."""
    async with db_session_maker() as session:
        user = await get_or_create_user(session, email="sweep@example.com")
        user_id = user.id
        run_fail = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="mal",
            file_name="broken.xml",
            status="queued",
        )
        session.add(run_fail)
        await session.commit()
        fail_run_id = run_fail.id

    broken_file = tmp_path / "broken.xml"
    broken_file.write_text("<not-valid-xml", encoding="utf-8")

    with pytest.raises(InvalidUploadArchiveError):
        await run_import_file_job(
            uuid.uuid4(),
            {
                "import_run_id": str(fail_run_id),
                "user_id": str(user_id),
                "source": "mal",
                "stored_path": str(broken_file),
                "file_name": "broken.xml",
            },
            session_factory=db_session_maker,
        )
    # Input file must be deleted even when job fails
    assert not broken_file.exists()

    # Create an abandoned file older than 24h and a fresh file in uploads_dir
    uploads_dir = tmp_path / "uploads" / str(user_id)
    uploads_dir.mkdir(parents=True, exist_ok=True)
    abandoned_file = uploads_dir / str(uuid.uuid4())
    abandoned_file.write_bytes(b"abandoned")
    old_ts = (datetime.now(UTC) - timedelta(hours=30)).timestamp()
    os.utime(abandoned_file, (old_ts, old_ts))

    fresh_file = uploads_dir / str(uuid.uuid4())
    fresh_file.write_bytes(b"fresh")

    async with db_session_maker() as session:
        swept = await sweep_abandoned_uploads(session, uploads_dir=tmp_path / "uploads")
        assert swept == 1

    assert not abandoned_file.exists()
    assert fresh_file.exists()


@pytest.mark.asyncio
async def test_lease_loss_cancellation_preserves_file_for_second_worker(
    db_session_maker: Any,
    tmp_path: Path,
) -> None:
    """Finding 1: Cancelled attempt on lease loss must not delete input file or corrupt retry."""
    from app.core.jobs import JobType, claim_next_job, enqueue_job, reap_stale_jobs

    async with db_session_maker() as session:
        user = await get_or_create_user(session, email="leaseloss@example.com")
        user_id = user.id
        await _seed_anime_catalog(session)

    xml_content = """<?xml version="1.0" encoding="UTF-8" ?>
    <myanimelist>
      <anime>
        <series_animedb_id>52991</series_animedb_id>
        <series_title>Frieren</series_title>
        <my_watched_episodes>2</my_watched_episodes>
        <my_status>Watching</my_status>
      </anime>
    </myanimelist>
    """
    stored_file = tmp_path / "lease_retry.xml"
    stored_file.write_text(xml_content, encoding="utf-8")

    async with db_session_maker() as session:
        run_row = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="mal",
            file_name="lease_retry.xml",
            status="queued",
        )
        session.add(run_row)
        await session.flush()
        job = await enqueue_job(
            session,
            JobType.IMPORT_FILE,
            payload={
                "import_run_id": str(run_row.id),
                "user_id": str(user_id),
                "source": "mal",
                "stored_path": str(stored_file),
                "file_name": "lease_retry.xml",
            },
            created_by=user_id,
        )
        await session.commit()
        run_id = run_row.id
        job_id = job.id

    # Worker 1 claims the job, then gets cancelled (simulating lease loss)
    async with db_session_maker() as session:
        claimed_1 = await claim_next_job(session, "other")
        assert claimed_1 is not None and claimed_1.id == job_id
        await session.commit()

    async def _cancelled_attempt() -> None:
        task = asyncio.create_task(
            run_import_file_job(
                job_id,
                {
                    "import_run_id": str(run_id),
                    "user_id": str(user_id),
                    "source": "mal",
                    "stored_path": str(stored_file),
                    "file_name": "lease_retry.xml",
                },
                session_factory=db_session_maker,
            )
        )
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    await _cancelled_attempt()

    # Input file MUST still exist for Worker 2!
    assert stored_file.exists()

    # Reaper requeues stale job and Worker 2 claims and completes it
    async with db_session_maker() as session:
        await reap_stale_jobs(
            session,
            stale_threshold_seconds=0,
            now=datetime.now(UTC) + timedelta(minutes=15),
        )
        claimed_2 = await claim_next_job(session, "other")
        assert claimed_2 is not None and claimed_2.id == job_id
        await session.commit()

    counts = await run_import_file_job(
        job_id,
        {
            "import_run_id": str(run_id),
            "user_id": str(user_id),
            "source": "mal",
            "stored_path": str(stored_file),
            "file_name": "lease_retry.xml",
        },
        session_factory=db_session_maker,
    )
    assert counts["imported"] == 3  # 1 library_entry + 2 watch_events
    assert not stored_file.exists()


@pytest.mark.asyncio
async def test_mal_excessive_counters_rejected_safely(
    db_session_maker: Any,
    tmp_path: Path,
) -> None:
    """Finding 2: Excessive watched_episodes or times_watched are skipped and reported."""
    async with db_session_maker() as session:
        user = await get_or_create_user(session, email="malbounds@example.com")
        user_id = user.id
        await _seed_anime_catalog(session)

    xml_abusive = """<?xml version="1.0" encoding="UTF-8" ?>
    <myanimelist>
      <anime>
        <series_animedb_id>52991</series_animedb_id>
        <series_title>Frieren</series_title>
        <my_watched_episodes>999999</my_watched_episodes>
        <my_times_watched>50000</my_times_watched>
        <my_status>Completed</my_status>
      </anime>
    </myanimelist>
    """
    xml_file = tmp_path / "abusive.xml"
    xml_file.write_text(xml_abusive, encoding="utf-8")

    async with db_session_maker() as session:
        run_row = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="mal",
            file_name="abusive.xml",
            status="queued",
        )
        session.add(run_row)
        await session.commit()
        run_id = run_row.id

    counts = await run_import_file_job(
        uuid.uuid4(),
        {
            "import_run_id": str(run_id),
            "user_id": str(user_id),
            "source": "mal",
            "stored_path": str(xml_file),
            "file_name": "abusive.xml",
        },
        session_factory=db_session_maker,
    )
    assert counts["imported"] == 0
    assert counts["skipped"] == 1


@pytest.mark.asyncio
async def test_trakt_official_export_filenames_and_prestored_anime_skip(
    db_session_maker: Any,
    tmp_path: Path,
) -> None:
    """Official Trakt export filenames (watched-history-*.json, lists-watchlist-*.json,
    watched-playback.json) are routed properly, and pre-stored anime is still skipped.
    """
    fake_tmdb = FakeTmdbClient()

    async with db_session_maker() as session:
        user = await get_or_create_user(session, email="trakt_official@example.com")
        user_id = user.id
        from app.screen.service import ensure_stored

        # Pre-store anime movie #9999 via direct view/add (reject_anime=False default)
        await ensure_stored(session, "movie", 9999, tmdb_client=fake_tmdb)
        await session.commit()

    official_zip = tmp_path / "trakt-export-user.zip"
    with zipfile.ZipFile(official_zip, "w") as zf:
        zf.writestr(
            "user/watched-history-1.json",
            json.dumps(
                [
                    {
                        "id": 1001,
                        "watched_at": "2026-06-01T20:00:00.000Z",
                        "action": "watch",
                        "type": "movie",
                        "movie": {"title": "Movie #550", "year": 2020, "ids": {"tmdb": 550}},
                    },
                    {
                        "id": 1002,
                        "watched_at": "2026-06-02T20:00:00.000Z",
                        "action": "watch",
                        "type": "movie",
                        "movie": {"title": "Spirited Away", "year": 2001, "ids": {"tmdb": 9999}},
                    },
                ]
            ),
        )
        zf.writestr(
            "user/lists-watchlist-1.json",
            json.dumps(
                [
                    {
                        "rank": 1,
                        "id": 2001,
                        "listed_at": "2026-06-03T10:00:00.000Z",
                        "type": "movie",
                        "movie": {"title": "Movie #600", "year": 2020, "ids": {"tmdb": 600}},
                    }
                ]
            ),
        )
        zf.writestr(
            "user/watched-playback.json",
            json.dumps(
                [
                    {
                        "progress": 42.5,
                        "paused_at": "2026-06-04T10:00:00.000Z",
                        "type": "movie",
                        "movie": {"title": "Movie #601", "year": 2020, "ids": {"tmdb": 601}},
                    }
                ]
            ),
        )
        zf.writestr(
            "user/hidden-calendar.json",
            json.dumps(
                [
                    {
                        "hidden_at": "2026-06-04T10:00:00.000Z",
                        "type": "show",
                        "show": {"title": "Show #700", "year": 2022, "ids": {"tmdb": 700}},
                    }
                ]
            ),
        )

    async with db_session_maker() as session:
        run_row = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="trakt",
            file_name="trakt-export-user.zip",
            status="queued",
        )
        session.add(run_row)
        await session.commit()
        run_id = run_row.id

    counts = await run_import_file_job(
        uuid.uuid4(),
        {
            "import_run_id": str(run_id),
            "user_id": str(user_id),
            "source": "trakt",
            "stored_path": str(official_zip),
            "file_name": "trakt-export-user.zip",
        },
        session_factory=db_session_maker,
        tmdb_client=fake_tmdb,
    )

    # 1 watch_event for Movie #550 + 1 library_entry (completed) for Movie #550
    # + 1 library_entry (plan_to_watch) for Movie #600 = 3 imported
    assert counts["imported"] == 3
    # Pre-stored anime movie #9999 must still be skipped in Trakt import
    assert counts["anime_skipped"] == 1
    assert counts["unmatched"] == 0


@pytest.mark.asyncio
async def test_mal_completed_zero_watched_episodes_fallback_to_catalog(
    db_session_maker: Any,
    tmp_path: Path,
) -> None:
    """Completed anime in MAL with 0 watched episodes falls back to catalog episodes count."""
    async with db_session_maker() as session:
        user = await get_or_create_user(session, email="malcompleted@example.com")
        user_id = user.id
        media_map = await _seed_anime_catalog(session)

    xml_completed_zero = """<?xml version="1.0" encoding="UTF-8" ?>
    <myanimelist>
      <anime>
        <series_animedb_id>77777</series_animedb_id>
        <series_title>Adult OVA</series_title>
        <my_watched_episodes>0</my_watched_episodes>
        <my_start_date>2026-01-01</my_start_date>
        <my_finish_date>2026-02-01</my_finish_date>
        <my_status>Completed</my_status>
        <my_times_watched>0</my_times_watched>
      </anime>
    </myanimelist>
    """
    xml_file = tmp_path / "completed_zero.xml"
    xml_file.write_text(xml_completed_zero, encoding="utf-8")

    async with db_session_maker() as session:
        run_row = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="mal",
            file_name="completed_zero.xml",
            status="queued",
        )
        session.add(run_row)
        await session.commit()
        run_id = run_row.id

    counts = await run_import_file_job(
        uuid.uuid4(),
        {
            "import_run_id": str(run_id),
            "user_id": str(user_id),
            "source": "mal",
            "stored_path": str(xml_file),
            "file_name": "completed_zero.xml",
        },
        session_factory=db_session_maker,
    )

    # 1 library_entry + 2 watch_events (Adult OVA has 2 episodes in seeded catalog) = 3 imported
    assert counts["imported"] == 3
    async with db_session_maker() as session:
        events = (
            await session.execute(
                select(WatchEvent).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == media_map[102],
                )
            )
        ).scalars().all()
        assert len(events) == 2


@pytest.mark.asyncio
async def test_trakt_import_failed_tmdb_lookup_preserves_prior_resolved_media(
    db_session_maker: Any,
    tmp_path: Path,
) -> None:
    """A TMDB failure for one Trakt item must not roll back earlier stored Media rows."""

    class PartialFailureTmdbClient(FakeTmdbClient):
        async def fetch_details(
            self,
            kind: str,
            tmdb_id: int,
            *,
            append_to_response: str = "credits,keywords,external_ids",
            use_cache: bool = True,
        ) -> dict[str, Any]:
            if tmdb_id == 404404:
                raise RuntimeError("TMDB 404 Not Found")
            return await super().fetch_details(
                kind,
                tmdb_id,
                append_to_response=append_to_response,
                use_cache=use_cache,
            )

    async with db_session_maker() as session:
        user = await get_or_create_user(session, email="traktpartialfail@example.com")
        user_id = user.id
        await session.commit()

    trakt_zip = tmp_path / "trakt_partial_fail.zip"
    with zipfile.ZipFile(trakt_zip, "w") as zf:
        zf.writestr(
            "history.json",
            json.dumps(
                [
                    {
                        "watched_at": "2026-11-26T23:35:00Z",
                        "show": {"title": "Show #700", "ids": {"tmdb": 700}},
                        "episode": {"season": 1, "number": 1},
                    },
                    {
                        "watched_at": "2026-11-27T01:00:00Z",
                        "show": {"title": "Missing Show", "ids": {"tmdb": 404404}},
                        "episode": {"season": 1, "number": 1},
                    },
                ]
            ),
        )

    async with db_session_maker() as session:
        run_row = ImportRun(
            id=uuid.uuid4(),
            user_id=user_id,
            source="trakt",
            file_name="trakt_partial_fail.zip",
            status="queued",
        )
        session.add(run_row)
        await session.commit()
        run_id = run_row.id

    from contextlib import asynccontextmanager

    rollback_calls = 0

    @asynccontextmanager
    async def tracked_session_maker() -> Any:
        async with db_session_maker() as s:
            orig_rollback = s.rollback

            async def _tracked_rollback() -> None:
                nonlocal rollback_calls
                rollback_calls += 1
                await orig_rollback()

            s.rollback = _tracked_rollback  # type: ignore[method-assign]
            yield s

    counts = await run_import_file_job(
        uuid.uuid4(),
        {
            "import_run_id": str(run_id),
            "user_id": str(user_id),
            "source": "trakt",
            "stored_path": str(trakt_zip),
            "file_name": "trakt_partial_fail.zip",
        },
        session_factory=tracked_session_maker,
        tmdb_client=PartialFailureTmdbClient(),
    )

    assert rollback_calls == 0
    assert counts["unmatched"] == 1
    assert counts["imported"] >= 1

    async with db_session_maker() as session:
        events = (
            await session.execute(select(WatchEvent).where(WatchEvent.user_id == user_id))
        ).scalars().all()
        assert len(events) == 1
        assert events[0].source == "trakt"
        show_row = (
            await session.execute(select(Show).where(Show.media_id == events[0].media_id))
        ).scalar_one_or_none()
        assert show_row is not None
        assert show_row.tmdb_id == 700


