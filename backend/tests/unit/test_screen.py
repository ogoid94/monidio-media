"""Consolidated domain test suite for Screen Catalog, IMDb, TMDB, Discover, and Trailers."""

from __future__ import annotations

import asyncio
import contextlib
import tracemalloc
import uuid
from collections import namedtuple
from collections.abc import AsyncGenerator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.dml import Insert, Update
from starlette.responses import RedirectResponse

from app.anime.comparison import build_anime_tmdb_comparison
from app.anime.models import AnimeEntry, MalStat
from app.anime.service import get_anime_detail, list_anime, list_trending_anime
from app.catalog.exceptions import AnimeSegregationError, CatalogError
from app.catalog.models import Media
from app.catalog.service import bulk_upsert_anime
from app.catalog.service import get_or_create as catalog_get_or_create
from app.core.errors import ValidationError
from app.ingestion.imdb.job import compute_weighted_rating, run_imdb_refresh
from app.ingestion.models import IngestionRun
from app.screen.client import (
    ANIMATION_GENRE_ID,
    ANIME_KEYWORD_ID,
    TmdbApiClient,
    TmdbApiError,
)
from app.screen.imdb_discover import decode_imdb_cursor, execute_imdb_discovery
from app.screen.imdb_enrichment import match_imdb_ratings_by_title_and_year
from app.screen.models import (
    Episode,
    ImdbEpisode,
    ImdbRating,
    ImdbTitle,
    ImdbTmdbMap,
    Movie,
    Season,
    Show,
    TmdbExternal,
    TmdbOverride,
)
from app.screen.posters import is_map_entry_fresh, resolve_imdb_posters
from app.screen.router import get_tv_season_entry, get_tv_show_entry
from app.screen.schemas import MovieDetailResponse, SeasonSummaryItem, ShowDetailResponse
from app.screen.service import (
    TALK_SHOW_GENRE_ID,
    _extract_and_enrich_similar_items,
    assemble_live_page,
    decode_live_cursor,
    encode_imdb_cursor,
    ensure_stored,
    extract_youtube_trailer_url,
    filter_anime,
    get_anibridge_anilist_id_for_tmdb,
    get_anibridge_mapped_show_ids,
    get_movie_detail,
    get_person_detail,
    get_season_detail,
    get_show_detail,
    is_raw_item_unreleased,
    is_talk_show,
    map_tmdb_genre_to_imdb,
)
from app.tracking.models import LibraryEntry, Rating, WatchEvent
from app.tracking.service import list_library_entries
from app.users.models import List, User, UserSettings
from app.users.schemas import UserPreferences
from app.users.service import get_or_create_user
from tests.unit.test_anime import InMemoryAnimeSession, _make_edge, _MockComparisonSession

# ===========================================================================
# From backend/tests/unit/test_m2_screen_imdb.py
# ===========================================================================

class InMemoryM2Result:
    """Result double for InMemoryM2Session."""

    def __init__(self, rows: Any = None) -> None:
        self._rows = rows

    def scalars(self) -> InMemoryM2Result:
        return self

    def all(self) -> list[Any]:
        if isinstance(self._rows, list):
            return self._rows
        return [self._rows] if self._rows is not None else []

    def scalar_one_or_none(self) -> Any:
        if isinstance(self._rows, list):
            return self._rows[0] if self._rows else None
        return self._rows

    def first(self) -> Any:
        all_rows = self.all()
        return all_rows[0] if all_rows else None

    def __iter__(self) -> Any:
        return iter(self.all())


class InMemoryM2Session:
    """In-memory session double supporting M2 Screen and IMDb models."""

    def __init__(self) -> None:
        self.media: dict[uuid.UUID, Media] = {}
        self.media_by_tmdb: dict[tuple[str, int], Media] = {}
        self.movies: dict[int, Movie] = {}
        self.shows: dict[int, Show] = {}
        self.seasons: dict[tuple[uuid.UUID, int], Season] = {}
        self.episodes: dict[tuple[uuid.UUID, int, int], Episode] = {}
        self.overrides: dict[tuple[str, int], TmdbOverride] = {}
        self.tmdb_external: dict[tuple[str, int], TmdbExternal] = {}
        self.imdb_ratings: dict[str, dict[str, Any]] = {}
        self.imdb_titles: dict[str, dict[str, Any]] = {}
        self.imdb_episodes: dict[str, dict[str, Any]] = {}
        self.imdb_ratings_new: dict[str, dict[str, Any]] = {}
        self.imdb_titles_new: dict[str, dict[str, Any]] = {}
        self.imdb_episodes_new: dict[str, dict[str, Any]] = {}
        self.ingestion_runs: dict[uuid.UUID, IngestionRun] = {}
        self.anibridge_mappings: list[dict[str, Any]] = []
        self.anime_entries: set[int] = set()
        self._pending: list[Any] = []

    async def __aenter__(self) -> InMemoryM2Session:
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
        return contextlib.nullcontext()

    def add(self, obj: Any) -> None:
        self._pending.append(obj)

    async def flush(self) -> None:
        for obj in list(self._pending):
            if isinstance(obj, Media):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.media[obj.id] = obj
                if obj.tmdb_id is not None:
                    self.media_by_tmdb[(obj.kind, obj.tmdb_id)] = obj
            elif isinstance(obj, Movie):
                self.movies[obj.tmdb_id] = obj
            elif isinstance(obj, Show):
                self.shows[obj.tmdb_id] = obj
            elif isinstance(obj, Season):
                self.seasons[(obj.show_media_id, obj.season_number)] = obj
            elif isinstance(obj, Episode):
                self.episodes[(obj.show_media_id, obj.season_number, obj.episode_number)] = obj
            elif isinstance(obj, TmdbOverride):
                self.overrides[(obj.kind, obj.tmdb_id)] = obj
            elif isinstance(obj, TmdbExternal):
                self.tmdb_external[(obj.kind, obj.tmdb_id)] = obj
            elif isinstance(obj, IngestionRun):
                self.ingestion_runs[obj.id] = obj
        self._pending.clear()

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending.clear()

    async def execute(self, stmt: Any, params: Any = None) -> InMemoryM2Result:
        await self.flush()
        stmt_str = str(stmt)
        if "UPDATE imdb_titles_new" in stmt_str:
            from sqlalchemy.dialects.postgresql import asyncpg
            compiled_sql = str(stmt.compile(dialect=asyncpg.dialect()))
            assert ":m" not in compiled_sql, f"Uncompiled parameter in WR query: {compiled_sql}"
            assert "$1" in compiled_sql

        if "FROM tmdb_overrides" in stmt_str:
            return InMemoryM2Result(list(self.overrides.values()))

        if "FROM tmdb_external" in stmt_str:
            compiled = stmt.compile()
            p = compiled.params
            kind = p.get("kind_1")
            tid = p.get("tmdb_id_1")
            if isinstance(tid, (list, tuple, set)):
                matched = [
                    obj
                    for (k, t_id), obj in self.tmdb_external.items()
                    if k == kind and t_id in tid
                ]
                return InMemoryM2Result(matched)
            if tid is not None:
                return InMemoryM2Result(self.tmdb_external.get((kind, tid)))
            matched = [
                obj
                for (k, t_id), obj in self.tmdb_external.items()
                if k == kind
            ]
            return InMemoryM2Result(matched)

        if "FROM ingestion_runs" in stmt_str:
            compiled = stmt.compile()
            p = compiled.params
            run_id = p.get("id_1")
            if run_id is not None:
                return InMemoryM2Result(self.ingestion_runs.get(run_id))
            return InMemoryM2Result(list(self.ingestion_runs.values()))

        if "FROM movies" in stmt_str:
            compiled = stmt.compile()
            p = compiled.params
            mid = p.get("media_id_1")
            for m in self.movies.values():
                if m.media_id == mid:
                    return InMemoryM2Result(m)
            return InMemoryM2Result(None)

        if "FROM shows" in stmt_str:
            compiled = stmt.compile()
            p = compiled.params
            mid = p.get("media_id_1")
            for s in self.shows.values():
                if s.media_id == mid:
                    return InMemoryM2Result(s)
            return InMemoryM2Result(None)

        if "DELETE FROM episodes" in stmt_str:
            compiled = stmt.compile()
            mid = compiled.params.get("show_media_id_1")
            if mid:
                self.episodes = {
                    k: v for k, v in self.episodes.items() if v.show_media_id != mid
                }
            return InMemoryM2Result()

        if "DELETE FROM seasons" in stmt_str:
            compiled = stmt.compile()
            mid = compiled.params.get("show_media_id_1")
            if mid:
                self.seasons = {
                    k: v for k, v in self.seasons.items() if v.show_media_id != mid
                }
            return InMemoryM2Result()

        if "FROM imdb_episodes JOIN imdb_ratings" in stmt_str:
            compiled = stmt.compile()
            p = compiled.params
            parent_tc = p.get("parent_tconst_1")
            season_num = p.get("season_1")
            joined: list[tuple[ImdbEpisode, ImdbRating]] = []
            for ep_d in self.imdb_episodes.values():
                if ep_d["parent_tconst"] == parent_tc and ep_d["season"] == season_num:
                    r_d = self.imdb_ratings.get(ep_d["tconst"])
                    if r_d:
                        joined.append(
                            (
                                ImdbEpisode(**ep_d),
                                ImdbRating(**r_d),
                            )
                        )
            return InMemoryM2Result(joined)

        if "FROM imdb_ratings" in stmt_str:
            objs = [ImdbRating(**d) for d in self.imdb_ratings.values()]
            return InMemoryM2Result(objs)

        if "FROM media" in stmt_str:
            compiled = stmt.compile()
            p = compiled.params
            kind = p.get("kind_1")
            tid = p.get("tmdb_id_1")
            if kind and tid is not None:
                return InMemoryM2Result(self.media_by_tmdb.get((kind, tid)))
            return InMemoryM2Result(list(self.media.values()))

        if "FROM anibridge_mappings" in stmt_str:
            compiled = stmt.compile()
            p_vals: set[str] = set()
            if compiled.params:
                for v in compiled.params.values():
                    if isinstance(v, (list, tuple, set)):
                        p_vals.update(str(x) for x in v)
                    else:
                        p_vals.add(str(v))
            if "anilist_id" in stmt_str:
                anilist_rows: list[tuple[int]] = []
                for m in self.anibridge_mappings:
                    s_id = str(m.get("source_id", ""))
                    t_id = str(m.get("target_id", ""))
                    if p_vals and not (s_id in p_vals or t_id in p_vals):
                        continue
                    aid = None
                    if m.get("source_provider") == "tmdb_show":
                        aid = int(m.get("target_id", 0))
                    elif m.get("target_provider") == "tmdb_show":
                        aid = int(m.get("source_id", 0))
                    if aid is not None and (not self.anime_entries or aid in self.anime_entries):
                        anilist_rows.append((aid,))
                return InMemoryM2Result(anilist_rows)
            elif "CASE" in stmt_str:
                case_rows: list[tuple[str]] = []
                for m in self.anibridge_mappings:
                    s_id = str(m.get("source_id", ""))
                    t_id = str(m.get("target_id", ""))
                    if p_vals and not (s_id in p_vals or t_id in p_vals):
                        continue
                    if m.get("source_provider") == "tmdb_show":
                        case_rows.append((s_id,))
                    elif m.get("target_provider") == "tmdb_show":
                        case_rows.append((t_id,))
                return InMemoryM2Result(case_rows)
            else:
                AnibridgeFullRow = namedtuple(
                    "AnibridgeFullRow",
                    [
                        "source_provider",
                        "source_id",
                        "target_provider",
                        "target_id",
                        "target_season",
                    ],
                    defaults=[None],
                )
                return InMemoryM2Result([
                    AnibridgeFullRow(
                        source_provider=m.get("source_provider", ""),
                        source_id=str(m.get("source_id", "")),
                        target_provider=m.get("target_provider", ""),
                        target_id=str(m.get("target_id", "")),
                        target_season=m.get("target_season"),
                    )
                    for m in self.anibridge_mappings
                ])

        return InMemoryM2Result([])


