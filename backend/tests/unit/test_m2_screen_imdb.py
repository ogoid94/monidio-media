"""M2 (TMDB + IMDb) Acceptance, Failure, and Memory Test Suite."""

from __future__ import annotations

import asyncio
import tracemalloc
import uuid
from collections import namedtuple
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.responses import RedirectResponse

from app.catalog.models import Media
from app.catalog.service import get_or_create as catalog_get_or_create
from app.ingestion.imdb.job import compute_weighted_rating, run_imdb_refresh
from app.ingestion.models import IngestionRun
from app.screen.client import ANIMATION_GENRE_ID, TmdbApiClient
from app.screen.models import (
    Episode,
    ImdbEpisode,
    ImdbRating,
    ImdbTitle,
    Movie,
    Season,
    Show,
    TmdbExternal,
    TmdbOverride,
)
from app.screen.router import get_tv_season_entry, get_tv_show_entry
from app.screen.service import (
    _apply_imdb_keyset,
    _coerce_imdb_cursor_value,
    assemble_live_page,
    decode_imdb_cursor,
    decode_live_cursor,
    encode_imdb_cursor,
    ensure_stored,
    filter_anime,
    get_anibridge_anilist_id_for_tmdb,
    get_anibridge_mapped_show_ids,
    get_season_detail,
    get_show_detail,
    map_tmdb_genre_to_imdb,
)
from app.users.models import User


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


def test_build_tmdb_discover_params_multi_genre_and_runtime() -> None:
    """Verify multi-genre, runtime min/max discover param generation."""
    from app.screen.service import _build_tmdb_discover_params

    params = _build_tmdb_discover_params(
        "movie",
        genre=["Action", "Science Fiction"],
        runtime_min=90,
        runtime_max=150,
        year_from=2000,
        year_to=2024,
    )
    assert params["with_genres"] == "28,878"
    assert params["with_runtime.gte"] == 90
    assert params["with_runtime.lte"] == 150
    assert params["primary_release_date.gte"] == "2000-01-01"
    assert params["primary_release_date.lte"] == "2024-12-31"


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


def test_imdb_keyset_cursor_encoding_and_coercion() -> None:
    """Verify IMDb keyset cursor encoding, decoding, and coercion."""
    cursor_desc = encode_imdb_cursor("wr", "desc", 8.45, "tt1234567")
    sort_fld, sort_dir, val, tconst = decode_imdb_cursor(cursor_desc)
    assert sort_fld == "wr"
    assert sort_dir == "desc"
    assert val == 8.45
    assert tconst == "tt1234567"
    assert _coerce_imdb_cursor_value("wr", val) == Decimal("8.45")

    cursor_asc = encode_imdb_cursor("votes", "asc", 50000, "tt7654321")
    sort_fld, sort_dir, val, tconst = decode_imdb_cursor(cursor_asc)
    assert sort_fld == "votes"
    assert sort_dir == "asc"
    assert val == 50000
    assert _coerce_imdb_cursor_value("votes", val) == 50000

    # Year cursor
    cursor_year = encode_imdb_cursor("year", "desc", 2024, "tt0000001")
    _, _, y_val, _ = decode_imdb_cursor(cursor_year)
    assert y_val == 2024
    assert _coerce_imdb_cursor_value("year", y_val) == 2024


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


def test_imdb_keyset_sort_direction_and_null_handling() -> None:
    """Verify _apply_imdb_keyset handles NULLs in asc and tie-breaker in desc/asc."""
    import sqlalchemy as sa
    from sqlalchemy.dialects import postgresql

    base_stmt = sa.select(ImdbTitle)

    # 1. Ascending sort includes IS NULL in the predicate
    stmt_asc = _apply_imdb_keyset(
        base_stmt,
        ImdbTitle.rating,
        Decimal("7.5"),
        "tt0000001",
        sort_dir="asc",
    )
    compiled_asc = str(stmt_asc.compile(dialect=postgresql.dialect()))
    assert "IS NULL" in compiled_asc
    assert "rating >" in compiled_asc or "rating >=" in compiled_asc or "rating > " in compiled_asc
    assert "tconst >" in compiled_asc

    # 2. Descending sort includes IS NULL and tie-breaker
    stmt_desc = _apply_imdb_keyset(
        base_stmt,
        ImdbTitle.votes,
        50000,
        "tt0000002",
        sort_dir="desc",
    )
    compiled_desc = str(stmt_desc.compile(dialect=postgresql.dialect()))
    assert "IS NULL" in compiled_desc
    assert "votes <" in compiled_desc
    assert "tconst >" in compiled_desc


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
    """Verify _is_map_entry_fresh requires tmdb_vote_average for positive matches."""
    from datetime import UTC, datetime, timedelta
    from decimal import Decimal

    from app.discovery.service import _is_map_entry_fresh
    from app.screen.models import ImdbTmdbMap

    now = datetime.now(UTC)

    # 1. Positive match with tmdb_vote_average -> Fresh
    fresh_entry = ImdbTmdbMap(
        tconst="tt0111161",
        tmdb_id=278,
        tmdb_vote_average=Decimal("8.70"),
        checked_at=now,
    )
    assert _is_map_entry_fresh(fresh_entry, now) is True

    # 2. Positive match without tmdb_vote_average -> Stale (needs backfill)
    stale_entry = ImdbTmdbMap(
        tconst="tt0111161",
        tmdb_id=278,
        tmdb_vote_average=None,
        checked_at=now,
    )
    assert _is_map_entry_fresh(stale_entry, now) is False

    # 3. Negative match within 30 days -> Fresh
    recent_negative = ImdbTmdbMap(
        tconst="tt9999999",
        tmdb_id=None,
        checked_at=now - timedelta(days=10),
    )
    assert _is_map_entry_fresh(recent_negative, now) is True

    # 4. Negative match older than 30 days -> Stale
    old_negative = ImdbTmdbMap(
        tconst="tt9999999",
        tmdb_id=None,
        checked_at=now - timedelta(days=31),
    )
    assert _is_map_entry_fresh(old_negative, now) is False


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
