"""Consolidated domain test suite for Anime Catalog, AniList Ingestion, MAL, and AniBridge."""

from __future__ import annotations

import contextlib
import os
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql.dml import Insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.dml import Delete, Update

from app.anime.comparison import (
    build_anime_tmdb_comparison,
    expand_atomic_assertions,
    translate_edge_episode_pairs,
)
from app.anime.models import (
    AniBridgeDatasetMeta,
    AniBridgeMapping,
    AnimeEntry,
    AnimeRecommendation,
    AnimeTag,
    MalStat,
)
from app.anime.schemas import (
    AnimeCardItem,
    AnimeCatalogResponse,
    EpisodeRangeSpan,
)
from app.anime.service import (
    _apply_anime_keyset,
    _coerce_anime_cursor_value,
    decode_cursor,
    encode_cursor,
    get_anime_detail,
    list_anime,
    list_trending_anime,
)
from app.catalog.models import Media
from app.core.config import Settings
from app.ingestion.anibridge.job import run_anibridge_sync
from app.ingestion.anibridge.parser import (
    ParsedRangeSegment,
    parse_anibridge_json,
    parse_descriptor,
    parse_single_range,
    parse_target_range_spec,
    validate_ratio_segment_length,
)
from app.ingestion.anilist.cleaner import (
    clean_csv_row,
    clean_description,
    clean_graphql_media,
    format_iso_date,
    iter_csv_batches,
    parse_bool_field,
    parse_int_from_float_str,
)
from app.ingestion.anilist.client import (
    AniListGraphQLClient,
    current_season_and_year,
    index_to_season,
    iter_seasons_between,
    season_to_index,
    step_season,
)
from app.ingestion.anilist.downloader import (
    KAGGLE_DATASET_HANDLE,
    TARGET_FILENAME,
    download_dataset,
)
from app.ingestion.anilist.job import run_anilist_ingest
from app.ingestion.mal.client import (
    MalScraperClient,
    MalSyncAbortError,
    parse_season_html,
)
from app.ingestion.mal.job import compute_target_seasons, run_mal_sync
from app.ingestion.models import IngestionRun
from app.ingestion.runs import start_ingestion_run
from app.screen.schemas import ScreenCardItem
from app.screen.service import get_tmdb_show_seasons_for_comparison
from scripts.seed_mal_csv import parse_csv_row, seed_mal_csv