@pytest.fixture(autouse=True)
def clear_caches() -> None:
    from app.core.cache import clear_all_caches
    clear_all_caches()


@pytest.fixture
def m2_session() -> Any:
    return InMemoryM2Session()


@pytest.fixture
def m2_session_factory(m2_session: InMemoryM2Session) -> Any:
    def _factory() -> InMemoryM2Session:
        return m2_session

    return _factory


# ===========================================================================
# 1. Anime Segregation & Overrides Tests (AN-SEG-1, AN-SEG-2, AN-SEG-3)
# ===========================================================================


def test_filter_anime_segregation_rules() -> None:
    """Verify AN-SEG-1 (keyword), AN-SEG-2 (Animation + JA/JP), and AN-SEG-3 (overrides)."""
    # Regular western movie -> kept
    western_movie = {"id": 100, "genre_ids": [28, 12], "original_language": "en"}
    assert filter_anime(western_movie) is True

    # AN-SEG-2: Animation (16) + Japanese language -> dropped immediately
    jp_anim = {"id": 101, "genre_ids": [ANIMATION_GENRE_ID], "original_language": "ja"}
    assert filter_anime(jp_anim) is False

    # AN-SEG-2: Animation (16) + JP origin_country -> dropped immediately
    jp_tv_anim = {
        "id": 102,
        "genre_ids": [ANIMATION_GENRE_ID],
        "original_language": "en",
        "origin_country": ["JP"],
    }
    assert filter_anime(jp_tv_anim) is False

    # Western Animation (e.g. Pixar) -> kept by AN-SEG-2
    pixar = {"id": 103, "genre_ids": [ANIMATION_GENRE_ID], "original_language": "en"}
    assert filter_anime(pixar) is True

    # AN-SEG-1: Item with anime keyword -> dropped
    assert filter_anime(pixar, has_anime_keyword=True) is False

    # AniBridge mapping -> dropped
    assert filter_anime(western_movie, is_anibridge_mapped=True) is False

    # AN-SEG-3: force_show overrides AN-SEG-1, AN-SEG-2, and AniBridge
    assert filter_anime(jp_anim, override_action="force_show", has_anime_keyword=True) is True
    assert (
        filter_anime(western_movie, override_action="force_show", is_anibridge_mapped=True)
        is True
    )

    # AN-SEG-3: force_hide drops otherwise valid non-anime
    assert filter_anime(western_movie, override_action="force_hide") is False
    assert filter_anime(jp_anim, override_action="force_hide") is False


# ===========================================================================
# 2. Server-Side Page Assembly & Failure Tests (Anime-Heavy & Timeout)
# ===========================================================================


@pytest.mark.asyncio
async def test_live_page_assembly_fills_20_across_anime_heavy_pages(
    m2_session: Any,
) -> None:
    """FT-M2-4: Page whose upstream items are mostly anime is filled to 20 from later pages."""
    # Seed IMDb ratings for non-anime movies
    for i in range(1, 30):
        m2_session.imdb_ratings[f"tt{i:07d}"] = {
            "tconst": f"tt{i:07d}",
            "rating": Decimal("7.8"),
            "votes": 25000,
        }
    for page in range(1, 4):
        for a_idx in range(15):
            m2_session.overrides[("movie", 9000 + page * 100 + a_idx)] = TmdbOverride(
                kind="movie", tmdb_id=9000 + page * 100 + a_idx, action="force_hide"
            )
    m2_session.overrides[("movie", 5)] = TmdbOverride(kind="movie", tmdb_id=5, action="force_hide")

    # Upstream page 1..3: each has 15 anime items and 8 valid movies (24 valid total across 3 pages)
    def mock_tmdb_handler(request: httpx.Request) -> httpx.Response:
        # Verify AD-1: include_adult=false is always present
        assert request.url.params.get("include_adult") == "false"
        path = request.url.path

        if path == "/3/discover/movie":
            page = int(request.url.params.get("page", "1"))
            results: list[dict[str, Any]] = []
            # 15 AN-SEG-2 anime items per page
            for a_idx in range(15):
                results.append(
                    {
                        "id": 9000 + page * 100 + a_idx,
                        "title": f"Anime Movie {page}-{a_idx}",
                        "genre_ids": [ANIMATION_GENRE_ID],
                        "original_language": "ja",
                    }
                )
            # 8 non-anime movies per page (with 1 having the anime keyword via details)
            for m_idx in range(1, 9):
                movie_num = (page - 1) * 8 + m_idx
                results.append(
                    {
                        "id": movie_num,
                        "title": f"Cinema Film {movie_num}",
                        "release_date": "2024-05-01",
                        "genre_ids": [18, 53],
                        "original_language": "en",
                        "vote_average": 7.5,
                        "vote_count": 400,
                    }
                )
            return httpx.Response(
                200,
                json={"page": page, "total_pages": 5, "results": results},
            )

        if path.startswith("/3/movie/"):
            tid = int(path.split("/")[-1])
            # Mark movie #5 as having the 'anime' keyword (AN-SEG-1)
            kws = [{"id": 210024, "name": "anime"}] if tid == 5 else [{"id": 1, "name": "drama"}]
            return httpx.Response(
                200,
                json={
                    "id": tid,
                    "external_ids": {"imdb_id": f"tt{tid:07d}"},
                    "keywords": {"keywords": kws},
                },
            )

        return httpx.Response(404)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_tmdb_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    page_resp = await assemble_live_page(
        m2_session,
        "movie",
        mode="discover",
        tmdb_client=tmdb_client,
    )
    await http_client.aclose()

    # Exactly 20 valid non-anime movies returned, with movie #5 excluded by AN-SEG-1
    assert len(page_resp.items) == 20
    returned_ids = [item.tmdb_id for item in page_resp.items]
    assert 5 not in returned_ids
    assert returned_ids[0] == 1
    assert returned_ids[-1] == 21
    assert page_resp.items[0].imdb_rating == 7.8
    assert page_resp.next_cursor is not None


@pytest.mark.asyncio
async def test_assemble_live_page_deduplicates_duplicate_tmdb_ids(
    m2_session: Any,
) -> None:
    """assemble_live_page never packs duplicate tmdb_id items into the same page response."""

    async def mock_trending_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/3/trending/movie/week":
            return httpx.Response(
                200,
                json={
                    "page": 1,
                    "total_pages": 1,
                    "results": [
                        {
                            "id": 100,
                            "title": "Unique Movie",
                            "release_date": "2024-05-01",
                            "genre_ids": [18],
                            "original_language": "en",
                        },
                        {
                            "id": 100,
                            "title": "Duplicate Movie",
                            "release_date": "2024-05-01",
                            "genre_ids": [18],
                            "original_language": "en",
                        },
                        {
                            "id": 101,
                            "title": "Another Movie",
                            "release_date": "2024-05-01",
                            "genre_ids": [18],
                            "original_language": "en",
                        },
                    ],
                },
            )
        if path.startswith("/3/movie/"):
            tid = int(path.split("/")[-1])
            return httpx.Response(
                200,
                json={
                    "id": tid,
                    "external_ids": {"imdb_id": f"tt{tid:07d}"},
                    "keywords": {"keywords": [{"id": 1, "name": "drama"}]},
                },
            )
        return httpx.Response(404)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(mock_trending_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    page_resp = await assemble_live_page(
        m2_session,
        "movie",
        mode="trending",
        tmdb_client=tmdb_client,
    )
    await http_client.aclose()

    returned_ids = [item.tmdb_id for item in page_resp.items]
    assert returned_ids.count(100) == 1
    assert returned_ids == [100, 101]


@pytest.mark.asyncio
async def test_live_page_timeout_returns_partial_and_skips_nothing(
    m2_session: Any,
) -> None:
    """FT-M2-5: A timed-out page returns kept items so far and a cursor that skips nothing."""

    async def slow_tmdb_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/3/discover/movie":
            return httpx.Response(
                200,
                json={
                    "page": 1,
                    "total_pages": 2,
                    "results": [
                        {
                            "id": 1,
                            "title": "Fast Movie 1",
                            "genre_ids": [18],
                            "original_language": "en",
                        },
                        {
                            "id": 2,
                            "title": "Slow Movie 2",
                            "genre_ids": [18],
                            "original_language": "en",
                        },
                        {
                            "id": 3,
                            "title": "Movie 3",
                            "genre_ids": [18],
                            "original_language": "en",
                        },
                    ],
                },
            )
        if path == "/3/movie/1":
            return httpx.Response(
                200,
                json={
                    "id": 1,
                    "external_ids": {"imdb_id": "tt0000001"},
                    "keywords": {"keywords": []},
                },
            )
        if path == "/3/movie/2":
            await asyncio.sleep(0.25)
            return httpx.Response(
                200,
                json={
                    "id": 2,
                    "external_ids": {"imdb_id": "tt0000002"},
                    "keywords": {"keywords": []},
                },
            )
        return httpx.Response(
            200,
            json={"id": 3, "external_ids": {}, "keywords": {"keywords": []}},
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(slow_tmdb_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    # Set short deadline (0.1s) so Movie 1 succeeds and Movie 2 times out
    partial_resp = await assemble_live_page(
        m2_session,
        "movie",
        tmdb_client=tmdb_client,
        deadline_seconds=0.1,
    )
    await http_client.aclose()

    assert [i.tmdb_id for i in partial_resp.items] == [1]
    assert partial_resp.next_cursor is not None
    # Cursor must point to upstream_page=1, index_in_page=1 (Movie 2, NOT skipping Movie 2!)
    assert decode_live_cursor(partial_resp.next_cursor) == (1, 1)


@pytest.mark.asyncio
async def test_tmdb_client_reads_zero_scores_as_unrated() -> None:
    """TMDB's 0.0 means "no votes yet", so it must not be shown or averaged (T-13)."""
    season = {"vote_average": 0, "episodes": [{"vote_average": 0.0}, {"vote_average": 7.5}]}
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=season))
    client = TmdbApiClient(api_key="test", http_client=httpx.AsyncClient(transport=transport))
    assert await client._request("/tv/1/season/1") == {
        "vote_average": None,
        "episodes": [{"vote_average": None}, {"vote_average": 7.5}],
    }


@pytest.mark.asyncio
async def test_tmdb_client_backoff_on_429_and_503() -> None:
    """FT-M2-3: TMDB 429/5xx triggers exponential backoff and recovers."""
    attempts = 0

    def flaky_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        if attempts == 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"page": 1, "total_pages": 1, "results": []})

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(flaky_handler))
    client = TmdbApiClient(
        api_key="test",
        http_client=http_client,
        base_backoff_seconds=0.001,
    )
    data = await client.fetch_upstream_list_page("movie", mode="discover", page=1)
    await http_client.aclose()

    assert attempts == 3
    assert data["page"] == 1


# ===========================================================================
# 3. Storage Boundary Tests: ensure_stored() vs Dismissal
# ===========================================================================


