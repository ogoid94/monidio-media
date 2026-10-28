"""M1 Anime Data Acceptance and Failure Tests."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy.dialects.postgresql.dml import Insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.dml import Delete, Update

from app.anime.models import AnimeEntry, AnimeRecommendation, AnimeTag, MalStat
from app.anime.service import decode_cursor, encode_cursor, get_anime_detail, list_anime
from app.catalog.models import Media
from app.ingestion.anilist.cleaner import (
    clean_csv_row,
    clean_description,
    format_iso_date,
    iter_csv_batches,
    parse_bool_field,
    parse_int_from_float_str,
)
from app.ingestion.anilist.job import run_anilist_ingest
from app.ingestion.mal.client import (
    MalApiClient,
    MalScraperClient,
    MalSyncAbortError,
    parse_season_html,
)
from app.ingestion.mal.job import compute_target_seasons, run_mal_sync
from app.ingestion.models import (
    IngestionRun,
)

# ===========================================================================
# In-Memory Test Session Double
# ===========================================================================


class InMemoryResult:
    """Synchronous result double returned by InMemoryAnimeSession.execute."""

    def __init__(self, value: Any = None) -> None:
        self._value = value

    def scalar(self) -> Any:
        return self.scalar_one_or_none()

    def scalar_one_or_none(self) -> Any:
        if isinstance(self._value, list):
            return self._value[0] if self._value else None
        return self._value

    def scalar_one(self) -> Any:
        if isinstance(self._value, list):
            if not self._value:
                raise ValueError("No rows found")
            return self._value[0]
        if self._value is None:
            raise ValueError("No rows found")
        return self._value

    def scalars(self) -> InMemoryResult:
        return self

    def all(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []

    def fetchall(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []

    def fetchone(self) -> Any:
        if isinstance(self._value, list):
            return self._value[0] if self._value else None
        return self._value

    def first(self) -> Any:
        return self.fetchone()


class _RowMappingDouble:
    def __init__(self, d: dict[str, Any]) -> None:
        self._d = d

    @property
    def _mapping(self) -> dict[str, Any]:
        return self._d

    def __getitem__(self, key: str) -> Any:
        return self._d[key]


class InMemoryAnimeSession:
    """AsyncSession double storing Media, Anime, Airing, MAL, and Ingestion records in memory."""

    def __init__(self) -> None:
        self.media: dict[uuid.UUID, Media] = {}
        self.media_by_anilist: dict[int, Media] = {}
        self.anime_entries: dict[int, dict[str, Any]] = {}
        self.anime_tags: dict[tuple[int, str], dict[str, Any]] = {}
        self.anime_relations: dict[tuple[int, int, str], dict[str, Any]] = {}
        self.anime_recommendations: dict[tuple[int, int], dict[str, Any]] = {}
        self.mal_stats: dict[int, dict[str, Any]] = {}
        self.ingestion_runs: dict[uuid.UUID, IngestionRun] = {}
        self._pending_add: list[Any] = []

    async def __aenter__(self) -> InMemoryAnimeSession:
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass

    def add(self, obj: Any) -> None:
        self._pending_add.append(obj)

    async def flush(self) -> None:
        for obj in list(self._pending_add):
            if isinstance(obj, IngestionRun):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.ingestion_runs[obj.id] = obj
            elif isinstance(obj, Media):
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.media[obj.id] = obj
                if obj.anilist_id is not None:
                    self.media_by_anilist[obj.anilist_id] = obj
            elif isinstance(obj, MalStat):
                self.mal_stats[obj.mal_id] = {
                    "mal_id": obj.mal_id,
                    "score": obj.score,
                    "members": obj.members,
                    "mal_url": obj.mal_url,
                    "refreshed_at": obj.refreshed_at,
                }
        self._pending_add.clear()

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending_add.clear()

    def get_bind(self) -> Any:
        class _Dialect:
            name = "sqlite"

        class _Bind:
            dialect = _Dialect()

        return _Bind()

    async def execute(self, stmt: Any, params: Any = None) -> InMemoryResult:
        await self.flush()

        # 1. Handle INSERT statements
        if isinstance(stmt, Insert):
            target_name = getattr(stmt.table, "name", "")
            raw_vals: list[dict[str, Any]] = []
            if getattr(stmt, "_multi_values", None):
                raw_vals = list(stmt._multi_values[0])
            elif getattr(stmt, "_values", None):
                raw_vals = [
                    {
                        (k.name if hasattr(k, "name") else str(k)): getattr(v, "value", v)
                        for k, v in stmt._values.items()
                    }
                ]
            # Invariant: Any bulk insert statement must stay <= PostgreSQL's 32,767 param limit
            num_cols = len(stmt.table.columns)
            total_params = len(raw_vals) * num_cols
            assert (
                total_params <= 32767
            ), f"Postgres parameter limit exceeded: {total_params} params in {target_name} insert"

            if target_name == "anime_entries":
                for row in raw_vals:
                    aid = row["anilist_id"]
                    self.anime_entries[aid] = {**self.anime_entries.get(aid, {}), **row}
                return InMemoryResult()

            if target_name == "anime_tags":
                for row in raw_vals:
                    key = (row["anilist_id"], row["tag"])
                    self.anime_tags[key] = row
                return InMemoryResult()

            if target_name == "anime_relations":
                for row in raw_vals:
                    key = (row["anilist_id"], row["related_anilist_id"], row["relation_type"])
                    self.anime_relations[key] = row
                return InMemoryResult()

            if target_name == "anime_recommendations":
                for row in raw_vals:
                    key = (row["anilist_id"], row["rec_anilist_id"])
                    self.anime_recommendations[key] = row
                return InMemoryResult()

            if target_name == "mal_stats":
                for row in raw_vals:
                    mid = row["mal_id"]
                    self.mal_stats[mid] = {**self.mal_stats.get(mid, {}), **row}
                return InMemoryResult()

        # 2. Handle DELETE statements
        if isinstance(stmt, Delete):
            target_name = getattr(stmt.table, "name", "")
            if target_name == "anime_tags":
                self.anime_tags.clear()
            elif target_name == "anime_relations":
                self.anime_relations.clear()
            elif target_name == "anime_recommendations":
                self.anime_recommendations.clear()
            return InMemoryResult()

        # 2b. Handle UPDATE statements
        if isinstance(stmt, Update):
            target_name = getattr(stmt.table, "name", "")
            is_ingestion_run = (
                target_name == "ingestion_runs"
                or getattr(getattr(stmt, "entity_description", None), "name", "") == "IngestionRun"
            )
            if is_ingestion_run:
                vals = {
                    (k.name if hasattr(k, "name") else str(k)): getattr(v, "value", v)
                    for k, v in stmt._values.items()
                }
                for run in self.ingestion_runs.values():
                    if run.status == "running":
                        if "status" in vals:
                            run.status = vals["status"]
                        if "finished_at" in vals:
                            run.finished_at = vals["finished_at"]
                        if "log_tail" in vals:
                            run.log_tail = vals["log_tail"]
                return InMemoryResult()

        # 3. Handle SELECT statements
        stmt_sql = str(stmt).lower()

        target_entity = None
        if hasattr(stmt, "_raw_columns") and stmt._raw_columns:
            target_entity = stmt._raw_columns[0]
        target_table_name = getattr(target_entity, "name", "")
        if hasattr(target_entity, "table") and hasattr(target_entity.table, "name"):
            target_table_name = target_entity.table.name

        # Select AnimeEntry or anime_entries columns
        is_anime_entry_table = (
            hasattr(target_entity, "table")
            and getattr(target_entity.table, "name", "") == "anime_entries"
        )
        if (
            target_table_name == "anime_entries"
            or target_entity is AnimeEntry
            or (hasattr(target_entity, "class_") and target_entity.class_ is AnimeEntry)
            or is_anime_entry_table
        ):
            if "count" in stmt_sql:
                return InMemoryResult(len(self.anime_entries))
            raw_cols = getattr(stmt, "_raw_columns", [])
            if any(getattr(c, "name", "") == "anilist_id" for c in raw_cols):
                if "status" in stmt_sql:
                    aids = [
                        aid for aid, e in self.anime_entries.items()
                        if e.get("status") in ("RELEASING", "NOT_YET_RELEASED")
                    ]
                    return InMemoryResult(aids)
                return InMemoryResult(list(self.anime_entries.keys()))
            entries = [
                AnimeEntry(
                    media_id=e.get("media_id", uuid.uuid4()),
                    anilist_id=e["anilist_id"],
                    mal_id=e.get("mal_id"),
                    anilist_url=e.get("anilist_url", ""),
                    title_english=e.get("title_english"),
                    title_romaji=e.get("title_romaji"),
                    title_native=e.get("title_native"),
                    synonyms=e.get("synonyms", []),
                    format=e.get("format"),
                    status=e.get("status"),
                    source=e.get("source"),
                    country_of_origin=e.get("country_of_origin"),
                    season=e.get("season"),
                    season_year=e.get("season_year"),
                    start_date=e.get("start_date"),
                    end_date=e.get("end_date"),
                    episodes=e.get("episodes"),
                    duration_min=e.get("duration_min"),
                    genres=e.get("genres", []),
                    studios=e.get("studios", []),
                    synopsis=e.get("synopsis"),
                    cover_image=e.get("cover_image"),
                    banner_image=e.get("banner_image"),
                    cover_color=e.get("cover_color"),
                    is_adult=e.get("is_adult", False),
                    anilist_average_score=e.get("anilist_average_score"),
                    anilist_popularity=e.get("anilist_popularity"),
                    next_airing_episode=e.get("next_airing_episode"),
                    next_airing_at=e.get("next_airing_at"),
                    updated_at=e.get("updated_at", datetime.now(UTC)),
                )
                for e in self.anime_entries.values()
            ]
            return InMemoryResult(entries)

        # Select Media (for bulk_upsert_portable)
        if target_table_name == "media" or target_entity is Media:
            return InMemoryResult(list(self.media.values()))

        # Select IngestionRun
        if target_table_name == "ingestion_runs" or target_entity is IngestionRun or (
            hasattr(target_entity, "class_") and target_entity.class_ is IngestionRun
        ):
            runs = sorted(self.ingestion_runs.values(), key=lambda r: r.started_at, reverse=True)
            # Filter if where clause exists
            if hasattr(stmt, "_where_criteria") and stmt._where_criteria:
                for crit in stmt._where_criteria:
                    right_val = getattr(crit.right, "value", None)
                    if right_val is not None:
                        runs = [r for r in runs if r.id == right_val]
            return InMemoryResult(runs)

        # Select tracked media checks
        if (
            target_table_name in ("library_entries", "watch_events", "ratings", "list_items")
            or "from library_entries" in stmt_sql
            or "from watch_events" in stmt_sql
            or "from ratings" in stmt_sql
            or "from list_items" in stmt_sql
        ):
            return InMemoryResult(getattr(self, "_tracked_scalar_result", None))

        # Select MalStat
        if target_table_name == "mal_stats" or target_entity is MalStat or (
            hasattr(target_entity, "class_") and target_entity.class_ is MalStat
        ):
            stat_objs = [
                MalStat(
                    mal_id=m["mal_id"],
                    score=m.get("score"),
                    members=m.get("members", 0),
                    mal_url=m.get("mal_url", ""),
                    refreshed_at=m.get("refreshed_at", datetime.now(UTC)),
                )
                for m in self.mal_stats.values()
            ]
            return InMemoryResult(stat_objs)

        # Select AnimeTag
        if target_table_name == "anime_tags" or target_entity is AnimeTag or (
            hasattr(target_entity, "class_") and target_entity.class_ is AnimeTag
        ):
            target_aid = None
            if hasattr(stmt, "_where_criteria") and stmt._where_criteria:
                for crit in stmt._where_criteria:
                    right_val = getattr(crit.right, "value", None)
                    if right_val is not None:
                        target_aid = right_val
                        break
            tags = [
                AnimeTag(
                    anilist_id=t["anilist_id"],
                    tag=t["tag"],
                    category=t.get("category"),
                    rank=t.get("rank"),
                    is_spoiler=t.get("is_spoiler", False),
                )
                for t in self.anime_tags.values()
                if target_aid is None or t["anilist_id"] == target_aid
            ]
            return InMemoryResult(tags)

        # Select AnimeRecommendation
        if (
            target_table_name == "anime_recommendations"
            or target_entity is AnimeRecommendation
            or (hasattr(target_entity, "class_") and target_entity.class_ is AnimeRecommendation)
        ):
            target_aid = None
            if hasattr(stmt, "_where_criteria") and stmt._where_criteria:
                for crit in stmt._where_criteria:
                    right_val = getattr(crit.right, "value", None)
                    if right_val is not None:
                        target_aid = right_val
                        break
            recs = [
                AnimeRecommendation(
                    anilist_id=r["anilist_id"],
                    rec_anilist_id=r["rec_anilist_id"],
                    rating=int(r.get("rating") or 0),
                )
                for r in self.anime_recommendations.values()
                if target_aid is None or r["anilist_id"] == target_aid
            ]
            recs.sort(key=lambda x: (-x.rating, x.rec_anilist_id))
            return InMemoryResult(recs)

        # Select AnimeRelation
        if (
            hasattr(stmt, "_raw_columns")
            and len(stmt._raw_columns) > 1
            and getattr(stmt._raw_columns[0], "key", None) == "related_anilist_id"
        ):
            target_aid = None
            if hasattr(stmt, "_where_criteria") and stmt._where_criteria:
                for crit in stmt._where_criteria:
                    right_val = getattr(crit.right, "value", None)
                    if right_val is not None:
                        target_aid = right_val
                        break
            rel_rows = []
            for r in self.anime_relations.values():
                if target_aid is not None and r["anilist_id"] != target_aid:
                    continue
                rel_aid = r["related_anilist_id"]
                target_entry = self.anime_entries.get(rel_aid, {})
                rel_rows.append(
                    _RowMappingDouble(
                        {
                            "related_anilist_id": rel_aid,
                            "relation_type": r["relation_type"],
                            "media_id": target_entry.get("media_id"),
                            "display_title": target_entry.get("title_english")
                            or target_entry.get("title_romaji")
                            or f"AniList #{rel_aid}",
                            "title_english": target_entry.get("title_english"),
                            "title_romaji": target_entry.get("title_romaji"),
                            "format": target_entry.get("format"),
                            "status": target_entry.get("status"),
                            "season_year": target_entry.get("season_year"),
                            "cover_image": target_entry.get("cover_image"),
                            "is_adult": target_entry.get("is_adult", False),
                        }
                    )
                )
            return InMemoryResult(rel_rows)

        # Select from anime_view
        view_rows = []
        for aid, entry in self.anime_entries.items():
            mal = self.mal_stats.get(entry.get("mal_id") or 0, {})

            display_title = (
                entry.get("title_english")
                or entry.get("title_romaji")
                or entry.get("title_native")
                or "Unknown"
            )

            status = entry.get("status")
            episodes = entry.get("episodes")
            next_airing_ep = entry.get("next_airing_episode")
            next_airing_at = entry.get("next_airing_at")
            start_date = entry.get("start_date")
            end_date = entry.get("end_date")

            mal_id = entry.get("mal_id")
            mal_url = mal.get("mal_url") or (
                f"https://myanimelist.net/anime/{mal_id}" if mal_id else None
            )

            v_row = {
                "media_id": entry.get("media_id", uuid.uuid4()),
                "anilist_id": aid,
                "mal_id": mal_id,
                "anilist_url": entry.get("anilist_url", f"https://anilist.co/anime/{aid}"),
                "title_english": entry.get("title_english"),
                "title_romaji": entry.get("title_romaji"),
                "title_native": entry.get("title_native"),
                "display_title": display_title,
                "synonyms": entry.get("synonyms", []),
                "format": entry.get("format"),
                "status": status,
                "source": entry.get("source"),
                "country_of_origin": entry.get("country_of_origin"),
                "season": entry.get("season"),
                "season_year": entry.get("season_year"),
                "start_date": start_date,
                "end_date": end_date,
                "episodes": episodes,
                "duration_min": entry.get("duration_min"),
                "genres": entry.get("genres", []),
                "studios": entry.get("studios", []),
                "synopsis": entry.get("synopsis"),
                "cover_image": entry.get("cover_image"),
                "banner_image": entry.get("banner_image"),
                "cover_color": entry.get("cover_color"),
                "is_adult": entry.get("is_adult", False),
                "anilist_average_score": entry.get("anilist_average_score"),
                "anilist_popularity": entry.get("anilist_popularity"),
                "next_airing_episode": next_airing_ep,
                "next_airing_at": next_airing_at,
                "updated_at": entry.get("updated_at", datetime.now(UTC)),
                "mal_score": mal.get("score"),
                "mal_members": mal.get("members", 0),
                "mal_url": mal_url,
            }
            view_rows.append(_RowMappingDouble(v_row))

        # Check where conditions
        filtered_view = []
        for r in view_rows:
            # Check is_adult filter
            m = r._mapping
            if (
                str(stmt).find("anime_view.is_adult = false") != -1
                or str(stmt).find("is_adult IS false") != -1
            ) and m["is_adult"]:
                continue
            # Check single anilist_id filter
            if "anime_view.anilist_id =" in str(stmt):
                for crit in getattr(stmt, "_where_criteria", []):
                    right_val = getattr(crit.right, "value", None)
                    if right_val is not None and m["anilist_id"] != right_val:
                        break
                else:
                    filtered_view.append(r)
                continue
            filtered_view.append(r)

        return InMemoryResult(filtered_view)


@pytest.fixture
def mock_anime_session() -> InMemoryAnimeSession:
    """Provide an in-memory session double for anime unit tests."""
    return InMemoryAnimeSession()


@pytest.fixture
def mock_anime_session_maker(
    mock_anime_session: InMemoryAnimeSession,
) -> async_sessionmaker[AsyncSession]:
    """Provide a sessionmaker returning the active InMemoryAnimeSession."""
    def _maker() -> InMemoryAnimeSession:
        return mock_anime_session

    return _maker  # type: ignore[return-value]


# ===========================================================================
# 1. Cleaner Unit Tests
# ===========================================================================


def test_anilist_cleaner_html_dates_and_json() -> None:
    """Verify HTML stripping, ISO dates (incl. year-only), float-str ints, and studio sorting."""
    assert (
        clean_description("Line 1<br>Line 2<br/><b>Bold &amp; Co.</b>")
        == "Line 1\nLine 2\nBold & Co."
    )
    # Verify entity-encoded HTML tags are unescaped and stripped so no active markup emerges
    assert clean_description("&lt;script&gt;alert('xss')&lt;/script&gt;") == "alert('xss')"
    assert clean_description("&lt;img src=x onerror=alert(1)&gt;Hello") == "Hello"
    assert (
        clean_description("&lt;b&gt;Important&lt;/b&gt; text &amp; more")
        == "Important text & more"
    )
    assert format_iso_date("2024.0", "4.0", "12.0") == "2024-04-12"
    assert format_iso_date("2024.0", "4.0", "") == "2024-04"
    assert format_iso_date("2024.0", "", "") == "2024"
    assert format_iso_date("2023.0", "2.0", "31.0") == "2023-02"  # invalid day fallback
    assert format_iso_date("2023.0", "4.0", "31.0") == "2023-04"  # invalid day fallback
    assert format_iso_date("1800", "", "") is None  # out of valid range

    assert parse_int_from_float_str("24.0") == 24
    assert parse_int_from_float_str("nan") is None
    assert parse_bool_field("True") is True
    assert parse_bool_field("0") is False

    status, row = clean_csv_row(
        {
            "id": "154587.0",
            "idMal": "52991.0",
            "type": "ANIME",
            "title_english": "Frieren: Beyond Journey's End",
            "title_romaji": "Sousou no Frieren",
            "episodes": "28.0",
            "duration": "24.0",
            "season": "FALL",
            "seasonYear": "2023.0",
            "startDate_year": "2023",
            "startDate_month": "9",
            "startDate_day": "29",
            "genres": '["Adventure", "Drama", "Fantasy"]',
            "studios": '[{"name": "Support Studio", "isMain": false, "isAnimationStudio": true}, '
            '{"name": "Madhouse", "isMain": true, "isAnimationStudio": true}, '
            '{"name": "Producer Co", "isMain": true, "isAnimationStudio": false}]',
            "tags": '[{"name": "Elves", "category": "Cast", "rank": 92, "isMediaSpoiler": false}]',
            "relations": '[{"relationType": "PREQUEL", "node": {"id": 100, "type": "ANIME"}}, '
            '{"relationType": "ADAPTATION", "node": {"id": 999, "type": "MANGA"}}]',
            "recommendations": '[{"node": {"rating": 45, "mediaRecommendation": {"id": 200}}}]',
            "isAdult": "False",
            "averageScore": "91.0",
            "popularity": "350000.0",
        }
    )
    assert status == "ok"
    assert row is not None
    assert row.anilist_id == 154587
    assert row.mal_id == 52991
    assert row.episodes == 28
    assert row.studios == ["Madhouse", "Support Studio"]
    assert len(row.relations) == 1
    assert row.relations[0]["related_anilist_id"] == 100
    assert len(row.recommendations) == 1
    assert row.recommendations[0]["rec_anilist_id"] == 200


def test_anilist_cleaner_filtering_and_rejection() -> None:
    """Test non-anime skipping and rejection when ID or all titles are missing."""
    # Non-anime should be skipped
    st1, r1 = clean_csv_row({"type": "MANGA", "id": "1", "title_romaji": "Test Manga"})
    assert st1 == "non_anime"
    assert r1 is None

    # Missing ID rejected
    st2, r2 = clean_csv_row({"type": "ANIME", "title_romaji": "No ID"})
    assert st2 == "rejected"
    assert r2 is None

    # Missing all titles rejected
    st3, r3 = clean_csv_row({"type": "ANIME", "id": "2", "title_english": "", "title_romaji": ""})
    assert st3 == "rejected"
    assert r3 is None


def test_anilist_cleaner_malformed_json_resilience() -> None:
    """Verify that corrupt JSON strings in tags, studios, genres, and relations do not crash."""
    status, row = clean_csv_row(
        {
            "id": "500",
            "type": "ANIME",
            "title_romaji": "Resilience Test",
            "genres": "not a json list [",
            "studios": "{corrupt json",
            "tags": "12345",
            "relations": "[{invalid",
            "recommendations": "{not a dict",
            "isAdult": "False",
        }
    )
    assert status == "ok"
    assert row is not None
    assert row.anilist_id == 500
    assert row.genres == []
    assert row.studios == []
    assert row.tags == []
    assert row.relations == []
    assert row.recommendations == []
    assert row.json_warnings >= 4


def test_iter_csv_batches_streaming_chunking(tmp_path: Path) -> None:
    """Verify that iter_csv_batches chunks rows without accumulating all rows in memory."""
    csv_file = tmp_path / "streaming_test.csv"
    lines = ["id,type,title_english,title_romaji"]
    # 120 valid anime rows
    for i in range(1, 121):
        lines.append(f"{i},ANIME,Title {i},Romaji {i}")
    # 5 non-anime rows
    for j in range(200, 205):
        lines.append(f"{j},MANGA,Manga {j},Manga Romaji {j}")
    # 5 rejected rows
    for k in range(300, 305):
        lines.append(f"{k},ANIME,,")

    csv_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    batches: list[list[Any]] = []
    total_valid = 0
    total_rejected = 0

    for batch, _batch_total, batch_rejected, _ in iter_csv_batches(csv_file, batch_size=50):
        batches.append(batch)
        total_valid += len(batch)
        total_rejected += batch_rejected

    assert len(batches) == 3
    assert len(batches[0]) == 50
    assert len(batches[1]) == 50
    assert len(batches[2]) == 20
    assert total_valid == 120
    assert total_rejected == 5


def test_cursor_encoding_and_decoding() -> None:
    """Test pagination cursor encoding, decoding, and error handling."""
    # Decimal precision cursor for mal_score (Numeric 4, 2)
    cursor_dec = encode_cursor(Decimal("8.38"), 12345)
    sort_dec, anilist_id_dec = decode_cursor(cursor_dec, is_decimal=True)
    assert sort_dec == Decimal("8.38")
    assert anilist_id_dec == 12345

    # Integer cursor for popularity, scores, year
    cursor_int = encode_cursor(300000, 54321)
    sort_int, anilist_id_int = decode_cursor(cursor_int)
    assert sort_int == 300000
    assert anilist_id_int == 54321

    cursor_null = encode_cursor(None, 999)
    val_null, id_null = decode_cursor(cursor_null)
    assert val_null is None
    assert id_null == 999

    with pytest.raises(ValueError, match="Invalid pagination cursor"):
        decode_cursor("not-valid-base64-json")


def test_compute_target_seasons() -> None:
    """Verify season range generation for normal sync and full history."""
    fixed_date = datetime(2025, 4, 15, tzinfo=UTC)  # Spring 2025
    seasons = compute_target_seasons(now=fixed_date, full_history=False)
    # Starts from 2024 (current.year - 1), 4 seasons for 2024
    # For 2025: spring is idx 1, so indices 0, 1, 2 (winter, spring, summer)
    assert (2024, "winter") in seasons
    assert (2024, "fall") in seasons
    assert (2025, "winter") in seasons
    assert (2025, "spring") in seasons
    assert (2025, "summer") in seasons
    assert (2025, "fall") not in seasons

    full_seasons = compute_target_seasons(now=fixed_date, full_history=True)
    assert (1965, "winter") in full_seasons


# ===========================================================================
# 2. Ingestion Jobs & Idempotency Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_anilist_ingest_idempotent_rerun_and_cleanup(
    mock_anime_session_maker: async_sessionmaker[AsyncSession],
    mock_anime_session: InMemoryAnimeSession,
    tmp_path: Path,
) -> None:
    """FT-M1-1: Rerun after interrupted/partial ingest leaves no duplicates and cleans downloads."""
    downloads_dir = tmp_path / "downloads"
    leftover_file = downloads_dir / "anilist" / "stale.part"
    leftover_file.parent.mkdir(parents=True, exist_ok=True)
    leftover_file.write_text("leftover", encoding="utf-8")

    csv_file = tmp_path / "sample_anilist.csv"
    csv_lines = [
        "id,idMal,type,title_english,title_romaji,episodes,season,seasonYear,"
        "genres,studios,tags,relations,recommendations,isAdult,averageScore,popularity",
        '1,1,ANIME,Cowboy Bebop,Cowboy Bebop,26.0,SPRING,1998.0,"[""Action""]",'
        '"[{""name"":""Sunrise"",""isMain"":true}]","[{""name"":""Space"",""rank"":95}]",'
        '"[{""relationType"":""SIDE_STORY"",""node"":{""id"":5,""type"":""ANIME""}}]",'
        '"[]",False,86.0,300000.0',
        '5,5,ANIME,Cowboy Bebop: The Movie,Cowboy Bebop: Tengoku no Tobira,1.0,SUMMER,2001.0,'
        '"[""Action""]","[{""name"":""Bones"",""isMain"":true}]","[]",'
        '"[{""relationType"":""PARENT"",""node"":{""id"":1,""type"":""ANIME""}}]",'
        '"[]",False,82.0,150000.0',
        '99,99,ANIME,Adult OVA,Adult OVA,2.0,WINTER,2010.0,'
        '"[""Hentai""]","[]","[]","[]","[]",True,60.0,1000.0',
    ]
    csv_file.write_text("\n".join(csv_lines) + "\n", encoding="utf-8")

    payload = {"csv_path": str(csv_file), "downloads_dir": str(downloads_dir)}
    counts1 = await run_anilist_ingest(
        uuid.uuid4(), payload, session_factory=mock_anime_session_maker
    )
    assert counts1["upserted"] == 3
    assert not (downloads_dir / "anilist").exists()

    # Rerun same job to verify idempotency and zero duplicates
    counts2 = await run_anilist_ingest(
        uuid.uuid4(), payload, session_factory=mock_anime_session_maker
    )
    assert counts2["upserted"] == 3
    assert len(mock_anime_session.anime_entries) == 3

    # Adult policy check
    default_catalog = await list_anime(mock_anime_session, show_adult=False)
    assert [i.anilist_id for i in default_catalog.items] == [1, 5]

    adult_catalog = await list_anime(mock_anime_session, show_adult=True)
    assert {i.anilist_id for i in adult_catalog.items} == {1, 5, 99}

    # Entry updates (status, next_airing) reflect in anime_view
    mock_anime_session.anime_entries[1]["status"] = "RELEASING"
    mock_anime_session.anime_entries[1]["episodes"] = 27
    mock_anime_session.anime_entries[1]["next_airing_episode"] = 14
    mock_anime_session.anime_entries[1]["next_airing_at"] = datetime(
        2026, 10, 20, 12, 0, tzinfo=UTC
    )

    detail = await get_anime_detail(mock_anime_session, 1, show_adult=False)
    assert detail is not None
    assert detail.status == "RELEASING"
    assert detail.episodes == 27
    assert detail.next_airing_episode == 14
    assert len(detail.relations) == 1
    assert detail.relations[0].anilist_id == 5


@pytest.mark.asyncio
async def test_anilist_ingest_fails_above_5_percent_rejection(
    mock_anime_session_maker: async_sessionmaker[AsyncSession],
    mock_anime_session: InMemoryAnimeSession,
    tmp_path: Path,
) -> None:
    """Verify > 5% rejected rows marks ingestion_runs failed and raises ValueError."""
    csv_file = tmp_path / "bad_anilist.csv"
    # 1 valid row, 1 missing title -> 50% rejection rate (> 5%)
    csv_file.write_text(
        "id,type,title_english,title_romaji\n"
        "10,ANIME,Valid Title,Valid Romaji\n"
        "11,ANIME,,\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="threshold"):
        await run_anilist_ingest(
            uuid.uuid4(),
            {"csv_path": str(csv_file), "downloads_dir": str(tmp_path / "dl")},
            session_factory=mock_anime_session_maker,
        )

    runs = list(mock_anime_session.ingestion_runs.values())
    assert len(runs) > 0
    assert runs[-1].status == "failed"


@pytest.mark.asyncio
async def test_anilist_ingest_fails_on_empty_csv(
    mock_anime_session_maker: async_sessionmaker[AsyncSession],
    mock_anime_session: InMemoryAnimeSession,
    tmp_path: Path,
) -> None:
    """Verify CSV with only headers (0 anime rows) marks ingestion_runs failed."""
    csv_file = tmp_path / "empty_anilist.csv"
    csv_file.write_text("id,type,title_english,title_romaji\n", encoding="utf-8")

    with pytest.raises(ValueError, match="0 valid anime rows"):
        await run_anilist_ingest(
            uuid.uuid4(),
            {"csv_path": str(csv_file), "downloads_dir": str(tmp_path / "dl")},
            session_factory=mock_anime_session_maker,
        )

    runs = list(mock_anime_session.ingestion_runs.values())
    assert len(runs) > 0
    assert runs[-1].status == "failed"


@pytest.mark.asyncio
async def test_anilist_ingest_chunks_large_tag_volume_below_parameter_limit(
    mock_anime_session_maker: async_sessionmaker[AsyncSession],
    mock_anime_session: InMemoryAnimeSession,
    tmp_path: Path,
) -> None:
    """Verify batches with > 6,553 tags (which exceed Postgres 32,767 param limit) are chunked."""
    import json

    csv_file = tmp_path / "huge_tags_anilist.csv"
    tags_json = json.dumps(
        [
            {"name": f"Tag{i}", "category": "Theme", "rank": 70, "isMediaSpoiler": False}
            for i in range(7000)
        ]
    )
    # Escape quotes for CSV
    tags_csv_field = '"' + tags_json.replace('"', '""') + '"'
    csv_content = (
        "id,idMal,type,title_english,title_romaji,episodes,season,seasonYear,"
        "genres,studios,tags,relations,recommendations,isAdult,averageScore,popularity\n"
        "500,500,ANIME,Big Tags Show,Big Tags Show,12,SPRING,2024,"
        f'"[""Action""]","[]",{tags_csv_field},"[]","[]",False,85.0,200000.0\n'
    )
    csv_file.write_text(csv_content, encoding="utf-8")

    counts = await run_anilist_ingest(
        uuid.uuid4(),
        {"csv_path": str(csv_file), "downloads_dir": str(tmp_path / "dl")},
        session_factory=mock_anime_session_maker,
    )
    assert counts["upserted"] == 1
    assert len(mock_anime_session.anime_tags) == 7000


# ===========================================================================
# 3. MAL Sync & 5-Consecutive-Failure Abort Tests
# ===========================================================================


SAMPLE_MAL_SEASON_HTML = """
<html>
  <body>
    <div class="js-anime-category-producer">
      <div class="title">
        <div class="title-text">
          <h2 class="h2_anime_title">
            <a href="https://myanimelist.net/anime/52991/Sousou_no_Frieren">Sousou no Frieren</a>
          </h2>
        </div>
      </div>
      <span class="js-score">9.31</span>
      <span class="js-members">985432</span>
    </div>
    <div class="js-anime-category-producer">
      <div class="title">
        <a href="https://myanimelist.net/anime/99999/Unrated_Show">Unrated Show</a>
      </div>
      <span class="js-score">N/A</span>
      <span class="js-members">12,340</span>
    </div>
  </body>