# ===========================================================================
# From backend/tests/unit/test_m1_anime.py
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
    # Verify <br> with newlines is collapsed to double newlines and does not produce 4 newlines
    assert (
        clean_description("Paragraph 1<br>\n<br>\nParagraph 2")
        == "Paragraph 1\n\nParagraph 2"
    )
    assert (
        clean_description("Paragraph 1<br><br><br>Paragraph 2")
        == "Paragraph 1\n\nParagraph 2"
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

    # Keyset coercion helper
    assert _coerce_anime_cursor_value("mal_score", "8.50") == Decimal("8.50")
    assert _coerce_anime_cursor_value("mal_score", 8.5) == Decimal("8.5")
    assert _coerce_anime_cursor_value("popularity", "1234") == 1234
    assert _coerce_anime_cursor_value("anilist_score", 85) == 85
    assert _coerce_anime_cursor_value("mal_members", "50000") == 50000
    assert _coerce_anime_cursor_value("season_year", "2024") == 2024
    assert _coerce_anime_cursor_value("title", "Attack on Titan") == "Attack on Titan"
    assert _coerce_anime_cursor_value("mal_score", None) is None

    # Keyset predicate builder helper
    col = sa.column("col", sa.Integer)
    id_col = sa.column("id", sa.Integer)
    stmt = sa.select(col, id_col)

    # Descending keyset with non-null value
    stmt_desc = _apply_anime_keyset(stmt, col, id_col, 50, 100, sort_dir="desc")
    compiled_desc = str(stmt_desc)
    assert "col < :col_1" in compiled_desc
    assert "id > :id_1" in compiled_desc
    assert "col IS NULL" in compiled_desc

    # Ascending keyset with non-null value
    stmt_asc = _apply_anime_keyset(stmt, col, id_col, 50, 100, sort_dir="asc")
    compiled_asc = str(stmt_asc)
    assert "col > :col_1" in compiled_asc
    assert "id > :id_1" in compiled_asc

    # Null cursor keyset
    stmt_null = _apply_anime_keyset(stmt, col, id_col, None, 100, sort_dir="desc")
    compiled_null = str(stmt_null)
    assert "col IS NULL" in compiled_null
    assert "id > :id_1" in compiled_null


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


# ===========================================================================
# From backend/tests/unit/test_m1_fixes.py
# ===========================================================================

def test_clean_csv_row_rejects_missing_or_blank_type() -> None:
    """Rows with missing or blank type must be rejected (INGESTION §1.3)."""
    # Missing type key
    st1, r1 = clean_csv_row({"id": 1, "title_romaji": "Test"})
    assert st1 == "rejected"
    assert r1 is None

    # Blank type
    st2, r2 = clean_csv_row({"id": 1, "type": "", "title_romaji": "Test"})
    assert st2 == "rejected"
    assert r2 is None

    # Whitespace type
    st3, r3 = clean_csv_row({"id": 1, "type": "   ", "title_romaji": "Test"})
    assert st3 == "rejected"
    assert r3 is None

    # Valid ANIME type
    st4, r4 = clean_csv_row({"id": 1, "type": "ANIME", "title_romaji": "Valid Anime"})
    assert st4 == "ok"
    assert r4 is not None

    # Non-anime type
    st5, r5 = clean_csv_row({"id": 1, "type": "MANGA", "title_romaji": "Valid Manga"})
    assert st5 == "non_anime"
    assert r5 is None


@pytest.mark.asyncio
async def test_start_ingestion_run_fails_stale_running_runs() -> None:
    """start_ingestion_run marks prior 'running' runs for the same source as failed."""
    session = InMemoryAnimeSession()

    # Pre-populate an existing running row
    stale_id = uuid.uuid4()
    stale_run = IngestionRun(
        id=stale_id,
        source="anilist",
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        status="running",
        counts={},
    )
    session.ingestion_runs[stale_id] = stale_run

    # Start a new run
    new_run = await start_ingestion_run(session, source="anilist")
    assert new_run.id != stale_id
    assert new_run.status == "running"

    # Stale run must have been updated to failed
    assert stale_run.status == "failed"
    assert "Interrupted" in (stale_run.log_tail or "")


@pytest.mark.asyncio
async def test_anime_detail_adult_tracked_visibility() -> None:
    """Adult anime is hidden when show_adult=False, unless tracked by the user (AD-2, AD-4)."""
    session = InMemoryAnimeSession()
    adult_media_id = uuid.uuid4()
    user_id = uuid.uuid4()

    session.anime_entries[999] = {
        "anilist_id": 999,
        "media_id": adult_media_id,
        "title_romaji": "Adult Anime Title",
        "title_english": None,
        "is_adult": True,
        "status": "FINISHED",
    }

    # 1. Untracked, show_adult=False -> 404 / None
    res1 = await get_anime_detail(session, 999, show_adult=False, user_id=user_id)
    assert res1 is None

    # 2. Untracked, show_adult=True -> Visible
    res2 = await get_anime_detail(session, 999, show_adult=True, user_id=user_id)
    assert res2 is not None
    assert res2.anilist_id == 999

    # 3. Tracked, show_adult=False -> Visible because tracked!
    session._tracked_scalar_result = 1
    res3 = await get_anime_detail(session, 999, show_adult=False, user_id=user_id)
    assert res3 is not None
    assert res3.anilist_id == 999

# ===========================================================================
# From backend/tests/unit/test_anilist_graphql_sync.py
# ===========================================================================

def session_factory(
    mock_anime_session: InMemoryAnimeSession,
) -> async_sessionmaker[AsyncSession]:
    """Factory returning the active in-memory session."""
    def _maker() -> InMemoryAnimeSession:
        return mock_anime_session

    return _maker  # type: ignore[return-value]


def test_season_helper_functions() -> None:
    """Verify monotonic indexing, stepping, and range iteration across seasonal boundaries."""
    assert season_to_index(2025, "FALL") == 2025 * 4 + 3
    assert index_to_season(2025 * 4 + 3) == (2025, "FALL")
    assert step_season(2025, "FALL", 1) == (2026, "WINTER")
    assert step_season(2026, "WINTER", -1) == (2025, "FALL")

    seasons = iter_seasons_between((2025, "SUMMER"), (2026, "SPRING"))
    assert seasons == [
        (2025, "SUMMER"),
        (2025, "FALL"),
        (2026, "WINTER"),
        (2026, "SPRING"),
    ]

    now_winter = datetime(2026, 2, 10, tzinfo=UTC)
    assert current_season_and_year(now_winter) == (2026, "WINTER")
    now_spring = datetime(2026, 5, 10, tzinfo=UTC)
    assert current_season_and_year(now_spring) == (2026, "SPRING")
    now_summer = datetime(2026, 8, 10, tzinfo=UTC)
    assert current_season_and_year(now_summer) == (2026, "SUMMER")
    now_fall = datetime(2026, 11, 10, tzinfo=UTC)
    assert current_season_and_year(now_fall) == (2026, "FALL")


def test_clean_graphql_media_extraction() -> None:
    """Verify GraphQL media node correctly maps into a CleanedAnimeRow."""
    node = {
        "id": 16498,
        "idMal": 16498,
        "siteUrl": "https://anilist.co/anime/16498",
        "title": {
            "english": "Attack on Titan",
            "romaji": "Shingeki no Kyojin",
            "native": "進撃の巨人",
        },
        "synonyms": ["AoT", "SnK"],
        "format": "TV",
        "status": "FINISHED",
        "source": "MANGA",
        "countryOfOrigin": "JP",
        "season": "SPRING",
        "seasonYear": 2013,
        "startDate": {"year": 2013, "month": 4, "day": 7},
        "endDate": {"year": 2013, "month": 9, "day": 29},
        "episodes": 25,
        "duration": 24,
        "genres": ["Action", "Fantasy"],
        "studios": {
            "edges": [
                {
                    "isMain": True,
                    "node": {"name": "Wit Studio", "isAnimationStudio": True},
                },
                {
                    "isMain": False,
                    "node": {"name": "Production I.G", "isAnimationStudio": True},
                },
            ]
        },
        "description": "Centuries ago, mankind was slaughtered to near extinction.<br><br>",
        "coverImage": {
            "extraLarge": "https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/bx16498.jpg",
            "large": "https://s4.anilist.co/file/anilistcdn/media/anime/cover/medium/bx16498.jpg",
            "medium": "https://s4.anilist.co/file/anilistcdn/media/anime/cover/small/bx16498.jpg",
            "color": "#e45b5b",
        },
        "bannerImage": "https://s4.anilist.co/file/anilistcdn/media/anime/banner/16498.jpg",
        "isAdult": False,
        "averageScore": 84,
        "popularity": 450000,
        "nextAiringEpisode": {"episode": 2, "airingAt": 1729000000},
        "tags": [
            {
                "name": "Post-Apocalyptic",
                "category": "Setting",
                "rank": 95,
                "isMediaSpoiler": False,
                "isGeneralSpoiler": False,
            }
        ],
        "relations": {
            "edges": [
                {
                    "relationType": "SEQUEL",
                    "node": {"id": 20958, "type": "ANIME"},
                },
                {
                    "relationType": "ADAPTATION",
                    "node": {"id": 53390, "type": "MANGA"},  # Non-anime relation filtered out
                },
            ]
        },
        "recommendations": {
            "nodes": [
                {
                    "rating": 120,
                    "mediaRecommendation": {"id": 20605},
                }
            ]
        },
    }

    cleaned = clean_graphql_media(node)
    assert cleaned is not None
    assert cleaned.anilist_id == 16498
    assert cleaned.mal_id == 16498
    assert cleaned.display_title == "Attack on Titan"
    assert cleaned.title_romaji == "Shingeki no Kyojin"
    assert cleaned.format == "TV"
    assert cleaned.season == "SPRING"
    assert cleaned.season_year == 2013
    assert cleaned.start_date == "2013-04-07"
    assert cleaned.end_date == "2013-09-29"
    assert cleaned.episodes == 25
    assert cleaned.studios == ["Wit Studio", "Production I.G"]
    assert cleaned.synopsis == "Centuries ago, mankind was slaughtered to near extinction."
    assert cleaned.cover_color == "#e45b5b"
    assert cleaned.next_airing_episode == 2
    assert cleaned.next_airing_at == datetime.fromtimestamp(1729000000, tz=UTC)
    assert len(cleaned.tags) == 1
    assert cleaned.tags[0]["tag"] == "Post-Apocalyptic"
    assert len(cleaned.relations) == 1
    assert cleaned.relations[0]["related_anilist_id"] == 20958
    assert len(cleaned.recommendations) == 1
    assert cleaned.recommendations[0]["rec_anilist_id"] == 20605


@pytest.mark.asyncio
async def test_graphql_client_rate_limiting_and_backoff() -> None:
    """Verify AniListGraphQLClient handles HTTP 429 and retries."""
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    call_count = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        return httpx.Response(
            200,
            json={
                "data": {
                    "Page": {
                        "pageInfo": {"hasNextPage": False, "currentPage": 1},
                        "media": [{"id": 101, "title": {"romaji": "Test Show"}}],
                    }
                }
            },
        )

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = AniListGraphQLClient(
            http_client=http_client,
            pace_seconds=0.0,
            sleep_fn=fake_sleep,
        )
        res = await client.fetch_season(2026, "WINTER")

    assert len(res) == 1
    assert res[0]["id"] == 101
    assert call_count == 2
    assert 3.0 in sleeps


@pytest.mark.asyncio
async def test_graphql_client_fetch_by_ids_chunking() -> None:
    """Verify fetch_by_ids queries in chunks of 50."""
    seen_ids: list[list[int]] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        import json

        data = json.loads(request.content.decode("utf-8"))
        id_in = data.get("variables", {}).get("idIn", [])
        seen_ids.append(id_in)
        return httpx.Response(
            200,
            json={
                "data": {
                    "Page": {
                        "pageInfo": {"hasNextPage": False},
                        "media": [{"id": i, "title": {"romaji": f"Anime {i}"}} for i in id_in],
                    }
                }
            },
        )

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = AniListGraphQLClient(
            http_client=http_client,
            pace_seconds=0.0,
            sleep_fn=lambda _: None,
        )
        # Request 120 ids -> 3 chunks (50, 50, 20)
        req_ids = list(range(1, 121))
        results = await client.fetch_by_ids(req_ids)

    assert len(results) == 120
    assert len(seen_ids) == 3
    assert len(seen_ids[0]) == 50
    assert len(seen_ids[1]) == 50
    assert len(seen_ids[2]) == 20


@pytest.mark.asyncio
async def test_run_anilist_ingest_seed_and_graphql(
    mock_anime_session: InMemoryAnimeSession,
    mock_anime_session_maker: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """Integration test: Initial run populates Kaggle seed then syncs current season via GraphQL."""
    # 1. Create a minimal CSV fixture
    csv_file = tmp_path / "baseline_seed.csv"
    csv_file.write_text(
        "id,type,title_english,title_romaji,season,seasonYear,format,status\n"
        "1001,ANIME,Historical Hit,Historical Romaji,FALL,2024,TV,FINISHED\n"
        "1002,ANIME,Long Runner,Long Runner Romaji,FALL,2024,TV,RELEASING\n"
    )

    # 2. Fake GraphQL responses
    season_node = {
        "id": 2001,
        "title": {"english": "Current Season Anime", "romaji": "Current Season Romaji"},
        "season": "FALL",
        "seasonYear": 2026,
        "format": "TV",
        "status": "RELEASING",
        "nextAiringEpisode": {"episode": 5, "airingAt": 1792000000},
    }
    airing_node = {
        "id": 1002,
        "title": {"english": "Long Runner", "romaji": "Long Runner Romaji"},
        "season": "FALL",
        "seasonYear": 2024,
        "format": "TV",
        "status": "RELEASING",
        "nextAiringEpisode": {"episode": 1050, "airingAt": 1792500000},
    }

    def mock_handler(request: httpx.Request) -> httpx.Response:
        import json

        data = json.loads(request.content.decode("utf-8"))
        variables = data.get("variables", {})
        if "idIn" in variables:
            media = [airing_node]
        elif variables.get("formatIn"):
            media = []
        else:
            media = [season_node]

        return httpx.Response(
            200,
            json={
                "data": {
                    "Page": {
                        "pageInfo": {"hasNextPage": False},
                        "media": media,
                    }
                }
            },
        )

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        gql_client = AniListGraphQLClient(
            http_client=http_client,
            pace_seconds=0.0,
            sleep_fn=lambda _: None,
        )

        now_oct_2026 = datetime(2026, 10, 18, 12, 0, tzinfo=UTC)

        counts = await run_anilist_ingest(
            session_factory=mock_anime_session_maker,
            csv_path=csv_file,
            graphql_client=gql_client,
            now=now_oct_2026,
        )

    assert counts["seeded_from_kaggle"] is True
    assert counts["upserted"] >= 3

    # Query anime_view via catalog service to verify data is immediately visible
    trending = await list_trending_anime(mock_anime_session, season="FALL", season_year=2026)
    assert any(item.anilist_id == 2001 for item in trending.items)

    detail_long_runner = await get_anime_detail(mock_anime_session, 1002)
    assert detail_long_runner is not None
    assert detail_long_runner.next_airing_episode == 1050

# ===========================================================================
# From backend/tests/unit/test_anibridge_comparison.py
# ===========================================================================

def _make_edge(
    *,
    source_provider: str,
    source_id: int,
    source_scope: str | None,
    target_provider: str,
    target_id: int,
    target_scope: str | None,
    source_range_raw: str,
    target_range_raw: str,
    source_start: int,
    source_end: int | None,
    target_segments: list[dict[str, Any]],
    ratio: int | None = None,
) -> AniBridgeMapping:
    src_desc = f"{source_provider}:{source_id}" + (f":{source_scope}" if source_scope else "")
    tgt_desc = f"{target_provider}:{target_id}" + (f":{target_scope}" if target_scope else "")
    return AniBridgeMapping(
        id=uuid.uuid4(),
        source_provider=source_provider,
        source_id=source_id,
        source_scope=source_scope,
        source_descriptor=src_desc,
        target_provider=target_provider,
        target_id=target_id,
        target_scope=target_scope,
        target_descriptor=tgt_desc,
        source_range_raw=source_range_raw,
        target_range_raw=target_range_raw,
        source_start=source_start,
        source_end=source_end,
        target_segments=target_segments,
        ratio=ratio,
    )


class TestParserRatioValidation:
    """Verify strict equal-length checks for closed ranges when ratio is None."""

    def test_validate_ratio_segment_length_strict_when_none(self) -> None:
        assert validate_ratio_segment_length(12, 12, None) is True
        assert validate_ratio_segment_length(1, 1, None) is True
        assert validate_ratio_segment_length(1, 3, None) is False
        assert validate_ratio_segment_length(3, 1, None) is False
        assert validate_ratio_segment_length(1, 3, -3) is True
        assert validate_ratio_segment_length(1, 3, 3) is True
        assert validate_ratio_segment_length(0, 10, None) is False
        assert validate_ratio_segment_length(10, 0, None) is False

    def test_parse_anibridge_json_rejects_unequal_closed_ranges_without_ratio(self) -> None:
        payload = {
            "$meta": {"schema_version": "2.0", "version": "2026.10.19"},
            "anilist:16498": {
                "tmdb_show:1429:s1": {
                    "1-25": "1-25",  # valid 1:1
                    "26": "26-28",   # invalid without explicit ratio
                }
            },
        }
        parsed = parse_anibridge_json(payload)
        assert len(parsed.edges) == 1
        assert parsed.malformed_count == 1
        assert parsed.edges[0].source_range_raw == "1-25"

    def test_descriptor_and_range_parsing(self) -> None:
        """Validate strict descriptor parsing and range syntax handling."""
        d1 = parse_descriptor("anilist:12345")
        assert d1 is not None
        assert (d1.provider, d1.entry_id, d1.scope) == ("anilist", 12345, None)

        d2 = parse_descriptor("tmdb_show:67890:s1")
        assert d2 is not None
        assert (d2.provider, d2.entry_id, d2.scope, d2.season_number) == (
            "tmdb_show",
            67890,
            "s1",
            1,
        )

        assert parse_descriptor("anilist:") is None
        assert parse_descriptor("anilist:abc") is None
        assert parse_descriptor("tmdb_show:123") is None  # missing season scope

        seg1 = parse_single_range("e1")
        assert seg1 == ParsedRangeSegment(start=1, end=1)
        seg2 = parse_single_range("1-12")
        assert seg2 == ParsedRangeSegment(start=1, end=12)
        seg3 = parse_single_range("13-")
        assert seg3 == ParsedRangeSegment(start=13, end=None)

        target_spec = parse_target_range_spec("1-6,8-13|2")
        assert target_spec is not None
        segs, ratio = target_spec
        assert len(segs) == 2
        assert ratio == 2


class TestAtomicConflictNormalization:
    """Verify forward/reverse range chunk differences merge without false-positive conflicts."""

    def test_aot_ova_forward_reverse_chunk_mismatch_is_not_conflicting(self) -> None:
        # Forward: anilist:16498 -> tmdb_show:1429:s0 (1-2: 7-8)
        # Reverse: tmdb_show:1429:s0 -> anilist:16498 (7: 1)
        forward_edge = _make_edge(
            source_provider="anilist",
            source_id=16498,
            source_scope=None,
            target_provider="tmdb_show",
            target_id=1429,
            target_scope="s0",
            source_range_raw="1-2",
            target_range_raw="7-8",
            source_start=1,
            source_end=2,
            target_segments=[{"start": 7, "end": 8}],
        )
        reverse_edge = _make_edge(
            source_provider="tmdb_show",
            source_id=1429,
            source_scope="s0",
            target_provider="anilist",
            target_id=16498,
            target_scope=None,
            source_range_raw="7",
            target_range_raw="1",
            source_start=7,
            source_end=7,
            target_segments=[{"start": 1, "end": 1}],
        )

        assertions, rules, conflicting_tmdb_eps, conflicting_al_ids = expand_atomic_assertions(
            [forward_edge, reverse_edge],
            anime_rows_by_id={16498: {"episodes": 2}},
            season_ep_counts={(1429, 0): 10},
        )

        assert assertions == {
            (16498, 1, 1429, 0, 7),
            (16498, 2, 1429, 0, 8),
        }
        assert conflicting_tmdb_eps == set()
        assert conflicting_al_ids == set()
        assert len(rules) == 1
        assert rules[0].direction == "bidirectional"
        assert rules[0].pairs == [(1, 7), (2, 8)]

    def test_true_overlapping_claims_flagged_as_conflict(self) -> None:
        # Two different AniList entries both claim TMDB S1E1 without a ratio compression
        edge_a = _make_edge(
            source_provider="anilist",
            source_id=100,
            source_scope=None,
            target_provider="tmdb_show",
            target_id=1429,
            target_scope="s1",
            source_range_raw="1",
            target_range_raw="1",
            source_start=1,
            source_end=1,
            target_segments=[{"start": 1, "end": 1}],
        )
        edge_b = _make_edge(
            source_provider="anilist",
            source_id=200,
            source_scope=None,
            target_provider="tmdb_show",
            target_id=1429,
            target_scope="s1",
            source_range_raw="1",
            target_range_raw="1",
            source_start=1,
            source_end=1,
            target_segments=[{"start": 1, "end": 1}],
        )

        _, _, conflicting_tmdb_eps, conflicting_al_ids = expand_atomic_assertions(
            [edge_a, edge_b],
            anime_rows_by_id={100: {"episodes": 1}, 200: {"episodes": 1}},
            season_ep_counts={(1429, 1): 1},
        )
        assert (1429, 1, 1) in conflicting_tmdb_eps
        assert 100 in conflicting_al_ids
        assert 200 in conflicting_al_ids


class _SyncResult:
    """Synchronous Result double for SQLAlchemy execute results."""

    def __init__(self, value: Any = None, mappings_value: list[Any] | None = None) -> None:
        self._value = value
        self._mappings_value = mappings_value or []

    def scalar_one_or_none(self) -> Any:
        if isinstance(self._value, list):
            return self._value[0] if self._value else None
        return self._value

    def scalars(self) -> _SyncResult:
        return self

    def all(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []

    def first(self) -> Any:
        if isinstance(self._value, list):
            return self._value[0] if self._value else None
        return self._value

    def mappings(self) -> _SyncResult:
        return _SyncResult(value=self._mappings_value)


class _SessionContextMock:
    def __init__(self, session: Any) -> None:
        self.session = session

    async def __aenter__(self) -> Any:
        return self.session

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        pass


class _MockComparisonSession:
    """In-memory AsyncSession mock returning controlled query results for comparison engine."""

    def __init__(
        self,
        mappings: list[AniBridgeMapping],
        anime_rows: list[dict[str, Any]],
        relations: list[dict[str, Any]] | None = None,
        watch_rows: list[tuple[uuid.UUID, int | None, int | None]] | None = None,
        library_rows: list[tuple[uuid.UUID, str]] | None = None,
        rating_rows: list[tuple[uuid.UUID, int]] | None = None,
    ) -> None:
        self._rating_rows = rating_rows or []
        self._mappings = mappings
        self._anime_rows = {r["anilist_id"]: r for r in anime_rows}
        self._relations = relations or []
        self._watch_rows = watch_rows or []
        self._library_rows = library_rows or []

    async def execute(self, stmt: Any, params: Any = None) -> _SyncResult:
        sql = str(stmt)
        params = params or {}
        compiled_params: dict[str, Any] = {}
        if hasattr(stmt, "compile"):
            with contextlib.suppress(Exception):
                compiled_params = stmt.compile().params
        combined = {**compiled_params, **params}

        # 1. Dataset meta query
        if "FROM anibridge_dataset_meta" in sql:
            return _SyncResult(
                value=AniBridgeDatasetMeta(
                    id=1,
                    schema_version="2.0",
                    dataset_version="2026.10.19",
                    source_url="https://example.com/mappings.json",
                    entry_count=len(self._mappings),
                )
            )

        # 2. Ingestion runs query
        if "FROM ingestion_runs" in sql:
            return _SyncResult(value=("done", None))

        # 3. AniBridge mappings query
        if "FROM anibridge_mappings" in sql:
            int_vals = {v for v in combined.values() if isinstance(v, int)}
            for v in combined.values():
                if isinstance(v, (list, tuple, set)):
                    int_vals.update(item for item in v if isinstance(item, int))
            if int_vals:
                matched = [
                    m
                    for m in self._mappings
                    if m.source_id in int_vals or m.target_id in int_vals
                ]
            else:
                matched = list(self._mappings)
            return _SyncResult(value=matched)

        # 4. Anime relations query
        if "FROM anime_relations" in sql:
            select_clause = sql.split("FROM")[0]
            if "anime_relations.anilist_id" in select_clause:
                tuples = [
                    (r.get("anilist_id", 101), r["related_anilist_id"], r["relation_type"])
                    for r in self._relations
                ]
            else:
                tuples = [
                    (r["related_anilist_id"], r["relation_type"])
                    for r in self._relations
                ]
            return _SyncResult(value=tuples, mappings_value=self._relations)

        # 5. Anime view query
        if "FROM anime_view" in sql:
            int_vals = {v for v in combined.values() if isinstance(v, int)}
            for v in combined.values():
                if isinstance(v, (list, tuple, set)):
                    int_vals.update(item for item in v if isinstance(item, int))
            matched_rows = [
                self._anime_rows[aid]
                for aid in self._anime_rows
                if not int_vals or aid in int_vals
            ]
            return _SyncResult(mappings_value=matched_rows)

        # 6. Watch events query
        if "FROM watch_events" in sql:
            return _SyncResult(value=self._watch_rows)

        # 7. Library entries query
        if "FROM library_entries" in sql:
            return _SyncResult(value=self._library_rows)

        # 8. Ratings query
        if "FROM ratings" in sql:
            return _SyncResult(value=self._rating_rows)

        return _SyncResult()


class TestTmdbImdbEnrichment:
    """Verify TMDB external_ids extraction and IMDb ratings joins."""

    @pytest.mark.asyncio
    async def test_get_tmdb_show_seasons_for_comparison_enrichment(self) -> None:
        mock_client = AsyncMock()
        show_payload = {
            "id": 1429,
            "name": "Attack on Titan",
            "poster_path": "/poster.jpg",
            "backdrop_path": "/backdrop.jpg",
            "first_air_date": "2013-04-07",
            "vote_average": 8.7,
            "vote_count": 5500,
            "external_ids": {"imdb_id": "tt2560140"},
            "seasons": [
                {
                    "season_number": 1,
                    "name": "Season 1",
                    "episode_count": 25,
                    "vote_average": 8.6,
                }
            ],
        }
        mock_client.fetch_details.return_value = show_payload
        mock_client.get_tv_details.return_value = show_payload
        season_payload = {
            "season_number": 1,
            "episodes": [
                {
                    "episode_number": 1,
                    "name": "To You, in 2000 Years",
                    "overview": "The fall of Shiganshina.",
                    "air_date": "2013-04-07",
                    "runtime": 24,
                    "still_path": "/ep1.jpg",
                    "vote_average": 8.9,
                }
            ],
        }
        mock_client.fetch_season_details.return_value = season_payload
        mock_client.get_tv_season.return_value = season_payload
        mock_client.get_tv_season_details.return_value = season_payload

        mock_session = AsyncMock(spec=AsyncSession)

        async def _fake_execute(stmt: Any, params: Any = None) -> _SyncResult:
            sql = str(stmt)
            if "FROM shows" in sql:
                return _SyncResult(value=None)
            if "FROM imdb_ratings" in sql and "JOIN imdb_episodes" not in sql:
                # Show rating
                return _SyncResult(value=(9.1, 450000))
            if "JOIN imdb_ratings" in sql:
                # Episode rating: (season, episode, rating, votes)
                return _SyncResult(value=[(1, 1, 9.2, 12000)])
            return _SyncResult()

        mock_session.execute.side_effect = _fake_execute

        bundle = await get_tmdb_show_seasons_for_comparison(
            mock_session,
            1429,
            tmdb_client=mock_client,
        )

        assert bundle is not None
        assert bundle["tmdb_id"] == 1429
        assert bundle["name"] == "Attack on Titan"
        assert bundle["imdb_id"] == "tt2560140"
        assert bundle["imdb_rating"] == 9.1
        assert bundle["imdb_votes"] == 450000
        assert bundle["tmdb_vote_average"] == 8.7
        assert bundle["tmdb_vote_count"] == 5500
        assert len(bundle["seasons"]) == 1

        s1 = bundle["seasons"][0]
        assert s1["season_number"] == 1
        assert s1["imdb_rating"] == 9.2
        assert len(s1["episodes"]) == 1
        assert s1["episodes"][0]["imdb_rating"] == 9.2
        assert s1["episodes"][0]["imdb_votes"] == 12000


class TestSeasonFirstGrouping:
    """Verify Season-First grouping: main_seasons, specials_season, and other_related_entries."""

    @pytest.mark.asyncio
    async def test_season_first_hierarchy_structure(self) -> None:
        # AL 101 -> TMDB 500 S1 (Single-part season)
        edge_s1 = _make_edge(
            source_provider="anilist",
            source_id=101,
            source_scope=None,
            target_provider="tmdb_show",
            target_id=500,
            target_scope="s1",
            source_range_raw="1-12",
            target_range_raw="1-12",
            source_start=1,
            source_end=12,
            target_segments=[{"start": 1, "end": 12}],
        )
        # AL 102 -> TMDB 500 S2 Part 1
        edge_s2_p1 = _make_edge(
            source_provider="anilist",
            source_id=102,
            source_scope=None,
            target_provider="tmdb_show",
            target_id=500,
            target_scope="s2",
            source_range_raw="1-12",
            target_range_raw="1-12",
            source_start=1,
            source_end=12,
            target_segments=[{"start": 1, "end": 12}],
        )
        # AL 103 -> TMDB 500 S2 Part 2
        edge_s2_p2 = _make_edge(
            source_provider="anilist",
            source_id=103,
            source_scope=None,
            target_provider="tmdb_show",
            target_id=500,
            target_scope="s2",
            source_range_raw="1-12",
            target_range_raw="13-24",
            source_start=1,
            source_end=12,
            target_segments=[{"start": 13, "end": 24}],
        )
        # AL 104 -> TMDB 500 S0 (Specials)
        edge_s0 = _make_edge(
            source_provider="anilist",
            source_id=104,
            source_scope=None,
            target_provider="tmdb_show",
            target_id=500,
            target_scope="s0",
            source_range_raw="1-2",
            target_range_raw="1-2",
            source_start=1,
            source_end=2,
            target_segments=[{"start": 1, "end": 2}],
        )

        anime_rows = [
            {
                "media_id": uuid.uuid4(),
                "anilist_id": 101,
                "mal_id": 201,
                "display_title": "Hero Anime S1",
                "episodes": 12,
                "mal_score": 8.5,
                "anilist_average_score": 85,
            },
            {
                "media_id": uuid.uuid4(),
                "anilist_id": 102,
                "mal_id": 202,
                "display_title": "Hero Anime S2 Part 1",
                "episodes": 12,
                "mal_score": 8.4,
                "anilist_average_score": 84,
            },
            {
                "media_id": uuid.uuid4(),
                "anilist_id": 103,
                "mal_id": 203,
                "display_title": "Hero Anime S2 Part 2",
                "episodes": 12,
                "mal_score": 8.6,
                "anilist_average_score": 86,
            },
            {
                "media_id": uuid.uuid4(),
                "anilist_id": 104,
                "mal_id": 204,
                "display_title": "Hero Anime OVA",
                "episodes": 2,
                "mal_score": 7.8,
                "anilist_average_score": 78,
            },
            {
                "media_id": uuid.uuid4(),
                "anilist_id": 999,
                "mal_id": 299,
                "display_title": "Hero Anime The Movie",
                "episodes": 1,
                "format": "MOVIE",
                "mal_score": 8.2,
                "anilist_average_score": 82,
            },
        ]

        relations = [
            {"related_anilist_id": 102, "relation_type": "SEQUEL"},
            {"related_anilist_id": 104, "relation_type": "SIDE_STORY"},
            {"related_anilist_id": 999, "relation_type": "SIDE_STORY"},  # Unmapped movie
        ]

        mock_session = _MockComparisonSession(
            [edge_s1, edge_s2_p1, edge_s2_p2, edge_s0],
            anime_rows,
            relations,
        )

        fake_tmdb_bundle = {
            "tmdb_id": 500,
            "name": "Hero Anime TV",
            "poster_path": "/tv_poster.jpg",
            "backdrop_path": "/tv_backdrop.jpg",
            "first_air_date": "2024-04-01",
            "tmdb_url": "https://www.themoviedb.org/tv/500",
            "tmdb_vote_average": 8.8,
            "tmdb_vote_count": 1200,
            "imdb_id": "tt9999999",
            "imdb_rating": 8.9,
            "imdb_votes": 35000,
            "imdb_url": "https://www.imdb.com/title/tt9999999/",
            "seasons": [
                {
                    "season_number": 0,
                    "name": "Specials",
                    "episode_count": 5,
                    "poster_path": "/s0.jpg",
                    "episodes": [
                        {"episode_number": i, "name": f"Special {i}"} for i in range(1, 6)
                    ],
                },
                {
                    "season_number": 1,
                    "name": "Season 1",
                    "episode_count": 12,
                    "poster_path": "/s1.jpg",
                    "tmdb_vote_average": 8.5,
                    "imdb_rating": 8.7,
                    "episodes": [
                        {"episode_number": i, "name": f"Ep {i}"} for i in range(1, 13)
                    ],
                },
                {
                    "season_number": 2,
                    "name": "Season 2",
                    "episode_count": 24,
                    "poster_path": "/s2.jpg",
                    "tmdb_vote_average": 8.7,
                    "imdb_rating": 8.9,
                    "episodes": [
                        {"episode_number": i, "name": f"S2 Ep {i}"} for i in range(1, 25)
                    ],
                },
            ],
        }

        with patch(
            "app.anime.comparison.get_tmdb_show_seasons_for_comparison",
            return_value=fake_tmdb_bundle,
        ):
            comparison = await build_anime_tmdb_comparison(
                mock_session,  # type: ignore[arg-type]
                focal_anilist_id=101,
            )

        assert comparison is not None
        assert comparison.show_metadata is not None
        assert comparison.show_metadata.tmdb_id == 500
        assert comparison.show_metadata.imdb_rating == 8.9

        # Verify main_seasons: S1 (single-part) and S2 (multi-part)
        assert len(comparison.main_seasons) == 2
        s1 = comparison.main_seasons[0]
        assert s1.season_number == 1
        assert s1.is_multi_part is False
        assert s1.mal_score == 8.5
        assert s1.anilist_score == 85
        assert len(s1.parts) == 1

        s2 = comparison.main_seasons[1]
        assert s2.season_number == 2
        assert s2.is_multi_part is True
        assert s2.mal_score is None  # Multi-part seasons do not collapse score into parent
        assert len(s2.parts) == 2
        assert s2.parts[0].part_label == "Part 1"
        assert s2.parts[0].mal_score == 8.4
        assert s2.parts[1].part_label == "Part 2"
        assert s2.parts[1].mal_score == 8.6

        # Verify specials_season (S0 drawer)
        assert comparison.specials_season is not None
        assert comparison.specials_season.season_number == 0
        assert comparison.specials_season.mapped_anime_count == 1
        assert comparison.specials_season.total_episodes == 5
        # Episodes 3-5 in S0 are unmapped
        assert comparison.specials_season.unmapped_ranges == [EpisodeRangeSpan(start=3, end=5)]

        # Verify other_related_entries contains ONLY unmapped AL 999 (movie),
        # not AL 102 (in S2) or AL 104 (in S0)
        assert len(comparison.other_related_entries) == 1
        rel_movie = comparison.other_related_entries[0]
        assert rel_movie.anilist_id == 999
        assert rel_movie.display_title == "Hero Anime The Movie"

    @pytest.mark.asyncio
    async def test_season_first_hierarchy_with_user_tracking(self) -> None:
        edge_s1 = _make_edge(
            source_provider="anilist",
            source_id=101,
            source_scope=None,
            target_provider="tmdb_show",
            target_id=500,
            target_scope="s1",
            source_range_raw="1-12",
            target_range_raw="1-12",
            source_start=1,
            source_end=12,
            target_segments=[{"start": 1, "end": 12}],
        )
        mid_101 = uuid.uuid4()
        user_id = uuid.uuid4()
        anime_rows = [
            {
                "media_id": mid_101,
                "anilist_id": 101,
                "mal_id": 201,
                "display_title": "Hero Anime S1",
                "episodes": 12,
                "mal_score": 8.5,
                "anilist_average_score": 85,
            }
        ]
        watch_rows = [(mid_101, ep) for ep in range(1, 6)]  # 5 episodes watched (mid, ep_num)
        library_rows = [(mid_101, "watching")]

        mock_session = _MockComparisonSession(
            [edge_s1],
            anime_rows,
            [],
            watch_rows=watch_rows,
            library_rows=library_rows,
            rating_rows=[(mid_101, 9)],
        )

        fake_tmdb_bundle = {
            "tmdb_id": 500,
            "name": "Hero Anime TV",
            "poster_path": "/tv_poster.jpg",
            "backdrop_path": "/tv_backdrop.jpg",
            "first_air_date": "2024-04-01",
            "tmdb_url": "https://www.themoviedb.org/tv/500",
            "tmdb_vote_average": 8.8,
            "tmdb_vote_count": 1200,
            "imdb_id": "tt9999999",
            "imdb_rating": 8.9,
            "imdb_votes": 35000,
            "imdb_url": "https://www.imdb.com/title/tt9999999/",
            "seasons": [
                {
                    "season_number": 1,
                    "name": "Season 1",
                    "episode_count": 12,
                    "poster_path": "/s1.jpg",
                    "tmdb_vote_average": 8.5,
                    "imdb_rating": 8.7,
                    "episodes": [
                        {"episode_number": i, "name": f"Ep {i}"} for i in range(1, 13)
                    ],
                }
            ],
        }

        with patch(
            "app.anime.comparison.get_tmdb_show_seasons_for_comparison",
            return_value=fake_tmdb_bundle,
        ):
            comparison = await build_anime_tmdb_comparison(
                mock_session,  # type: ignore[arg-type]
                focal_anilist_id=101,
                user_id=user_id,
            )

        assert comparison is not None
        assert len(comparison.main_seasons) == 1
        s1 = comparison.main_seasons[0]
        assert s1.episodes_watched == 5
        assert len(s1.parts) == 1
        assert s1.parts[0].episodes_watched == 5
        assert s1.parts[0].library_status == "watching"
        # Title-level user rating of the mapped anime entry surfaces on the season + part
        assert s1.user_rating == 9
        assert s1.parts[0].user_rating == 9


@pytest.mark.asyncio
async def test_anibridge_refresh_failure_preserves_last_good_dataset() -> None:
    """Ensure a failed network download retains previous mappings."""
    mock_run = IngestionRun(
        id=uuid.uuid4(),
        source="anibridge",
        status="running",
        started_at=datetime.now(UTC),
    )
    mock_session = AsyncMock(spec=AsyncSession)
    mock_session.execute.return_value = _SyncResult(value=mock_run)

    def fake_session_factory() -> _SessionContextMock:
        return _SessionContextMock(mock_session)

    with patch(
        "app.ingestion.anibridge.job._download_mappings_json",
        side_effect=httpx.ConnectError("Network unreachable"),
    ), pytest.raises(httpx.ConnectError):
        await run_anibridge_sync(
            job_id=uuid.uuid4(),
            payload={},
            session_factory=fake_session_factory,  # type: ignore[arg-type]
        )

    assert mock_run.status == "failed"


def test_episode_range_translation_and_ratios() -> None:
    """Test 1:1, positive ratio, negative ratio, and open-ended translation."""
    pairs, is_open = translate_edge_episode_pairs(
        source_start=1,
        source_end=12,
        target_segments=[{"start": 1, "end": 12}],
        ratio=None,
    )
    assert not is_open
    assert len(pairs) == 12
    assert pairs == [(i, i) for i in range(1, 13)]

    # Positive ratio (2:1): AL 1-6 -> TM 1-12 (ratio 2)
    pairs, is_open = translate_edge_episode_pairs(
        source_start=1,
        source_end=6,
        target_segments=[{"start": 1, "end": 12}],
        ratio=2,
    )
    assert not is_open
    assert len(pairs) == 12
    assert pairs[0] == (1, 1)
    assert pairs[1] == (1, 2)
    assert pairs[-1] == (6, 12)

    # Negative ratio (1:2): AL 1-12 -> TM 1-6 (ratio -2)
    pairs, is_open = translate_edge_episode_pairs(
        source_start=1,
        source_end=12,
        target_segments=[{"start": 1, "end": 6}],
        ratio=-2,
    )
    assert not is_open
    assert len(pairs) == 12
    assert pairs[0] == (1, 1)
    assert pairs[1] == (2, 1)
    assert pairs[-1] == (12, 6)

# ===========================================================================
# From backend/tests/unit/test_kaggle_downloader.py
# ===========================================================================

def test_download_dataset_public_zero_credentials(tmp_path: Path) -> None:
    """Public datasets require no Kaggle credentials and download successfully."""
    dataset_dir = tmp_path / "mock_download"
    dataset_dir.mkdir()
    target_csv = dataset_dir / TARGET_FILENAME
    target_csv.write_text("id,title\n1,Cowboy Bebop\n", encoding="utf-8")

    # Clear env vars if present
    os.environ.pop("KAGGLE_USERNAME", None)
    os.environ.pop("KAGGLE_KEY", None)

    mock_settings = Settings(kaggle_username="", kaggle_key="")

    with (
        patch("app.ingestion.anilist.downloader.get_settings", return_value=mock_settings),
        patch("kagglehub.dataset_download", return_value=str(dataset_dir)) as mock_download,
    ):
        result = download_dataset(
            dataset_handle=KAGGLE_DATASET_HANDLE,
            target_filename=TARGET_FILENAME,
            force_download=False,
            cache_dir=tmp_path / "cache",
        )

        assert result == target_csv
        assert result.exists()
        mock_download.assert_called_once_with(
            handle=KAGGLE_DATASET_HANDLE,
            force_download=False,
        )
        # Ensure no credential env vars were forced
        assert "KAGGLE_USERNAME" not in os.environ
        assert "KAGGLE_KEY" not in os.environ


def test_download_dataset_passes_optional_credentials(tmp_path: Path) -> None:
    """If optional credentials are provided in settings, they are populated into os.environ."""
    dataset_dir = tmp_path / "mock_download"
    dataset_dir.mkdir()
    target_csv = dataset_dir / TARGET_FILENAME
    target_csv.write_text("id,title\n1,Cowboy Bebop\n", encoding="utf-8")

    mock_settings = Settings(kaggle_username="testuser", kaggle_key="testkey123")

    with (
        patch("app.ingestion.anilist.downloader.get_settings", return_value=mock_settings),
        patch("kagglehub.dataset_download", return_value=str(dataset_dir)),
    ):
        try:
            result = download_dataset(cache_dir=tmp_path / "cache")
            assert result == target_csv
            assert os.environ.get("KAGGLE_USERNAME") == "testuser"
            assert os.environ.get("KAGGLE_KEY") == "testkey123"
        finally:
            os.environ.pop("KAGGLE_USERNAME", None)
            os.environ.pop("KAGGLE_KEY", None)


def test_download_dataset_directory_only_when_no_target(tmp_path: Path) -> None:
    """When target_filename is None, returns the downloaded directory path."""
    dataset_dir = tmp_path / "mock_download"
    dataset_dir.mkdir()

    with patch("kagglehub.dataset_download", return_value=str(dataset_dir)):
        result = download_dataset(target_filename=None)
        assert result == dataset_dir


def test_download_dataset_recursive_and_suffix_fallbacks(tmp_path: Path) -> None:
    """Fallback search finds target file in subdirectories or matches the extension."""
    dataset_dir = tmp_path / "mock_download"
    nested_dir = dataset_dir / "nested_subfolder"
    nested_dir.mkdir(parents=True)

    # 1. Recursive exact match
    nested_file = nested_dir / "custom_data.csv"
    nested_file.write_text("id\n1", encoding="utf-8")

    with patch("kagglehub.dataset_download", return_value=str(dataset_dir)):
        found = download_dataset(target_filename="custom_data.csv")
        assert found == nested_file

    # 2. Suffix fallback when target filename differs
    with patch("kagglehub.dataset_download", return_value=str(dataset_dir)):
        found_suffix = download_dataset(target_filename="different_name.csv")
        assert found_suffix == nested_file


def test_download_dataset_raises_when_file_not_found(tmp_path: Path) -> None:
    """Raises FileNotFoundError if target file and suffix candidates are missing."""
    dataset_dir = tmp_path / "empty_dir"
    dataset_dir.mkdir()

    with (
        patch("kagglehub.dataset_download", return_value=str(dataset_dir)),
        pytest.raises(FileNotFoundError, match=r"File missing\.csv not found"),
    ):
        download_dataset(target_filename="missing.csv")


def test_job_download_kaggle_csv_delegates_to_download_dataset(tmp_path: Path) -> None:
    """download_dataset respects custom cache_dir and locates target file."""
    dataset_dir = tmp_path / "anilist_download"
    dataset_dir.mkdir(parents=True)
    csv_file = dataset_dir / TARGET_FILENAME
    csv_file.write_text("dummy", encoding="utf-8")

    with patch("kagglehub.dataset_download", return_value=str(dataset_dir)) as mock_dl:
        result = download_dataset(cache_dir=tmp_path / "anilist")
        assert result == csv_file
        mock_dl.assert_called_once_with(
            handle=KAGGLE_DATASET_HANDLE,
            force_download=False,
        )
        assert os.environ.get("KAGGLEHUB_CACHE") == str((tmp_path / "anilist").resolve())

# ===========================================================================
# From backend/tests/unit/test_seed_mal_csv.py
# ===========================================================================

def test_parse_csv_row_valid() -> None:
    row = {
        "mal_id": "1",
        "score": "8.75",
        "members": "2,081,941",
        "mal_url": "https://myanimelist.net/anime/1/Cowboy_Bebop",
    }
    result = parse_csv_row(row)
    assert result is not None
    assert result["mal_id"] == 1
    assert result["score"] == Decimal("8.75")
    assert result["members"] == 2081941
    assert result["mal_url"] == "https://myanimelist.net/anime/1/Cowboy_Bebop"


def test_parse_csv_row_fallbacks_and_defaults() -> None:
    # URL default, N/A score
    row = {
        "mal_id": "52991",
        "score": "N/A",
        "members": "",
        "mal_url": "",
    }
    result = parse_csv_row(row)
    assert result is not None
    assert result["mal_id"] == 52991
    assert result["score"] is None
    assert result["members"] == 0
    assert result["mal_url"] == "https://myanimelist.net/anime/52991"


def test_parse_csv_row_invalid_ids() -> None:
    assert parse_csv_row({"mal_id": "0", "score": "8.0"}) is None
    assert parse_csv_row({"mal_id": "-5", "score": "8.0"}) is None
    assert parse_csv_row({"mal_id": "abc", "score": "8.0"}) is None
    assert parse_csv_row({"mal_id": "", "score": "8.0"}) is None


def test_parse_csv_row_invalid_scores() -> None:
    row1 = {"mal_id": "10", "score": "0.00"}
    res1 = parse_csv_row(row1)
    assert res1 is not None and res1["score"] is None

    row2 = {"mal_id": "10", "score": "10.50"}
    res2 = parse_csv_row(row2)
    assert res2 is not None and res2["score"] is None

    row3 = {"mal_id": "10", "score": "invalid"}
    res3 = parse_csv_row(row3)
    assert res3 is not None and res3["score"] is None


@pytest.mark.asyncio
async def test_seed_mal_csv_file_not_found(tmp_path: Path) -> None:
    missing_file = tmp_path / "nonexistent.csv"
    with pytest.raises(FileNotFoundError):
        await seed_mal_csv(missing_file)


@pytest.mark.asyncio
async def test_seed_mal_csv_success(tmp_path: Path) -> None:
    csv_file = tmp_path / "test_mal.csv"
    csv_file.write_text(
        "mal_id,score,members,mal_url\n"
        "1,8.75,2081941,https://myanimelist.net/anime/1\n"
        "invalid,9.00,100,https://myanimelist.net/anime/bad\n"
        "5,8.38,420000,\n",
        encoding="utf-8",
    )

    upserted_rows: list[dict[str, object]] = []

    async def fake_upsert_batch(session: object, rows: list[dict[str, object]]) -> int:
        upserted_rows.extend(rows)
        return len(rows)

    mock_session = AsyncMock()
    mock_session_maker = MagicMock()
    mock_session_maker.return_value.__aenter__.return_value = mock_session
    mock_session_maker.return_value.__aexit__.return_value = None

    with (
        patch("scripts.seed_mal_csv.async_session_maker", mock_session_maker),
        patch("scripts.seed_mal_csv.upsert_mal_stats_batch", side_effect=fake_upsert_batch),
        patch("scripts.seed_mal_csv.engine", AsyncMock()),
    ):
        upserted, skipped = await seed_mal_csv(csv_file, batch_size=1)

    assert upserted == 2
    assert skipped == 1
    assert len(upserted_rows) == 2
    assert upserted_rows[0]["mal_id"] == 1
    assert upserted_rows[1]["mal_id"] == 5

# ===========================================================================
# From backend/tests/unit/test_ui_foundation_slice2.py
# ===========================================================================

def test_screen_card_and_anime_card_schemas_have_library_fields() -> None:
    """Verify ScreenCardItem and AnimeCardItem expose in_library and library_status."""
    screen_card = ScreenCardItem(
        kind="movie",
        tmdb_id=101,
        title="Test Movie",
        in_library=True,
        library_status="watching",
    )
    assert screen_card.in_library is True
    assert screen_card.library_status == "watching"

    anime_card = AnimeCardItem(
        media_id=uuid.uuid4(),
        anilist_id=202,
        display_title="Test Anime",
        anilist_url="https://anilist.co/anime/202",
        in_library=True,
        library_status="completed",
        mal_score=8.45,
        anilist_average_score=85,
    )
    assert anime_card.in_library is True
    assert anime_card.library_status == "completed"
    assert anime_card.mal_score == 8.45
    assert anime_card.anilist_average_score == 85


def test_anime_catalog_response_schema() -> None:
    """Verify AnimeCatalogResponse schema handles seasonal fields without fallback flags."""
    resp = AnimeCatalogResponse(
        items=[],
        next_cursor=None,
        season="WINTER",
        season_year=2026,
    )
    assert resp.season == "WINTER"
    assert resp.season_year == 2026
    assert resp.next_cursor is None

# ===========================================================================
# Section: M1 Regressions & Filter Coverage
# ===========================================================================

@pytest.mark.asyncio
async def test_regression_1_hide_unmapped_resolution() -> None:
    """1. list_anime respects explicit hide_unmapped param and user_preferences fallback."""
    executed_sql: list[str] = []

    class _CaptureSession:
        async def execute(self, stmt: Any) -> Any:
            executed_sql.append(str(stmt).lower())
            mock_res = MagicMock()
            mock_res.scalars.return_value.all.return_value = []
            return mock_res

    sess = _CaptureSession()

    # Explicit True overrides False preference
    executed_sql.clear()
    await list_anime(
        sess,  # type: ignore[arg-type]
        hide_unmapped=True,
        user_preferences={"hide_unmapped_anime": False},
    )
    assert any("anibridge" in s for s in executed_sql)

    # Explicit False overrides True preference
    executed_sql.clear()
    await list_anime(
        sess,  # type: ignore[arg-type]
        hide_unmapped=False,
        user_preferences={"hide_unmapped_anime": True},
    )
    assert not any("anibridge" in s for s in executed_sql)

    # None falls back to user_preferences
    executed_sql.clear()
    await list_anime(
        sess,  # type: ignore[arg-type]
        hide_unmapped=None,
        user_preferences={"hide_unmapped_anime": True},
    )
    assert any("anibridge" in s for s in executed_sql)


@pytest.mark.asyncio
async def test_anime_hide_unmapped_and_unreleased_clauses() -> None:
    """Verify list_anime respects hide_unmapped and hide_unreleased flags."""
    executed_clauses: list[str] = []
    executed_params: list[dict[str, Any]] = []

    class _CaptureSession:
        async def execute(self, stmt: Any) -> Any:
            executed_clauses.append(str(stmt))
            compiled = stmt.compile()
            executed_params.append(dict(compiled.params))
            mock_res = MagicMock()
            mock_res.scalars.return_value.all.return_value = []
            return mock_res

    sess = _CaptureSession()

    # 1. hide_unmapped=True adds anibridge check
    await list_anime(sess, hide_unmapped=True, limit=10)  # type: ignore[arg-type]
    assert any("anibridge" in c.lower() for c in executed_clauses)

    # 2. hide_unreleased=True filters NOT_YET_RELEASED
    executed_clauses.clear()
    executed_params.clear()
    await list_anime(sess, hide_unreleased=True, limit=10)  # type: ignore[arg-type]
    assert any("distinct from" in c.lower() for c in executed_clauses)
    assert any("NOT_YET_RELEASED" in p.values() for p in executed_params)


# ===========================================================================
# Min score provider toggle (AniList vs MAL)
# ===========================================================================


class _CapturingSession:
    """Session double that records the compiled SQL of the catalog query."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    async def execute(self, stmt: Any, *args: Any, **kwargs: Any) -> Any:
        from sqlalchemy.dialects import postgresql

        self.sql.append(
            str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        )
        result = MagicMock()
        result.all.return_value = []
        return result


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("score_source", "expected", "unexpected"),
    [
        ("anilist", "anime_view.anilist_average_score >= 75", "anime_view.mal_score >="),
        ("mal", "anime_view.mal_score >= 7.5", "anime_view.anilist_average_score >="),
    ],
)
async def test_list_anime_min_score_respects_score_source(
    score_source: str, expected: str, unexpected: str
) -> None:
    session = _CapturingSession()
    await list_anime(
        session,  # type: ignore[arg-type]
        min_score=7.5,
        score_source=score_source,  # type: ignore[arg-type]
    )
    sql = session.sql[0]
    assert expected in sql
    assert unexpected not in sql


@pytest.mark.asyncio
async def test_list_anime_without_min_score_adds_no_score_filter() -> None:
    session = _CapturingSession()
    await list_anime(session, score_source="mal")  # type: ignore[arg-type]
    sql = session.sql[0]
    assert "mal_score >=" not in sql
    assert "anilist_average_score >=" not in sql