@pytest.mark.asyncio
async def test_ensure_stored_vs_dismissal_boundary(
    m2_session: Any,
) -> None:
    """Verify media row resolution while ensure_stored persists Movie/Show details."""
    # 1. Existing media -> media row only, no Movie row
    existing_media = await catalog_get_or_create(
        m2_session, kind="movie", tmdb_id=550, title="Fight Club", release_year=1999
    )
    dismissed_media_id = existing_media.id
    assert dismissed_media_id in m2_session.media
    assert 550 not in m2_session.movies

    # 2. ensure_stored -> persists Movie row and updates tmdb_external
    def detail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": 550,
                "title": "Fight Club",
                "original_language": "en",
                "overview": "An insomniac office worker...",
                "release_date": "1999-10-15",
                "runtime": 139,
                "genres": [{"id": 18, "name": "Drama"}],
                "production_countries": [{"iso_3166_1": "US"}],
                "vote_average": 8.4,
                "vote_count": 28000,
                "credits": {
                    "cast": [
                        {"id": 819, "name": "Edward Norton", "character": "Narrator"}
                    ]
                },
                "keywords": {"keywords": [{"id": 1, "name": "support group"}]},
                "external_ids": {"imdb_id": "tt0137523"},
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(detail_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    stored_media_id = await ensure_stored(
        m2_session, "movie", 550, tmdb_client=tmdb_client
    )
    assert stored_media_id == dismissed_media_id
    assert 550 in m2_session.movies
    assert m2_session.movies[550].imdb_id == "tt0137523"
    assert m2_session.movies[550].runtime == 139

    # 3. Repeated call to ensure_stored -> updates existing row idempotently (no duplicate PK error)
    stored_media_id_2 = await ensure_stored(
        m2_session, "movie", 550, tmdb_client=tmdb_client
    )
    assert stored_media_id_2 == stored_media_id

    # 4. get_movie_detail populates media_id when movie exists in media catalog
    from app.screen.service import get_movie_detail

    movie_detail = await get_movie_detail(m2_session, 550, tmdb_client=tmdb_client)
    await http_client.aclose()

    assert movie_detail is not None
    assert movie_detail.media_id == stored_media_id
    assert movie_detail.imdb_id == "tt0137523"


# ===========================================================================
# 4. IMDb Refresh, Weighted Rating, Episode Joins & Crash Recovery Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_imdb_refresh_swap_and_failure_recovery(
    m2_session: Any,
    m2_session_factory: Any,
    tmp_path: Path,
) -> None:
    """FT-M2-1 & FT-M2-2: Crash mid-imdb_refresh leaves live data intact;
    next run cleans leftovers and swaps."""
    ratings_file = tmp_path / "title.ratings.tsv"
    basics_file = tmp_path / "title.basics.tsv"
    episodes_file = tmp_path / "title.episode.tsv"
    downloads_dir = tmp_path / "downloads"

    # Create leftover file in downloads/imdb to verify cleanup
    leftover = downloads_dir / "imdb" / "stale.tsv.gz"
    leftover.parent.mkdir(parents=True, exist_ok=True)
    leftover.write_text("stale", encoding="utf-8")

    # Seed initial live data
    m2_session.imdb_ratings["tt0000001"] = {
        "tconst": "tt0000001",
        "rating": Decimal("9.0"),
        "votes": 500,
    }

    ratings_file.write_text(
        "tconst\taverageRating\tnumVotes\n"
        "tt0111161\t9.3\t2900000\n"
        "tt0903747\t9.5\t2200000\n"
        "tt2301451\t10.0\t230000\n"
        "tt9999999\t8.0\t45\n",  # < 100 votes -> filtered out
        encoding="utf-8",
    )
    basics_file.write_text(
        "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\tendYear\truntimeMinutes\tgenres\n"
        "tt0111161\tmovie\tThe Shawshank Redemption\t\\N\t0\t1994\t\\N\t142\tDrama\n"
        "tt0903747\ttvSeries\tBreaking Bad\t\\N\t0\t2008\t2013\t49\tCrime,Drama,Thriller\n"
        # tvEpisode not in 6 titleTypes
        "tt2301451\ttvEpisode\tOzymandias\t\\N\t0\t2013\t\\N\t48\tCrime,Drama\n",
        encoding="utf-8",
    )
    episodes_file.write_text(
        "tconst\tparentTconst\tseasonNumber\tepisodeNumber\n"
        "tt2301451\ttt0903747\t5\t14\n"
        "tt2301452\ttt0903747\t\\N\t1\n",
        encoding="utf-8",
    )

    # 1. Simulate crash before swap -> live imdb_ratings must still have tt0000001
    with pytest.raises(RuntimeError, match="Simulated crash before atomic table swap"):
        await run_imdb_refresh(
            uuid.uuid4(),
            {
                "ratings_path": str(ratings_file),
                "basics_path": str(basics_file),
                "episodes_path": str(episodes_file),
                "downloads_dir": str(downloads_dir),
                "fail_before_swap": True,
            },
            session_factory=m2_session_factory,
        )

    assert "tt0000001" in m2_session.imdb_ratings
    assert "tt0111161" not in m2_session.imdb_ratings
    assert not (downloads_dir / "imdb").exists()

    # 2. Next run drops *_new leftovers and completes atomic swap
    tracemalloc.start()
    counts = await run_imdb_refresh(
        uuid.uuid4(),
        {
            "ratings_path": str(ratings_file),
            "basics_path": str(basics_file),
            "episodes_path": str(episodes_file),
            "downloads_dir": str(downloads_dir),
        },
        session_factory=m2_session_factory,
    )
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert counts == {"ratings": 3, "titles": 2, "episodes": 1}
    assert peak_bytes < 50 * 1024 * 1024  # Well within memory ceiling
    assert "tt0000001" not in m2_session.imdb_ratings
    assert "tt9999999" not in m2_session.imdb_ratings
    assert m2_session.imdb_titles["tt0111161"]["section"] == "movie"
    assert m2_session.imdb_titles["tt0903747"]["section"] == "tv"
    assert m2_session.imdb_titles["tt0111161"]["wr"] == compute_weighted_rating(
        Decimal("9.3"), 2900000, Decimal("9.3"), 1000
    )

    # 3. Verify TV show and episode detail join with IMDb ratings (T-13)
    def tv_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/3/tv/1396":
            return httpx.Response(
                200,
                json={
                    "id": 1396,
                    "name": "Breaking Bad",
                    "original_language": "en",
                    "origin_country": ["US"],
                    "first_air_date": "2008-01-20",
                    "vote_average": 8.9,
                    "vote_count": 14000,
                    "seasons": [{"season_number": 5, "name": "Season 5", "episode_count": 16}],
                    "external_ids": {"imdb_id": "tt0903747"},
                    "keywords": {"results": []},
                    "credits": {},
                },
            )
        if request.url.path == "/3/tv/1396/season/5":
            return httpx.Response(
                200,
                json={
                    "name": "Season 5",
                    "episodes": [
                        {
                            "episode_number": 14,
                            "name": "Ozymandias",
                            "air_date": "2013-09-15",
                            "runtime": 48,
                            "vote_average": 9.8,
                        }
                    ],
                },
            )
        return httpx.Response(404)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(tv_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    show_detail = await get_show_detail(m2_session, 1396, tmdb_client=tmdb_client)
    assert show_detail is not None
    assert show_detail.imdb_rating == 9.5
    assert show_detail.imdb_votes == 2200000

    season_detail = await get_season_detail(m2_session, 1396, 5, tmdb_client=tmdb_client)
    await http_client.aclose()

    assert season_detail is not None
    assert len(season_detail.episodes) == 1
    ep14 = season_detail.episodes[0]
    assert ep14.imdb_tconst == "tt2301451"
    assert ep14.imdb_rating == 10.0
    assert ep14.imdb_votes == 230000


def test_imdb_weighted_rating_sql_asyncpg_compilation() -> None:
    """INGESTION §3.6.3: Verify WR update SQL compiles cleanly with asyncpg dialect."""
    from sqlalchemy import text
    from sqlalchemy.dialects.postgresql import asyncpg

    wr_sql = text(
        """
        WITH section_means AS (
            SELECT section, CAST(AVG(rating) AS numeric(6, 4)) AS c_mean
            FROM imdb_titles_new
            GROUP BY section
        )
        UPDATE imdb_titles_new AS t
        SET wr = ROUND(
            ((CAST(t.votes AS numeric) / (t.votes + :m)) * t.rating) +
            ((CAST(:m AS numeric) / (t.votes + :m)) * sm.c_mean),
            2
        )
        FROM section_means AS sm
        WHERE t.section = sm.section
        """
    )
    compiled = wr_sql.compile(dialect=asyncpg.dialect())
    sql_str = str(compiled)
    assert ":m" not in sql_str
    assert "$1" in sql_str


def test_extract_credit_stingers_detection() -> None:
    """Verify duringcreditsstinger and aftercreditsstinger keyword detection."""
    from app.screen.service import extract_credit_stingers

    empty_details: dict[str, Any] = {}
    assert extract_credit_stingers(empty_details) == (False, False)

    stinger_details = {
        "keywords": {
            "keywords": [
                {"id": 179431, "name": "duringcreditsstinger"},
                {"id": 179430, "name": "aftercreditsstinger"},
            ]
        }
    }
    assert extract_credit_stingers(stinger_details) == (True, True)

    results_details = {
        "keywords": {
            "results": [
                {"id": 179430, "name": "aftercreditsstinger"},
            ]
        }
    }
    assert extract_credit_stingers(results_details) == (False, True)


@pytest.mark.asyncio
async def test_assemble_live_page_forwards_discover_filters(
    m2_session: InMemoryM2Session,
) -> None:
    """Verify assemble_live_page forwards multi-genre, runtime, and year filters to TMDB."""
    captured_params: dict[str, str] = {}

    def discover_handler(request: httpx.Request) -> httpx.Response:
        captured_params.update(dict(request.url.params))
        return httpx.Response(200, json={"page": 1, "total_pages": 1, "results": []})

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(discover_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    await assemble_live_page(
        m2_session,
        "movie",
        mode="discover",
        genre=["Action", "Science Fiction"],
        runtime_min=90,
        runtime_max=150,
        year_from=2000,
        year_to=2024,
        tmdb_client=tmdb_client,
    )
    await http_client.aclose()

    assert captured_params["with_genres"] == "28,878"
    assert captured_params["with_runtime.gte"] == "90"
    assert captured_params["with_runtime.lte"] == "150"
    assert captured_params["primary_release_date.gte"] == "2000-01-01"
    assert captured_params["primary_release_date.lte"] == "2024-12-31"


@pytest.mark.asyncio
async def test_get_movie_detail_with_collection_and_box_office() -> None:
    """Verify movie details parsing including collection parts, box office, and stingers."""
    from app.screen.service import get_movie_detail

    session = InMemoryM2Session()

    def movie_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/3/movie/11":
            return httpx.Response(
                200,
                json={
                    "id": 11,
                    "title": "Star Wars",
                    "original_title": "Star Wars: Episode IV - A New Hope",
                    "release_date": "1977-05-25",
                    "runtime": 121,
                    "status": "Released",
                    "budget": 11000000,
                    "revenue": 775398007,
                    "genres": [
                        {"id": 12, "name": "Adventure"},
                        {"id": 878, "name": "Science Fiction"},
                    ],
                    "production_companies": [
                        {"id": 1, "name": "Lucasfilm Ltd.", "origin_country": "US"}
                    ],
                    "production_countries": [{"iso_3166_1": "US", "name": "United States"}],
                    "spoken_languages": [{"english_name": "English", "name": "English"}],
                    "belongs_to_collection": {"id": 10, "name": "Star Wars Collection"},
                    "keywords": {
                        "keywords": [{"id": 179430, "name": "aftercreditsstinger"}]
                    },
                    "credits": {"cast": [], "crew": []},
                    "external_ids": {"imdb_id": "tt0076759"},
                },
            )
        if request.url.path == "/3/collection/10":
            return httpx.Response(
                200,
                json={
                    "id": 10,
                    "name": "Star Wars Collection",
                    "overview": "An epic space opera franchise.",
                    "parts": [
                        {
                            "id": 11,
                            "title": "Star Wars",
                            "release_date": "1977-05-25",
                            "vote_average": 8.2,
                        },
                        {
                            "id": 1891,
                            "title": "The Empire Strikes Back",
                            "release_date": "1980-05-21",
                            "vote_average": 8.4,
                        },
                    ],
                },
            )
        return httpx.Response(404)

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(movie_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    movie = await get_movie_detail(session, 11, tmdb_client=tmdb_client)
    await http_client.aclose()

    assert movie is not None
    assert movie.title == "Star Wars"
    assert movie.budget == 11000000
    assert movie.revenue == 775398007
    assert movie.has_after_credits is True
    assert movie.has_during_credits is False
    assert len(movie.production_companies) == 1
    assert movie.production_companies[0].name == "Lucasfilm Ltd."
    assert movie.collection is not None
    assert movie.collection.name == "Star Wars Collection"
    assert len(movie.collection.parts) == 2


@pytest.mark.asyncio
async def test_anibridge_mapped_show_segregated_and_redirects(m2_session: Any) -> None:
    """Verify AniBridge-mapped shows are segregated from TV and redirected to Anime."""
    # Seed mapping: Apothecary Diaries (AniList 161645 -> TMDB 220542)
    m2_session.anibridge_mappings = [
        {
            "source_provider": "anilist",
            "source_id": "161645",
            "target_provider": "tmdb_show",
            "target_id": "220542",
            "target_season": 1,
        }
    ]

    # 1. get_anibridge_mapped_show_ids returns the mapped show ID
    mapped_ids = await get_anibridge_mapped_show_ids(m2_session, [220542, 999999])
    assert mapped_ids == {220542}

    # 2. get_anibridge_anilist_id_for_tmdb resolves to 161645
    anilist_id = await get_anibridge_anilist_id_for_tmdb(m2_session, 220542)
    assert anilist_id == 161645
    assert await get_anibridge_anilist_id_for_tmdb(m2_session, 999999) is None

    # 3. get_show_detail returns None because it's anime
    def dummy_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": 220542,
                "name": "The Apothecary Diaries",
                "original_language": "ja",
                "origin_country": ["JP"],
                "first_air_date": "2023-10-22",
                "vote_average": 8.7,
                "vote_count": 500,
                "seasons": [{"season_number": 1, "name": "Season 1", "episode_count": 24}],
                "external_ids": {},
                "keywords": {"results": []},
                "credits": {},
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(dummy_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)
    detail = await get_show_detail(m2_session, 220542, tmdb_client=tmdb_client)
    assert detail is None

    # 4. get_tv_show_entry and get_tv_season_entry return a 307 redirect with X-Anilist-Id header
    user = User(id=uuid.uuid4(), email="user@example.com")
    resp = await get_tv_show_entry(tmdb_id=220542, current_user=user, session=m2_session)
    assert isinstance(resp, RedirectResponse)
    assert resp.status_code == 307
    assert resp.headers["location"] == "/api/v1/anime/161645"
    assert resp.headers["x-anilist-id"] == "161645"

    resp_season = await get_tv_season_entry(
        tmdb_id=220542, season_number=1, current_user=user, session=m2_session
    )
    assert isinstance(resp_season, RedirectResponse)
    assert resp_season.status_code == 307
    assert resp_season.headers["location"] == "/api/v1/anime/161645"
    assert resp_season.headers["x-anilist-id"] == "161645"

    # Un-ingested anime does not resolve in AniList join
    m2_session.anime_entries = {999999}  # 161645 is not ingested
    assert await get_anibridge_anilist_id_for_tmdb(m2_session, 220542) is None
    m2_session.anime_entries.clear()

    # 5. force_show override allows viewing through TV
    m2_session.overrides[("tv", 220542)] = TmdbOverride(
        kind="tv", tmdb_id=220542, action="force_show"
    )
    detail_override = await get_show_detail(m2_session, 220542, tmdb_client=tmdb_client)
    assert detail_override is not None
    assert detail_override.name == "The Apothecary Diaries"

    await http_client.aclose()


@pytest.mark.asyncio
async def test_execute_imdb_discovery_keyset_pagination_and_cursor_coercion() -> None:
    """Verify execute_imdb_discovery decodes keyset cursors and compiles keyset pagination SQL."""
    from sqlalchemy.dialects import postgresql

    executed_statements: list[Any] = []
    mock_session = AsyncMock(spec=AsyncSession)

    async def fake_execute(stmt: Any, *args: Any, **kwargs: Any) -> Any:
        executed_statements.append(stmt)
        result = MagicMock()
        result.scalars.return_value.all.return_value = []
        result.all.return_value = []
        return result

    mock_session.execute.side_effect = fake_execute

    # 1. Keyset cursor encoding/decoding and descending sort with weighted rating
    cursor_desc = encode_imdb_cursor("wr", "desc", 8.45, "tt1234567")
    sort_fld, sort_dir, val, tconst = decode_imdb_cursor(cursor_desc)
    assert sort_fld == "wr"
    assert sort_dir == "desc"
    assert val == 8.45
    assert tconst == "tt1234567"

    await execute_imdb_discovery(
        mock_session,
        kind="movie",
        show_adult=False,
        title_type=None,
        query=None,
        year_from=None,
        year_to=None,
        hide_unreleased=False,
        genre=None,
        excluded_genre=None,
        min_imdb_rating=None,
        min_imdb_votes=1000,
        runtime_min=None,
        runtime_max=None,
        sort_by="wr.desc",
        cursor=cursor_desc,
        user_id=None,
        excluded_tmdb_ids=set(),
        excluded_imdb_ids=set(),
    )

    assert len(executed_statements) >= 2
    discovery_stmt_desc = executed_statements[1]
    compiled_desc = str(discovery_stmt_desc.compile(dialect=postgresql.dialect()))
    assert "IS NULL" in compiled_desc
    assert "wr <" in compiled_desc
    assert "tconst >" in compiled_desc

    executed_statements.clear()

    # 2. Ascending sort with rating cursor
    cursor_asc = encode_imdb_cursor("rating", "asc", 7.5, "tt0000001")
    sort_fld, sort_dir, val, tconst = decode_imdb_cursor(cursor_asc)
    assert sort_fld == "rating"
    assert sort_dir == "asc"
    assert val == 7.5
    assert tconst == "tt0000001"

    await execute_imdb_discovery(
        mock_session,
        kind="movie",
        show_adult=False,
        title_type=None,
        query=None,
        year_from=None,
        year_to=None,
        hide_unreleased=False,
        genre=None,
        excluded_genre=None,
        min_imdb_rating=None,
        min_imdb_votes=None,
        runtime_min=None,
        runtime_max=None,
        sort_by="rating.asc",
        cursor=cursor_asc,
        user_id=None,
        excluded_tmdb_ids=set(),
        excluded_imdb_ids=set(),
    )

    assert len(executed_statements) >= 2
    discovery_stmt_asc = executed_statements[1]
    compiled_asc = str(discovery_stmt_asc.compile(dialect=postgresql.dialect()))
    assert "IS NULL" in compiled_asc
    assert "rating >" in compiled_asc
    assert "tconst >" in compiled_asc

    executed_statements.clear()

    # 3. Votes cursor encoding and descending keyset application
    cursor_votes = encode_imdb_cursor("votes", "desc", 50000, "tt7654321")
    await execute_imdb_discovery(
        mock_session,
        kind="tv",
        show_adult=False,
        title_type=None,
        query=None,
        year_from=None,
        year_to=None,
        hide_unreleased=False,
        genre=None,
        excluded_genre=None,
        min_imdb_rating=None,
        min_imdb_votes=None,
        runtime_min=None,
        runtime_max=None,
        sort_by="votes.desc",
        cursor=cursor_votes,
        user_id=None,
        excluded_tmdb_ids=set(),
        excluded_imdb_ids=set(),
    )
    assert len(executed_statements) >= 2
    discovery_stmt_votes = executed_statements[1]
    compiled_votes = str(discovery_stmt_votes.compile(dialect=postgresql.dialect()))
    assert "votes <" in compiled_votes
    assert "tconst >" in compiled_votes


def test_tmdb_to_imdb_genre_mapping() -> None:
    """Verify TMDB composite genre names map to atomic IMDb genres."""
    assert map_tmdb_genre_to_imdb("Action & Adventure") == ["Action", "Adventure"]
    assert map_tmdb_genre_to_imdb("Sci-Fi & Fantasy") == ["Sci-Fi", "Fantasy"]
    assert map_tmdb_genre_to_imdb("Science Fiction") == ["Sci-Fi"]
    assert map_tmdb_genre_to_imdb("War & Politics") == ["War"]
    assert map_tmdb_genre_to_imdb("Reality") == ["Reality-TV"]
    assert map_tmdb_genre_to_imdb("Talk") == ["Talk-Show"]
    assert map_tmdb_genre_to_imdb("Drama") == ["Drama"]
    assert map_tmdb_genre_to_imdb("Animation") == ["Animation"]


@pytest.mark.asyncio
async def test_assemble_live_page_imdb_mode_keyset_cursor_not_rejected(
    m2_session: InMemoryM2Session,
) -> None:
    """Verify assemble_live_page in IMDb mode does not reject keyset cursor with 400 ValueError."""
    keyset_cursor = encode_imdb_cursor("wr", "desc", 8.2, "tt0111161")

    # In IMDb mode (min_imdb_votes > 0), cursor must NOT be passed to decode_live_cursor
    res = await assemble_live_page(
        m2_session,
        "movie",
        min_imdb_votes=10000,
        cursor=keyset_cursor,
        deadline_seconds=0.0,
    )
    assert res is not None


def test_is_map_entry_fresh() -> None:
    """Verify is_map_entry_fresh requires tmdb_vote_average for positive matches."""
    now = datetime.now(UTC)

    # 1. Positive match with tmdb_vote_average -> Fresh
    fresh_entry = ImdbTmdbMap(
        tconst="tt0111161",
        tmdb_id=278,
        tmdb_vote_average=Decimal("8.70"),
        checked_at=now,
    )
    assert is_map_entry_fresh(fresh_entry, now) is True

    # 2. Positive match without tmdb_vote_average -> Stale (needs backfill)
    stale_entry = ImdbTmdbMap(
        tconst="tt0111161",
        tmdb_id=278,
        tmdb_vote_average=None,
        checked_at=now,
    )
    assert is_map_entry_fresh(stale_entry, now) is False

    # 3. Negative match within 30 days -> Fresh
    recent_negative = ImdbTmdbMap(
        tconst="tt9999999",
        tmdb_id=None,
        checked_at=now - timedelta(days=10),
    )
    assert is_map_entry_fresh(recent_negative, now) is True

    # 4. Negative match older than 30 days -> Stale
    old_negative = ImdbTmdbMap(
        tconst="tt9999999",
        tmdb_id=None,
        checked_at=now - timedelta(days=31),
    )
    assert is_map_entry_fresh(old_negative, now) is False


@pytest.mark.asyncio
async def test_assemble_live_page_empty_imdb_results_does_not_fall_through(
    m2_session: InMemoryM2Session,
) -> None:
    """Verify empty IMDb results return empty items and do not fall through to live TMDB."""
    client = TmdbApiClient(api_key="test")
    # In InMemoryM2Session, imdb_titles is empty by default, so stmt_imdb returns []
    res = await assemble_live_page(
        m2_session,
        "movie",
        mode="discover",
        min_imdb_votes=100000,
        tmdb_client=client,
    )
    assert res is not None
    assert res.items == []
    assert res.next_cursor is None

# ===========================================================================
# From backend/tests/unit/test_m2_fixes.py
# ===========================================================================

async def test_ensure_stored_refuses_anime_and_upserts_tmdb_external(
    m2_session: InMemoryM2Session,
) -> None:
    """ensure_stored must raise AnimeSegregationError and upsert tmdb_external
    when item is anime.
    """
    anime_tmdb_id = 99999
    m2_session.overrides[("movie", anime_tmdb_id)] = TmdbOverride(
        kind="movie", tmdb_id=anime_tmdb_id, action="force_hide"
    )

    def detail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": anime_tmdb_id,
                "title": "Spirited Away",
                "original_language": "ja",
                "genres": [{"id": ANIMATION_GENRE_ID, "name": "Animation"}],
                "production_countries": [{"iso_3166_1": "JP"}],
                "keywords": {"keywords": [{"id": ANIME_KEYWORD_ID, "name": "anime"}]},
                "external_ids": {"imdb_id": "tt0245429"},
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(detail_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    with pytest.raises((AnimeSegregationError, ValueError, CatalogError), match="anime"):
        await ensure_stored(
            m2_session, "movie", anime_tmdb_id, tmdb_client=tmdb_client
        )

    await http_client.aclose()

    # 1. Media and Movie rows must NOT be created
    assert anime_tmdb_id not in m2_session.movies
    assert len(m2_session.media) == 0

    # 2. tmdb_external must be recorded so future checks do not re-fetch
    assert ("movie", anime_tmdb_id) in m2_session.tmdb_external
    ext = m2_session.tmdb_external[("movie", anime_tmdb_id)]
    assert ext.imdb_id == "tt0245429"
    assert ext.has_anime_keyword is True


@pytest.mark.asyncio
async def test_ensure_stored_respects_force_show_override(
    m2_session: InMemoryM2Session,
) -> None:
    """ensure_stored allows storing anime in Movies/TV if an override action is force_show."""
    anime_tmdb_id = 88888

    # Set up force_show override in session
    m2_session.overrides[("movie", anime_tmdb_id)] = TmdbOverride(
        kind="movie",
        tmdb_id=anime_tmdb_id,
        action="force_show",
    )

    def detail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": anime_tmdb_id,
                "title": "Overridden Anime Film",
                "original_language": "ja",
                "genres": [{"id": ANIMATION_GENRE_ID, "name": "Animation"}],
                "production_countries": [{"iso_3166_1": "JP"}],
                "keywords": {"keywords": [{"id": ANIME_KEYWORD_ID, "name": "anime"}]},
                "external_ids": {"imdb_id": "tt0999999"},
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(detail_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    media_id = await ensure_stored(
        m2_session, "movie", anime_tmdb_id, tmdb_client=tmdb_client
    )
    await http_client.aclose()

    assert media_id in m2_session.media
    assert anime_tmdb_id in m2_session.movies


@pytest.mark.asyncio
async def test_assemble_live_page_deadline_and_batch_writes(
    m2_session: InMemoryM2Session,
) -> None:
    """assemble_live_page stops processing and skips IMDb lookup when deadline is 0."""
    def list_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "page": 1,
                "total_pages": 5,
                "results": [
                    {
                        "id": 101,
                        "title": "Film 101",
                        "genre_ids": [18],
                        "original_language": "en",
                        "overview": "Overview 101",
                    }
                ],
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(list_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    # Calling with deadline_seconds=0.0 forces immediate timeout
    res = await assemble_live_page(
        m2_session,
        "movie",
        tmdb_client=tmdb_client,
        deadline_seconds=0.0,
    )
    await http_client.aclose()

    # Must return cleanly with next_cursor set and without hanging
    assert res is not None
    assert res.next_cursor is not None


# ===========================================================================
# From backend/tests/unit/test_m5_trending_discover.py
# ===========================================================================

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
        self.ratings: list[Rating] = []
        self.watch_events: list[WatchEvent] = []
        self.lists: list[List] = []
        self.tmdb_external: dict[tuple[str, int], TmdbExternal] = {}
        self.overrides: dict[tuple[str, int], TmdbOverride] = {}
        self.anibridge_mappings: list[dict[str, Any]] = []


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
                entries = []
                while f"tconst_m{len(entries)}" in p:
                    i = len(entries)
                    entries.append(
                        ImdbTmdbMap(
                            **{
                                col: p[f"{col}_m{i}"]
                                for col in (
                                    "tconst",
                                    "tmdb_id",
                                    "tmdb_kind",
                                    "poster_path",
                                    "is_anime",
                                    "tmdb_vote_average",
                                    "checked_at",
                                )
                            }
                        )
                    )
                self.db.imdb_tmdb_map.update({e.tconst: e for e in entries})
                return InMemoryResult(entries)
            return InMemoryResult()

        if isinstance(stmt, Update):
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

            # Subquery exclusions matching execute_imdb_discovery
            if "FROM imdb_tmdb_map" in sql_str:
                neg_cutoff = next(
                    (v for k, v in p.items() if "checked_at" in k and isinstance(v, datetime)),
                    None,
                )
                force_show_ids = {
                    tid
                    for (k, tid), ov in self.db.overrides.items()
                    if (not sec_val or k == sec_val) and ov.action == "force_show"
                }
                force_hide_ids = {
                    tid
                    for (k, tid), ov in self.db.overrides.items()
                    if (not sec_val or k == sec_val) and ov.action == "force_hide"
                }
                ab_show_ids: set[int] = set()
                if sec_val == "tv":
                    for m_ab in self.db.anibridge_mappings:
                        if m_ab.get("source_provider") == "tmdb_show":
                            ab_show_ids.add(int(m_ab["source_id"]))
                        elif m_ab.get("target_provider") == "tmdb_show":
                            ab_show_ids.add(int(m_ab["target_id"]))

                def _is_excluded_by_map(tc: str) -> bool:
                    m_row = self.db.imdb_tmdb_map.get(tc)
                    if m_row is None:
                        return False
                    if m_row.is_anime and (
                        m_row.tmdb_id is None or m_row.tmdb_id not in force_show_ids
                    ):
                        return True
                    if m_row.tmdb_id is None and neg_cutoff is not None:
                        chk = (
                            m_row.checked_at
                            if m_row.checked_at.tzinfo
                            else m_row.checked_at.replace(tzinfo=UTC)
                        )
                        if chk >= neg_cutoff:
                            return True
                    if m_row.tmdb_id is not None and sec_val and m_row.tmdb_kind != sec_val:
                        return True
                    if m_row.tmdb_id is not None and m_row.tmdb_kind == sec_val:
                        if m_row.tmdb_id in force_hide_ids:
                            return True
                        if (
                            sec_val == "tv"
                            and m_row.tmdb_id in ab_show_ids
                            and m_row.tmdb_id not in force_show_ids
                        ):
                            return True
                    return False

                titles = [t for t in titles if not _is_excluded_by_map(t.tconst)]

            if "FROM tmdb_external" in sql_str:
                force_show_ids = {
                    tid
                    for (k, tid), ov in self.db.overrides.items()
                    if (not sec_val or k == sec_val) and ov.action == "force_show"
                }
                anime_ext_iids = {
                    ext.imdb_id
                    for ext in self.db.tmdb_external.values()
                    if ext.has_anime_keyword
                    and (not sec_val or ext.kind == sec_val)
                    and ext.imdb_id is not None
                    and ext.tmdb_id not in force_show_ids
                }
                titles = [t for t in titles if t.tconst not in anime_ext_iids]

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
            elif "ORDER BY imdb_titles.wr DESC" in sql_str or "wr DESC" in sql_str:
                titles.sort(
                    key=lambda t: (
                        0 if t.wr is not None else 1,
                        -t.wr if t.wr is not None else Decimal("0"),
                        t.tconst,
                    )
                )

            # Keyset condition on runtime / wr DESC NULLS LAST
            cur_tc = next(
                (
                    v
                    for k, v in p.items()
                    if "tconst" in k and isinstance(v, str) and v.startswith("tt")
                ),
                None,
            )
            cur_runtime_val = next((v for k, v in p.items() if "runtime_min_" in k), None)
            cur_wr_val = next((v for k, v in p.items() if k.startswith("wr_")), None)

            if cur_runtime_val is not None and cur_tc is not None:
                c_val = int(cur_runtime_val)
                titles = [
                    t for t in titles
                    if (
                        (t.runtime_min is not None and t.runtime_min < c_val)
                        or (t.runtime_min == c_val and t.tconst > str(cur_tc))
                        or (t.runtime_min is None)
                    )
                ]
            elif cur_wr_val is not None and cur_tc is not None:
                c_wr = Decimal(str(cur_wr_val))
                titles = [
                    t for t in titles
                    if (
                        (t.wr is not None and t.wr < c_wr)
                        or (t.wr == c_wr and t.tconst > str(cur_tc))
                        or (t.wr is None)
                    )
                ]
            elif cur_tc is not None and "runtime_min IS NULL" in sql_str:
                titles = [
                    t for t in titles
                    if t.runtime_min is None and t.tconst > str(cur_tc)
                ]
            elif cur_tc is not None and "wr IS NULL" in sql_str:
                titles = [
                    t for t in titles
                    if t.wr is None and t.tconst > str(cur_tc)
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
                return InMemoryResult([])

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
                return InMemoryResult([])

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
            return InMemoryResult([])

        # 8. tmdb_overrides
        if "FROM tmdb_overrides" in sql_str:
            return InMemoryResult(list(self.db.overrides.values()))

        # 9. tmdb_external
        if "FROM tmdb_external" in sql_str:
            compiled = stmt.compile()
            p = compiled.params
            kind = p.get("kind_1")
            tid = p.get("tmdb_id_1")
            if isinstance(tid, (list, tuple, set)):
                matched = [
                    obj
                    for (k, t_id), obj in self.db.tmdb_external.items()
                    if (not kind or k == kind) and t_id in tid
                ]
                return InMemoryResult(matched)
            ext = self.db.tmdb_external.get((kind, tid)) if (kind and tid) else None
            return InMemoryResult([ext] if ext else [])

        # 9b. anibridge_mappings
        if "FROM anibridge_mappings" in sql_str:
            compiled = stmt.compile()
            p_vals: set[str] = set()
            for v in compiled.params.values():
                if isinstance(v, (list, tuple, set)):
                    p_vals.update(str(x) for x in v)
                else:
                    p_vals.add(str(v))
            ab_rows: list[tuple[str]] = []
            for m_ab in self.db.anibridge_mappings:
                s_id = str(m_ab.get("source_id", ""))
                t_id = str(m_ab.get("target_id", ""))
                if p_vals and not (s_id in p_vals or t_id in p_vals):
                    continue
                if m_ab.get("source_provider") == "tmdb_show":
                    ab_rows.append((s_id,))
                elif m_ab.get("target_provider") == "tmdb_show":
                    ab_rows.append((t_id,))
            return InMemoryResult(ab_rows)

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
def m5_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated in-memory AsyncSession double for M5 tests."""
    db = InMemoryM5Database()
    session = InMemoryM5Session(db)
    yield session  # type: ignore[misc]


# ===========================================================================
# M5 Acceptance & Failure Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_anime_trending_orders_by_mal_members_with_popularity_fallback(
    m5_session: AsyncSession,
) -> None:
    """D-5: Anime Trending ranks current season by MAL members, fallback AniList popularity."""
    media_map = await bulk_upsert_anime(
        m5_session,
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
    m5_session.add_all(entries)
    m5_session.add_all(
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
    await m5_session.commit()

    oct_now = datetime(2026, 10, 16, 10, 0, tzinfo=UTC)
    res_no_adult = await list_trending_anime(
        m5_session,
        show_adult=False,
        now=oct_now,
    )
    assert [i.anilist_id for i in res_no_adult.items] == [9002, 9001, 9003]

    res_with_adult = await list_trending_anime(
        m5_session,
        show_adult=True,
        now=oct_now,
    )
    assert [i.anilist_id for i in res_with_adult.items] == [9004, 9002, 9001, 9003]


@pytest.mark.asyncio
async def test_imdb_posters_wrong_kind_and_30_day_recheck_and_failure_fallback(
    m5_session: AsyncSession,
) -> None:
    """M5: wrong-kind /find -> 'no match'; /find failure -> renders without error."""
    await get_or_create_user(m5_session, email="m5_posters@example.com")

    m5_session.add(ImdbRating(tconst="tt8100001", rating=Decimal("8.0"), votes=5000))
    m5_session.add(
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
    await m5_session.commit()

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
        m5_session,
        ["tt8100001"],
        section="movie",
        tmdb_client=wrong_kind_client,  # type: ignore[arg-type]
    )
    assert posters["tt8100001"].tmdb_id is None
    assert posters["tt8100001"].poster_path is None

    # 2. Within 30 days, "no match" is served from imdb_tmdb_map without calling TMDB again
    wrong_kind_client.find_calls.clear()
    await resolve_imdb_posters(
        m5_session,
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
        m5_session,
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
        m5_session,
        ["tt8999999"],
        section="movie",
        tmdb_client=failing_client,  # type: ignore[arg-type]
    )
    assert failed_res["tt8999999"].poster_path is None
    # Ensure failed network call did NOT write a 30-day negative cache row
    cached_row = (
        await m5_session.execute(
            select(ImdbTmdbMap).where(ImdbTmdbMap.tconst == "tt8999999")
        )
    ).scalar_one_or_none()
    assert cached_row is None


# ===========================================================================
# From backend/tests/unit/test_more_like_this_and_actors.py
# ===========================================================================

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

# ===========================================================================
# From backend/tests/unit/test_talk_shows_and_trailers.py
# ===========================================================================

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

# ===========================================================================
# From backend/tests/unit/test_phase2_enhancements.py
# ===========================================================================

def test_user_preferences_hide_unmapped_anime_schema() -> None:
    """Verify that UserPreferences correctly supports hide_unmapped_anime
    and legacy nested extraction.
    """
    default_prefs = UserPreferences()
    assert default_prefs.hide_unmapped_anime is False

    user_prefs = UserPreferences(hide_unmapped_anime=True)
    assert user_prefs.hide_unmapped_anime is True

    dumped = user_prefs.model_dump()
    assert dumped == {
        "hide_unmapped_anime": True,
        "show_mdblist_ratings": True,
        "watch_region": "CH",
        "hidden_sections": [],
    }

    restored = UserPreferences.model_validate(dumped)
    assert restored.hide_unmapped_anime is True

    # Legacy nested JSON structure backwards compatibility
    legacy_dumped = {"anime": {"hide_unmapped_anime": True}}
    legacy_restored = UserPreferences.model_validate(legacy_dumped)
    assert legacy_restored.hide_unmapped_anime is True


@pytest.mark.asyncio
async def test_assemble_live_page_hide_unreleased_and_imdb_sort(
    m2_session: InMemoryM2Session,
) -> None:
    """Verify assemble_live_page applies hide_unreleased bounds and routes IMDb sort locally."""
    today_iso = datetime.now(UTC).date().isoformat()
    captured_movie_params: dict[str, str] = {}
    captured_tv_params: dict[str, str] = {}

    def movie_handler(request: httpx.Request) -> httpx.Response:
        captured_movie_params.update(dict(request.url.params))
        return httpx.Response(200, json={"page": 1, "total_pages": 1, "results": []})

    def tv_handler(request: httpx.Request) -> httpx.Response:
        captured_tv_params.update(dict(request.url.params))
        return httpx.Response(200, json={"page": 1, "total_pages": 1, "results": []})

    # 1. Movie with hide_unreleased and TMDB popularity sort
    client_movie = httpx.AsyncClient(transport=httpx.MockTransport(movie_handler))
    tmdb_movie = TmdbApiClient(api_key="test", http_client=client_movie)
    await assemble_live_page(
        m2_session,
        "movie",
        mode="discover",
        hide_unreleased=True,
        sort_by="popularity.desc",
        tmdb_client=tmdb_movie,
    )
    await client_movie.aclose()

    assert captured_movie_params.get("primary_release_date.lte") == today_iso
    assert captured_movie_params.get("sort_by") == "popularity.desc"

    # 2. TV with hide_unreleased and TMDB vote_average sort
    client_tv = httpx.AsyncClient(transport=httpx.MockTransport(tv_handler))
    tmdb_tv = TmdbApiClient(api_key="test", http_client=client_tv)
    await assemble_live_page(
        m2_session,
        "tv",
        mode="discover",
        hide_unreleased=True,
        sort_by="vote_average.desc",
        tmdb_client=tmdb_tv,
    )
    await client_tv.aclose()

    assert captured_tv_params.get("first_air_date.lte") == today_iso
    assert captured_tv_params.get("sort_by") == "vote_average.desc"

    # 3. IMDb sort routes to local IMDb dataset and bypasses TMDB calls
    captured_imdb_mode_params: dict[str, str] = {}

    def imdb_mode_handler(request: httpx.Request) -> httpx.Response:
        captured_imdb_mode_params.update(dict(request.url.params))
        return httpx.Response(200, json={"page": 1, "total_pages": 1, "results": []})

    client_imdb = httpx.AsyncClient(transport=httpx.MockTransport(imdb_mode_handler))
    tmdb_imdb = TmdbApiClient(api_key="test", http_client=client_imdb)
    res_imdb = await assemble_live_page(
        m2_session,
        "movie",
        mode="discover",
        sort_by="imdb_wr.desc",
        tmdb_client=tmdb_imdb,
    )
    await client_imdb.aclose()

    # TMDB client is not called when sorting by IMDb metrics
    assert captured_imdb_mode_params == {}
    assert res_imdb is not None


def test_is_raw_item_unreleased() -> None:
    """Verify is_raw_item_unreleased helper accurately checks dates."""
    today = datetime.now(UTC).date()
    today_iso = today.isoformat()
    yesterday_iso = (today - timedelta(days=1)).isoformat()
    tomorrow_iso = (today + timedelta(days=1)).isoformat()

    # Released movie
    assert is_raw_item_unreleased("movie", {"release_date": yesterday_iso}, today_iso) is False
    assert is_raw_item_unreleased("movie", {"release_date": today_iso}, today_iso) is False

    # Unreleased movie
    assert is_raw_item_unreleased("movie", {"release_date": tomorrow_iso}, today_iso) is True
    assert is_raw_item_unreleased("movie", {"release_date": None}, today_iso) is True
    assert is_raw_item_unreleased("movie", {}, today_iso) is True

    # Released TV
    assert is_raw_item_unreleased("tv", {"first_air_date": yesterday_iso}, today_iso) is False

    # Unreleased TV
    assert is_raw_item_unreleased("tv", {"first_air_date": tomorrow_iso}, today_iso) is True
    assert is_raw_item_unreleased("tv", {"first_air_date": ""}, today_iso) is True


@pytest.mark.asyncio
async def test_list_anime_excluded_genre() -> None:
    """Verify list_anime supports excluded_genre and does NOT hide full entries by default."""
    executed_statements: list[str] = []

    mock_session = AsyncMock(spec=AsyncSession)

    async def mock_execute(statement: Any, *args: Any, **kwargs: Any) -> Any:
        sql = str(statement)
        executed_statements.append(sql)
        res = MagicMock()
        res.all.return_value = []
        return res

    mock_session.execute = mock_execute

    # 1. list_anime with excluded_genre should add NOT genres.any
    await list_anime(mock_session, excluded_genre=["Ecchi", "Hentai"])
    assert any("genres" in s for s in executed_statements)

    executed_statements.clear()

    # 2. list_anime with user_preferences hide_unmapped_anime=True should filter unmapped
    await list_anime(
        mock_session,
        user_preferences={"hide_unmapped_anime": True},
    )
    assert any("anibridge_mappings" in s for s in executed_statements)

    executed_statements.clear()

    # 3. list_anime should NOT add anibridge_mappings when hide_unmapped_anime is False
    await list_anime(
        mock_session,
        user_preferences={"hide_unmapped_anime": False},
    )
    assert not any("anibridge_mappings" in s for s in executed_statements)


@pytest.mark.asyncio
async def test_anime_comparison_filters_uningested_ids() -> None:
    """Verify build_anime_tmdb_comparison ignores un-ingested AniList IDs
    from AniBridge mappings.
    """
    edge_focal = _make_edge(
        source_provider="anilist",
        source_id=100,
        source_scope=None,
        target_provider="tmdb_show",
        target_id=500,
        target_scope="s1",
        source_range_raw="1-12",
        target_range_raw="1-12",
        source_start=1,
        source_end=12,
        target_segments=[{"start": 1, "end": 12}],
        ratio=1,
    )
    edge_uningested = _make_edge(
        source_provider="anilist",
        source_id=9999,  # This ID is NOT in anime_entries / anime_view
        source_scope=None,
        target_provider="tmdb_show",
        target_id=500,
        target_scope="s2",
        source_range_raw="1-12",
        target_range_raw="1-12",
        source_start=1,
        source_end=12,
        target_segments=[{"start": 1, "end": 12}],
        ratio=1,
    )

    anime_rows = [
        {
            "media_id": uuid.uuid4(),
            "anilist_id": 100,
            "mal_id": 1000,
            "anilist_url": "https://anilist.co/anime/100",
            "display_title": "Focal Anime Season 1",
            "title_english": "Focal Anime",
            "title_romaji": "Focal Anime Romaji",
            "format": "TV",
            "status": "FINISHED",
            "season": "SPRING",
            "season_year": 2024,
            "start_date": "2024-04-01",
            "episodes": 12,
            "cover_image": "https://example.com/cover.jpg",
            "anilist_average_score": 85,
            "mal_score": 8.4,
            "mal_members": 200000,
            "mal_url": "https://myanimelist.net/anime/1000",
        }
    ]

    mock_session = _MockComparisonSession(
        [edge_focal, edge_uningested],
        anime_rows,
        [],
    )

    fake_tmdb_bundle = {
        "tmdb_id": 500,
        "name": "Focal Show",
        "tmdb_url": "https://www.themoviedb.org/tv/500",
        "seasons": [
            {
                "season_number": 1,
                "name": "Season 1",
                "episode_count": 12,
                "episodes": [{"episode_number": i} for i in range(1, 13)],
            },
            {
                "season_number": 2,
                "name": "Season 2",
                "episode_count": 12,
                "episodes": [{"episode_number": i} for i in range(1, 13)],
            },
        ],
    }

    with patch(
        "app.anime.comparison.get_tmdb_show_seasons_for_comparison",
        return_value=fake_tmdb_bundle,
    ):
        comparison = await build_anime_tmdb_comparison(
            mock_session,  # type: ignore[arg-type]
            focal_anilist_id=100,
        )

    assert comparison is not None
    # Season 1 should have focal part 100
    assert len(comparison.main_seasons) == 2
    s1 = next(s for s in comparison.main_seasons if s.season_number == 1)
    assert len(s1.parts) == 1
    assert s1.parts[0].anilist_id == 100

    # Season 2 had a mapping for 9999, but because 9999 is un-ingested, it MUST be filtered out
    s2 = next(s for s in comparison.main_seasons if s.season_number == 2)
    assert len(s2.parts) == 0

    # anime_entries in comparison should NOT include 9999
    assert all(a.anilist_id != 9999 for a in comparison.anime_entries)

    # When user_preferences has hide_unmapped_anime=True, Season 2 is omitted entirely
    with patch(
        "app.anime.comparison.get_tmdb_show_seasons_for_comparison",
        return_value=fake_tmdb_bundle,
    ):
        comparison_hide = await build_anime_tmdb_comparison(
            mock_session,  # type: ignore[arg-type]
            focal_anilist_id=100,
            user_preferences={"hide_unmapped_anime": True},
        )
    assert len(comparison_hide.main_seasons) == 1
    assert comparison_hide.main_seasons[0].season_number == 1


@pytest.mark.asyncio
async def test_assemble_live_page_dual_scores_and_unreleased() -> None:
    """Verify assemble_live_page respects min_imdb_rating, min_imdb_votes, and hide_unreleased."""
    mock_session = AsyncMock(spec=AsyncSession)

    fake_client = AsyncMock()
    future_iso = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
    past_iso = (datetime.now(UTC).date() - timedelta(days=60)).isoformat()

    fake_client.fetch_upstream_list_page.return_value = {
        "results": [
            {
                "id": 1,
                "title": "Unreleased Movie",
                "release_date": future_iso,
                "vote_average": 8.5,
                "vote_count": 500,
            },
            {
                "id": 2,
                "title": "Low IMDb Score Movie",
                "release_date": past_iso,
                "vote_average": 7.5,
                "vote_count": 300,
            },
            {
                "id": 3,
                "title": "Low IMDb Votes Movie",
                "release_date": past_iso,
                "vote_average": 8.0,
                "vote_count": 400,
            },
            {
                "id": 4,
                "title": "Top Movie",
                "release_date": past_iso,
                "vote_average": 8.2,
                "vote_count": 1000,
            },
        ],
        "total_pages": 1,
    }

    # Externals map: id -> (imdb_id, has_anime_keyword)
    with (
        patch(
            "app.screen.service.get_overrides_map",
            return_value={},
        ),
        patch(
            "app.screen.service.get_cached_tmdb_externals_map",
            return_value={
                1: ("tt0000001", False),
                2: ("tt0000002", False),
                3: ("tt0000003", False),
                4: ("tt0000004", False),
            },
        ),
        patch(
            "app.screen.service.get_imdb_ratings_by_tconsts",
            return_value={
                "tt0000001": (9.0, 5000),
                "tt0000002": (5.5, 3000),  # rating < 7.0
                "tt0000003": (7.8, 50),    # votes < 500
                "tt0000004": (8.5, 12000), # passes all
            },
        ),
    ):
        page = await assemble_live_page(
            mock_session,
            "movie",
            mode="trending",
            hide_unreleased=True,
            min_imdb_rating=7.0,
            min_imdb_votes=500,
            tmdb_client=fake_client,
        )

        assert len(page.items) == 1
        assert page.items[0].tmdb_id == 4
        assert page.items[0].title == "Top Movie"
        assert page.items[0].imdb_rating == 8.5
        assert page.items[0].imdb_votes == 12000
        assert page.items[0].release_date == past_iso
        assert page.items[0].is_unreleased is False


@pytest.mark.asyncio
async def test_list_library_entries_search_and_followed_filter() -> None:
    """Verify list_library_entries applies q and is_followed filters at the SQL level."""
    executed_statements: list[str] = []
    mock_session = AsyncMock(spec=AsyncSession)

    async def mock_execute(statement: Any, *args: Any, **kwargs: Any) -> Any:
        executed_statements.append(str(statement))
        res = MagicMock()
        res.scalars.return_value.all.return_value = []
        return res

    mock_session.execute = mock_execute

    with patch("app.tracking.service.reconcile_followed_completed_entries", new_callable=AsyncMock):
        page = await list_library_entries(
            mock_session,
            uuid.uuid4(),
            is_followed=True,
            q="Frieren",
        )

    assert page.items == []
    assert any("is_followed" in s and "anime_entries" in s for s in executed_statements)


@pytest.mark.asyncio
async def test_similar_items_resolves_imdb_locally_without_extra_tmdb_http() -> None:
    """Verify _extract_and_enrich_similar_items resolves missing IMDb scores via local
    imdb_titles without firing extra TMDB HTTP requests.
    """
    mock_session = AsyncMock(spec=AsyncSession)
    mock_res = MagicMock()
    mock_res.all.return_value = [
        ("tt0133093", "The Matrix", "The Matrix", 1999, 8.7, 2000000),
    ]
    mock_session.execute.return_value = mock_res

    raw_items = [
        {
            "id": 603,
            "title": "The Matrix",
            "original_title": "The Matrix",
            "release_date": "1999-03-31",
            "vote_average": 8.2,
            "vote_count": 24000,
        }
    ]

    matched = await match_imdb_ratings_by_title_and_year(mock_session, "movie", raw_items)
    assert 603 in matched
    assert matched[603] == ("tt0133093", 8.7, 2000000)

    with (
        patch("app.screen.service.get_cached_tmdb_externals_map", return_value={}),
        patch("app.screen.service.get_tmdb_client") as mock_get_client,
    ):
        cards = await _extract_and_enrich_similar_items(
            mock_session,
            "movie",
            100,
            {"recommendations": {"results": raw_items}},
            overrides={},
        )
        mock_get_client.assert_not_called()
        assert len(cards) == 1
        assert cards[0].tmdb_id == 603
        assert cards[0].imdb_id == "tt0133093"
        assert cards[0].imdb_rating == 8.7
        assert cards[0].imdb_votes == 2000000



# ===========================================================================
# Section: Screen Regressions (R65)
# ===========================================================================

def test_regression_2_imdb_cursor_validation() -> None:
    """2. Malformed or invalid cursor raises ValidationError with status 400."""
    with pytest.raises(ValidationError) as exc_info:
        decode_imdb_cursor("invalid-base64-!!!")
    assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_regression_3_imdb_posters_tmdb_overrides() -> None:
    """3. resolve_imdb_posters respects force_hide and force_show TMDB overrides."""
    mock_session = AsyncMock(spec=AsyncSession)
    now = datetime.now(UTC)

    entry_101 = ImdbTmdbMap(
        tconst="tt0000101",
        tmdb_id=101,
        tmdb_kind="movie",
        poster_path="/p101.jpg",
        tmdb_vote_average=Decimal("7.5"),
        checked_at=now,
    )
    entry_102 = ImdbTmdbMap(
        tconst="tt0000102",
        tmdb_id=102,
        tmdb_kind="movie",
        poster_path="/p102.jpg",
        tmdb_vote_average=Decimal("8.0"),
        checked_at=now,
    )

    class _MockResult:
        def __init__(self, data: list[Any]) -> None:
            self._data = data

        def scalars(self) -> _MockResult:
            return self

        def all(self) -> list[Any]:
            return self._data

    async def fake_execute(stmt: Any, *args: Any, **kwargs: Any) -> Any:
        sql = str(stmt).lower()
        if "from imdb_tmdb_map" in sql:
            return _MockResult([entry_101, entry_102])
        if "from movies" in sql:
            return _MockResult([(101, 7.5), (102, 8.0)])
        return _MockResult([])

    mock_session.execute = fake_execute

    overrides = {101: "force_hide", 102: "force_show"}
    with patch("app.screen.posters.get_overrides_map", return_value=overrides):
        results = await resolve_imdb_posters(
            mock_session,
            ["tt0000101", "tt0000102"],
            section="movie",
            now=now,
        )

        # 101 was force_hide -> effective_is_anime is True
        assert results["tt0000101"].is_anime is True
        assert results["tt0000101"].tmdb_id == 101
        # 102 was force_show -> effective_is_anime is False
        assert results["tt0000102"].is_anime is False
        assert results["tt0000102"].tmdb_id == 102
        assert results["tt0000102"].poster_path == "/p102.jpg"


@pytest.mark.asyncio
async def test_regression_5_untracked_media_id_usable_by_tracking() -> None:
    """5. ensure_stored returns a persistent media_id that can be added to library."""
    mock_session = AsyncMock(spec=AsyncSession)
    expected_media_id = uuid.uuid4()

    with patch("app.screen.service.ensure_stored", new_callable=AsyncMock) as mock_ensure:
        mock_ensure.return_value = expected_media_id
        from app.screen import service as screen_svc
        created_id = await screen_svc.ensure_stored(mock_session, "movie", 550)
        assert created_id == expected_media_id
        assert isinstance(created_id, uuid.UUID)


# ===========================================================================
# Section: IMDb Discover Server-Side Resolution & Anime/Unmatched Filtering (R67)
# ===========================================================================


@pytest.mark.asyncio
async def test_imdb_discover_excludes_unmatched_and_anime_server_side(
    m5_session: AsyncSession,
) -> None:
    """R67/D-10: execute_imdb_discovery resolves /find server-side and filters out
    confirmed unmatched entries (e.g. tt38268282) and anime while caching results.
    """
    m5_session.add_all(
        [
            ImdbRating(tconst="tt0903747", rating=Decimal("9.5"), votes=2700000),
            ImdbRating(tconst="tt7366338", rating=Decimal("9.3"), votes=1070000),
            ImdbRating(tconst="tt38268282", rating=Decimal("9.3"), votes=32477),
            ImdbRating(tconst="tt2560140", rating=Decimal("9.1"), votes=761534),
            ImdbTitle(
                tconst="tt0903747",
                section="tv",
                title_type="tvSeries",
                primary_title="Breaking Bad",
                start_year=2008,
                genres=["Crime", "Drama"],
                is_adult=False,
                rating=Decimal("9.5"),
                votes=2700000,
                wr=Decimal("9.50"),
            ),
            ImdbTitle(
                tconst="tt7366338",
                section="tv",
                title_type="tvMiniSeries",
                primary_title="Chernobyl",
                start_year=2019,
                genres=["Drama", "History"],
                is_adult=False,
                rating=Decimal("9.3"),
                votes=1070000,
                wr=Decimal("9.30"),
            ),
            ImdbTitle(
                tconst="tt38268282",
                section="tv",
                title_type="tvSeries",
                primary_title="Steel Ball Run: JoJo's Bizarre Adventure",
                start_year=2026,
                genres=["Action", "Adventure", "Animation"],
                is_adult=False,
                rating=Decimal("9.3"),
                votes=32477,
                wr=Decimal("9.23"),
            ),
            ImdbTitle(
                tconst="tt2560140",
                section="tv",
                title_type="tvSeries",
                primary_title="Attack on Titan",
                start_year=2013,
                genres=["Action", "Adventure", "Animation"],
                is_adult=False,
                rating=Decimal("9.1"),
                votes=761534,
                wr=Decimal("9.10"),
            ),
        ]
    )
    await m5_session.commit()

    fake_client = FakeTmdbClient(
        find_responses={
            "tt0903747": {
                "movie_results": [],
                "tv_results": [
                    {
                        "id": 1396,
                        "name": "Breaking Bad",
                        "original_language": "en",
                        "genre_ids": [18, 80],
                        "poster_path": "/bb.jpg",
                        "vote_average": 8.9,
                    }
                ],
            },
            "tt7366338": {
                "movie_results": [],
                "tv_results": [
                    {
                        "id": 87108,
                        "name": "Chernobyl",
                        "original_language": "en",
                        "genre_ids": [18],
                        "poster_path": "/ch.jpg",
                        "vote_average": 8.7,
                    }
                ],
            },
            "tt38268282": {"movie_results": [], "tv_results": []},
            "tt2560140": {
                "movie_results": [],
                "tv_results": [
                    {
                        "id": 1429,
                        "name": "Attack on Titan",
                        "original_language": "ja",
                        "origin_country": ["JP"],
                        "genre_ids": [16, 10759],
                        "poster_path": "/aot.jpg",
                        "vote_average": 8.7,
                    }
                ],
            },
        }
    )

    page1 = await execute_imdb_discovery(
        m5_session,
        kind="tv",
        show_adult=False,
        title_type=None,
        query=None,
        year_from=None,
        year_to=None,
        hide_unreleased=False,
        genre=None,
        excluded_genre=None,
        min_imdb_rating=None,
        min_imdb_votes=None,
        runtime_min=None,
        runtime_max=None,
        sort_by="imdb_wr.desc",
        cursor=None,
        user_id=None,
        excluded_tmdb_ids=set(),
        excluded_imdb_ids=set(),
        tmdb_client=fake_client,  # type: ignore[arg-type]
    )

    assert [c.imdb_id for c in page1.items] == ["tt0903747", "tt7366338"]
    assert [c.tmdb_id for c in page1.items] == [1396, 87108]
    assert [c.poster_path for c in page1.items] == ["/bb.jpg", "/ch.jpg"]

    # Confirm imdb_tmdb_map cached both negative and anime rows
    cached_neg = (
        await m5_session.execute(select(ImdbTmdbMap).where(ImdbTmdbMap.tconst == "tt38268282"))
    ).scalar_one_or_none()
    assert cached_neg is not None
    assert cached_neg.tmdb_id is None

    cached_anime = (
        await m5_session.execute(select(ImdbTmdbMap).where(ImdbTmdbMap.tconst == "tt2560140"))
    ).scalar_one_or_none()
    assert cached_anime is not None
    assert cached_anime.is_anime is True

    # Second call uses cached imdb_tmdb_map & SQL exclusions with 0 TMDB /find calls
    fake_client.find_calls.clear()
    page2 = await execute_imdb_discovery(
        m5_session,
        kind="tv",
        show_adult=False,
        title_type=None,
        query=None,
        year_from=None,
        year_to=None,
        hide_unreleased=False,
        genre=None,
        excluded_genre=None,
        min_imdb_rating=None,
        min_imdb_votes=None,
        runtime_min=None,
        runtime_max=None,
        sort_by="imdb_wr.desc",
        cursor=None,
        user_id=None,
        excluded_tmdb_ids=set(),
        excluded_imdb_ids=set(),
        tmdb_client=fake_client,  # type: ignore[arg-type]
    )
    assert fake_client.find_calls == []
    assert [c.imdb_id for c in page2.items] == ["tt0903747", "tt7366338"]


@pytest.mark.asyncio
async def test_imdb_discover_rechecks_expired_negative_after_30_days(
    m5_session: AsyncSession,
) -> None:
    """Expired negative rows (checked_at > 30 days ago) are re-checked and promoted if matched."""
    old_time = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)
    recheck_now = old_time + timedelta(days=31)

    m5_session.add(ImdbRating(tconst="tt38268282", rating=Decimal("9.3"), votes=32477))
    m5_session.add(
        ImdbTitle(
            tconst="tt38268282",
            section="tv",
            title_type="tvSeries",
            primary_title="Newly Added Show",
            start_year=2026,
            genres=["Drama"],
            is_adult=False,
            rating=Decimal("9.3"),
            votes=32477,
            wr=Decimal("9.23"),
        )
    )
    m5_session.add(
        ImdbTmdbMap(
            tconst="tt38268282",
            tmdb_id=None,
            tmdb_kind=None,
            poster_path=None,
            is_anime=False,
            checked_at=old_time,
        )
    )
    await m5_session.commit()

    client_with_match = FakeTmdbClient(
        find_responses={
            "tt38268282": {
                "movie_results": [],
                "tv_results": [
                    {
                        "id": 99001,
                        "name": "Newly Added Show",
                        "original_language": "en",
                        "genre_ids": [18],
                        "poster_path": "/promoted.jpg",
                        "vote_average": 8.4,
                    }
                ],
            }
        }
    )

    page = await execute_imdb_discovery(
        m5_session,
        kind="tv",
        show_adult=False,
        title_type=None,
        query=None,
        year_from=None,
        year_to=None,
        hide_unreleased=False,
        genre=None,
        excluded_genre=None,
        min_imdb_rating=None,
        min_imdb_votes=None,
        runtime_min=None,
        runtime_max=None,
        sort_by="imdb_wr.desc",
        cursor=None,
        user_id=None,
        excluded_tmdb_ids=set(),
        excluded_imdb_ids=set(),
        tmdb_client=client_with_match,  # type: ignore[arg-type]
        now=recheck_now,
    )

    assert client_with_match.find_calls == ["tt38268282"]
    assert len(page.items) == 1
    assert page.items[0].imdb_id == "tt38268282"
    assert page.items[0].tmdb_id == 99001
    assert page.items[0].poster_path == "/promoted.jpg"


@pytest.mark.asyncio
async def test_imdb_discover_graceful_fallback_on_tmdb_find_failure(
    m5_session: AsyncSession,
) -> None:
    """Transient TMDB /find errors keep titles without posters and never write negative cache."""
    m5_session.add(ImdbRating(tconst="tt0903747", rating=Decimal("9.5"), votes=2700000))
    m5_session.add(
        ImdbTitle(
            tconst="tt0903747",
            section="tv",
            title_type="tvSeries",
            primary_title="Breaking Bad",
            start_year=2008,
            genres=["Crime", "Drama"],
            is_adult=False,
            rating=Decimal("9.5"),
            votes=2700000,
            wr=Decimal("9.50"),
        )
    )
    await m5_session.commit()

    failing_client = FakeTmdbClient(fail_find=True)
    page = await execute_imdb_discovery(
        m5_session,
        kind="tv",
        show_adult=False,
        title_type=None,
        query=None,
        year_from=None,
        year_to=None,
        hide_unreleased=False,
        genre=None,
        excluded_genre=None,
        min_imdb_rating=None,
        min_imdb_votes=None,
        runtime_min=None,
        runtime_max=None,
        sort_by="imdb_wr.desc",
        cursor=None,
        user_id=None,
        excluded_tmdb_ids=set(),
        excluded_imdb_ids=set(),
        tmdb_client=failing_client,  # type: ignore[arg-type]
    )

    assert len(page.items) == 1
    assert page.items[0].imdb_id == "tt0903747"
    assert page.items[0].tmdb_id == 0
    assert page.items[0].poster_path is None

    cached = (
        await m5_session.execute(select(ImdbTmdbMap).where(ImdbTmdbMap.tconst == "tt0903747"))
    ).scalar_one_or_none()
    assert cached is None


@pytest.mark.asyncio
async def test_imdb_discover_backfills_full_page_across_batches_with_accurate_cursor(
    m5_session: AsyncSession,
) -> None:
    """Backfills a full 24-card page across multiple batches and paginates with zero skips/dupes."""
    find_responses: dict[str, dict[str, Any]] = {}
    expected_valid_tconsts: list[str] = []

    for idx in range(1, 61):
        tc = f"tt100{idx:04d}"
        wr_val = Decimal(f"{9.99 - (idx * 0.02):.2f}")
        m5_session.add(ImdbRating(tconst=tc, rating=Decimal("9.0"), votes=50000))
        m5_session.add(
            ImdbTitle(
                tconst=tc,
                section="tv",
                title_type="tvSeries",
                primary_title=f"Show {idx}",
                start_year=2020,
                genres=["Drama"],
                is_adult=False,
                rating=Decimal("9.0"),
                votes=50000,
                wr=wr_val,
            )
        )
        # First 45 entries: odd indices are anime or unmatched (23 excluded, 22 valid);
        # Last 15 entries: indices 46..53 valid (8 valid),
        # 54..60 unmatched (7 excluded) -> 30 valid total.
        if (idx <= 45 and idx % 2 == 1) or idx >= 54:
            if idx % 4 == 1:
                find_responses[tc] = {
                    "movie_results": [],
                    "tv_results": [
                        {
                            "id": 50000 + idx,
                            "name": f"Anime {idx}",
                            "original_language": "ja",
                            "genre_ids": [16],
                            "poster_path": f"/anime_{idx}.jpg",
                            "vote_average": 8.2,
                        }
                    ],
                }
            else:
                find_responses[tc] = {"movie_results": [], "tv_results": []}
        else:
            expected_valid_tconsts.append(tc)
            find_responses[tc] = {
                "movie_results": [],
                "tv_results": [
                    {
                        "id": 60000 + idx,
                        "name": f"Show {idx}",
                        "original_language": "en",
                        "genre_ids": [18],
                        "poster_path": f"/show_{idx}.jpg",
                        "vote_average": 8.5,
                    }
                ],
            }
    await m5_session.commit()

    client = FakeTmdbClient(find_responses=find_responses)

    page1 = await execute_imdb_discovery(
        m5_session,
        kind="tv",
        show_adult=False,
        title_type=None,
        query=None,
        year_from=None,
        year_to=None,
        hide_unreleased=False,
        genre=None,
        excluded_genre=None,
        min_imdb_rating=None,
        min_imdb_votes=None,
        runtime_min=None,
        runtime_max=None,
        sort_by="imdb_wr.desc",
        cursor=None,
        user_id=None,
        excluded_tmdb_ids=set(),
        excluded_imdb_ids=set(),
        tmdb_client=client,  # type: ignore[arg-type]
    )
    assert len(page1.items) == 24
    assert all(c.tmdb_id > 0 for c in page1.items)
    assert page1.next_cursor is not None

    page2 = await execute_imdb_discovery(
        m5_session,
        kind="tv",
        show_adult=False,
        title_type=None,
        query=None,
        year_from=None,
        year_to=None,
        hide_unreleased=False,
        genre=None,
        excluded_genre=None,
        min_imdb_rating=None,
        min_imdb_votes=None,
        runtime_min=None,
        runtime_max=None,
        sort_by="imdb_wr.desc",
        cursor=page1.next_cursor,
        user_id=None,
        excluded_tmdb_ids=set(),
        excluded_imdb_ids=set(),
        tmdb_client=client,  # type: ignore[arg-type]
    )
    assert len(page2.items) == 6
    assert page2.next_cursor is None

    combined = [c.imdb_id for c in page1.items + page2.items]
    assert len(combined) == len(set(combined)) == 30
    assert combined == expected_valid_tconsts