</html>
"""


@pytest.mark.asyncio
async def test_mal_sync_and_5_consecutive_failures_abort(
    mock_anime_session_maker: async_sessionmaker[AsyncSession],
    mock_anime_session: InMemoryAnimeSession,
) -> None:
    """FT-M1-2: Verify MAL seasonal HTML sync and abort after 5 consecutive 403/429/5xx failures."""
    # 1. Successful seasonal sync
    def ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=SAMPLE_MAL_SEASON_HTML)

    ok_http = httpx.AsyncClient(transport=httpx.MockTransport(ok_handler))
    ok_mal_client = MalScraperClient(http_client=ok_http, pace_seconds=0.0)
    counts = await run_mal_sync(
        uuid.uuid4(),
        {"seasons": [[2026, "winter"]]},
        session_factory=mock_anime_session_maker,
        mal_client=ok_mal_client,
    )
    await ok_http.aclose()
    assert counts["upserted"] == 2
    assert mock_anime_session.mal_stats[52991]["score"] == Decimal("9.31")
    assert mock_anime_session.mal_stats[52991]["members"] == 985432
    assert mock_anime_session.mal_stats[99999]["score"] is None
    assert mock_anime_session.mal_stats[99999]["members"] == 12340

    # 2. 5 consecutive 429/503 responses -> abort with MalSyncAbortError
    call_count = 0

    def fail_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return httpx.Response(429 if call_count % 2 == 1 else 503)

    fail_http = httpx.AsyncClient(transport=httpx.MockTransport(fail_handler))
    fail_mal_client = MalScraperClient(
        http_client=fail_http,
        pace_seconds=0.0,
        base_backoff_seconds=0.0,
    )
    with pytest.raises(MalSyncAbortError):
        await run_mal_sync(
            uuid.uuid4(),
            {"seasons": [[2026, "winter"]]},
            session_factory=mock_anime_session_maker,
            mal_client=fail_mal_client,
        )
    await fail_http.aclose()
    assert call_count == 5


@pytest.mark.asyncio
async def test_mal_client_retry_and_recovery_on_transient_error() -> None:
    """Verify MAL seasonal client retries on 429/500 and resets consecutive failures on 200."""
    assert MalApiClient is MalScraperClient
    call_count = 0

    def transient_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count <= 2:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(
            200,
            text=SAMPLE_MAL_SEASON_HTML,
        )

    transient_http = httpx.AsyncClient(
        transport=httpx.MockTransport(transient_handler),
    )
    client = MalScraperClient(
        http_client=transient_http,
        pace_seconds=0.0,
        base_backoff_seconds=0.001,
    )

    items = await client.fetch_season(2026, "winter")
    await transient_http.aclose()

    assert call_count == 3
    assert client.consecutive_failures == 0
    assert len(items) == 2
    assert items[0]["mal_id"] == 52991
    assert items[0]["score"] == Decimal("9.31")


@pytest.mark.asyncio
async def test_mal_scraper_parsing_and_404_resilience() -> None:
    """Verify MAL scraper parses compact members, score bounds, and handles 404 gracefully."""
    sample_html = """
    <html>
      <body>
        <div class="js-anime-category-producer">
          <div class="title"><a href="https://myanimelist.net/anime/100/Show_K">Show K</a></div>
          <span class="score">8.50</span>
          <span class="member">124K</span>
        </div>
        <div class="js-anime-category-producer">
          <div class="title"><a href="https://myanimelist.net/anime/200/Show_M">Show M</a></div>
          <span class="score">7.20</span>
          <span class="member">1.2M</span>
        </div>
        <div class="js-anime-category-producer">
          <div class="title">
            <a href="https://myanimelist.net/anime/300/Show_Zero">Show Zero</a>
          </div>
          <span class="score">0.00</span>
          <span class="member">0</span>
        </div>
        <div class="js-anime-category-producer">
          <!-- Missing title element -->
          <span class="score">9.00</span>
        </div>
      </body>
    </html>
    """
    rows = parse_season_html(sample_html)
    assert len(rows) == 3
    assert rows[0] == {
        "mal_id": 100,
        "score": Decimal("8.50"),
        "members": 124000,
        "mal_url": "https://myanimelist.net/anime/100/Show_K",
    }
    assert rows[1]["members"] == 1200000
    assert rows[2]["score"] is None  # 0.00 is outside 0 < score <= 10

    # 404 response gracefully returns empty list
    def not_found_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    client_404 = MalScraperClient(
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(not_found_handler)),
        pace_seconds=0.0,
    )
    res_404 = await client_404.fetch_season(2035, "winter")
    assert res_404 == []


# ===========================================================================
# 4. API Endpoints Tests
# ===========================================================================


@pytest.mark.asyncio
async def test_api_get_anime_catalog_and_detail(
    mock_anime_session: InMemoryAnimeSession,
) -> None:
    """Test GET /api/v1/anime and GET /api/v1/anime/{id} endpoints."""
    from app.core.db import get_db_session
    from app.main import app
    from app.users.dependencies import get_current_user
    from app.users.models import User, UserSettings

    user = User(id=uuid.uuid4(), email="user@example.com")
    user.settings = UserSettings(user_id=user.id, show_adult=False)

    mock_anime_session.anime_entries[1] = {
        "media_id": uuid.uuid4(),
        "anilist_id": 1,
        "title_english": "Cowboy Bebop",
        "title_romaji": "Cowboy Bebop",
        "anilist_url": "https://anilist.co/anime/1",
        "is_adult": False,
        "anilist_popularity": 1000,
    }

    async def override_db() -> AsyncGenerator[InMemoryAnimeSession, None]:
        yield mock_anime_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[get_current_user] = lambda: user

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Catalog list
        res = await client.get("/api/v1/anime")
        assert res.status_code == 200
        data = res.json()
        assert len(data["items"]) == 1
        assert data["items"][0]["anilist_id"] == 1

        # Single detail
        res_detail = await client.get("/api/v1/anime/1")
        assert res_detail.status_code == 200
        detail_data = res_detail.json()
        assert detail_data["anilist_id"] == 1
        assert detail_data["display_title"] == "Cowboy Bebop"

        # Not found
        res_404 = await client.get("/api/v1/anime/9999")
        assert res_404.status_code == 404

        # Bad cursor
        res_400 = await client.get("/api/v1/anime?cursor=invalid-cursor")
        assert res_400.status_code == 400

    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_api_get_admin_ingestion_runs(
    mock_anime_session: InMemoryAnimeSession,
) -> None:
    """Test GET /api/v1/admin/ingestion-runs endpoint."""
    from app.admin.router import require_admin
    from app.core.db import get_db_session
    from app.main import app
    from app.users.models import User

    admin_user = User(id=uuid.uuid4(), email="admin@example.com")
    run_id = uuid.uuid4()
    mock_anime_session.ingestion_runs[run_id] = IngestionRun(
        id=run_id,
        source="anilist",
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
        status="done",
        counts={"total_rows": 100, "upserted": 100},
        log_tail="Done",
        started_by=admin_user.id,
    )

    async def override_db() -> AsyncGenerator[InMemoryAnimeSession, None]:
        yield mock_anime_session

    app.dependency_overrides[get_db_session] = override_db
    app.dependency_overrides[require_admin] = lambda: admin_user

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        res = await client.get("/api/v1/admin/ingestion-runs")
        assert res.status_code == 200
        data = res.json()
        assert len(data["items"]) == 1
        assert data["items"][0]["source"] == "anilist"
        assert data["items"][0]["status"] == "done"

    app.dependency_overrides.clear()

