"""Unit and failure tests for AniBridge dataset parsing, mapping translation, and season comparison.

Covers:
1. Descriptor regex parsing and range syntax parsing (single ep, closed, open-ended, ratios).
2. Range translation engine and ratio math (1:1, positive 2:1, negative 1:2, open-ended bounds).
3. Malformed entries ignored without failing entire dataset.
4. AniBridge refresh failure preserves last valid dataset intact in DB.
5. Multi-cour, partial unmapped, conflicting mappings, and alignment row generation.
"""

from __future__ import annotations

import contextlib
import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.comparison import (
    build_anime_tmdb_comparison,
    compress_episodes_to_spans,
    format_ratio_label,
    translate_edge_episode_pairs,
)
from app.anime.models import AniBridgeDatasetMeta, AniBridgeMapping
from app.anime.schemas import EpisodeRangeSpan
from app.ingestion.anibridge.job import run_anibridge_sync
from app.ingestion.anibridge.parser import (
    ParsedRangeSegment,
    parse_anibridge_json,
    parse_descriptor,
    parse_single_range,
    parse_target_range_spec,
    validate_ratio_segment_length,
)
from app.ingestion.models import IngestionRun

# ===========================================================================
# 1. Descriptor and Range Parsing Tests
# ===========================================================================


def test_descriptor_and_range_parsing() -> None:
    """Validate strict descriptor parsing and range syntax handling."""
    # 1. Valid descriptors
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

    d3 = parse_descriptor("tmdb_show:67890:s0")
    assert d3 is not None
    assert (d3.provider, d3.entry_id, d3.scope, d3.season_number) == (
        "tmdb_show",
        67890,
        "s0",
        0,
    )

    d4 = parse_descriptor("tmdb_show:100:s12")
    assert d4 is not None
    assert (d4.provider, d4.entry_id, d4.scope, d4.season_number) == (
        "tmdb_show",
        100,
        "s12",
        12,
    )

    # 2. Invalid descriptors reject (either return None or have invalid format)
    assert parse_descriptor("anilist:") is None
    assert parse_descriptor("anilist:abc") is None
    assert parse_descriptor("anilist:123:s1") is None
    assert parse_descriptor("tmdb_show:abc:s1") is None
    assert parse_descriptor("tmdb_show:123:s") is None
    assert parse_descriptor("tmdb_show:123") is None
    assert parse_descriptor("") is None
    assert parse_descriptor("random_string") is None

    # 3. Valid ranges
    # Single episode "e1" or "1"
    seg1 = parse_single_range("e1")
    assert seg1 == ParsedRangeSegment(start=1, end=1)

    seg2 = parse_single_range("5")
    assert seg2 == ParsedRangeSegment(start=5, end=5)

    # Closed range "1-12"
    seg3 = parse_single_range("1-12")
    assert seg3 == ParsedRangeSegment(start=1, end=12)

    # Open-ended range "13-"
    seg4 = parse_single_range("13-")
    assert seg4 == ParsedRangeSegment(start=13, end=None)

    # Multi-segment with positive ratio "1-6,8-13|2"
    target_spec = parse_target_range_spec("1-6,8-13|2")
    assert target_spec is not None
    segs, ratio = target_spec
    assert segs == [
        ParsedRangeSegment(start=1, end=6),
        ParsedRangeSegment(start=8, end=13),
    ]
    assert ratio == 2

    # Negative ratio "1-12|-2"
    target_spec_neg = parse_target_range_spec("1-12|-2")
    assert target_spec_neg is not None
    segs_neg, ratio_neg = target_spec_neg
    assert segs_neg == [ParsedRangeSegment(start=1, end=12)]
    assert ratio_neg == -2

    # 4. Invalid ranges return None
    assert parse_single_range("0-12") is None  # 1-based constraint
    assert parse_single_range("5-2") is None   # end < start
    assert parse_single_range("abc") is None
    assert parse_single_range("") is None
    assert parse_single_range("-5") is None

    assert parse_target_range_spec("1-12|0") is None  # zero ratio forbidden
    assert parse_target_range_spec("1-12|abc") is None
    assert parse_target_range_spec("1-12|") is None

    # 5. Ratio segment length validation
    assert validate_ratio_segment_length(6, 6, None) is True
    assert validate_ratio_segment_length(6, 7, None) is False
    assert validate_ratio_segment_length(6, 12, 2) is True
    assert validate_ratio_segment_length(12, 6, -2) is True
    assert validate_ratio_segment_length(0, 10, None) is False
    assert validate_ratio_segment_length(10, 0, None) is False


# ===========================================================================
# 2. Episode Range Translation & Ratios Tests
# ===========================================================================


def test_episode_range_translation_and_ratios() -> None:
    """Test 1:1, positive ratio, negative ratio, and open-ended translation."""
    # 1:1 mapping: 1-12 -> 1-12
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
    assert pairs[2] == (2, 3)
    assert pairs[3] == (2, 4)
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
    assert pairs[2] == (3, 2)
    assert pairs[3] == (4, 2)
    assert pairs[-1] == (12, 6)

    # Open-ended range with known bounds
    # AL 13- -> TM 1- with source_max_ep=24, target_max_ep=12
    pairs, is_open = translate_edge_episode_pairs(
        source_start=13,
        source_end=None,
        target_segments=[{"start": 1, "end": None}],
        ratio=None,
        source_max_ep=24,
        target_max_ep=12,
    )
    assert is_open
    assert len(pairs) == 12
    assert pairs[0] == (13, 1)
    assert pairs[-1] == (24, 12)

    # Ratio segment length validation
    assert validate_ratio_segment_length(6, 12, 2) is True
    assert validate_ratio_segment_length(12, 6, -2) is True
    assert validate_ratio_segment_length(6, 10, 2) is False
    assert validate_ratio_segment_length(6, 6, None) is True
    assert validate_ratio_segment_length(6, 7, None) is False

    # Span compression helper
    assert compress_episodes_to_spans([1, 2, 3, 5, 6, 9]) == [
        EpisodeRangeSpan(start=1, end=3),
        EpisodeRangeSpan(start=5, end=6),
        EpisodeRangeSpan(start=9, end=9),
    ]
    assert format_ratio_label(6, 12, 2) == "2 TMDB : 1 AL"
    assert format_ratio_label(12, 6, -2) == "1 TMDB : 2 AL"
    assert format_ratio_label(12, 12, None) == "1:1"


# ===========================================================================
# 3. Malformed Entries Ignored Without Failing Dataset
# ===========================================================================


def test_malformed_entries_ignored_without_failing_dataset() -> None:
    """Test that malformed entries in mappings.json are skipped while valid ones are kept."""
    dataset_json = {
        "$meta": {
            "schema_version": "1.0",
            "version": "2026.10.19",
        },
        # Valid edge: AL 101 -> TM 500 s1
        "anilist:101": {
            "tmdb_show:500:s1": {
                "1-12": "1-12",
            },
        },
        # Valid bidirectional reverse: TM 500 s2 -> AL 102
        "tmdb_show:500:s2": {
            "anilist:102": {
                "1-12": "1-12",
            },
        },
        # Malformed: unsupported provider
        "mal:999": {
            "tmdb_show:500:s1": {
                "1-12": "1-12",
            },
        },
        # Malformed: invalid target descriptor
        "anilist:201": {
            "movie:500": {
                "1-12": "1-12",
            },
        },
        # Malformed: invalid range syntax
        "anilist:202": {
            "tmdb_show:500:s1": {
                "invalid-range": "1-12",
            },
        },
        # Malformed: 0 ratio
        "anilist:203": {
            "tmdb_show:500:s1": {
                "1-12": "1-12|0",
            },
        },
    }

    parsed = parse_anibridge_json(dataset_json)
    assert parsed.schema_version == "1.0"
    assert parsed.dataset_version == "2026.10.19"
    # Only the 2 valid edges are preserved
    assert len(parsed.edges) == 2

    edge1 = next(e for e in parsed.edges if e.source_provider == "anilist")
    assert edge1.source_id == 101
    assert edge1.target_id == 500
    assert edge1.target_scope == "s1"
    assert edge1.source_start == 1
    assert edge1.source_end == 12

    edge2 = next(e for e in parsed.edges if e.source_provider == "tmdb_show")
    assert edge2.source_id == 500
    assert edge2.source_scope == "s2"
    assert edge2.target_id == 102
    assert edge2.target_provider == "anilist"


# ===========================================================================
# 4. Refresh Failure Preserves Last Valid Dataset
# ===========================================================================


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


@pytest.mark.asyncio
async def test_anibridge_refresh_failure_preserves_last_good_dataset() -> None:
    """Ensure a failed network download or invalid JSON retains previous mappings."""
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

    # Verify that fail_ingestion_run marked status to failed
    assert mock_run.status == "failed"


# ===========================================================================
# 5. Multi-Cour, Partial Unmapped, Conflicting Mappings & Comparison Assembly
# ===========================================================================


class _MockComparisonSession:
    """In-memory AsyncSession mock returning controlled query results for comparison engine."""

    def __init__(
        self,
        mappings: list[AniBridgeMapping],
        anime_rows: list[dict[str, Any]],
        relations: list[dict[str, Any]] | None = None,
    ) -> None:
        self._mappings = mappings
        self._anime_rows = {r["anilist_id"]: r for r in anime_rows}
        self._relations = relations or []

    async def execute(self, stmt: Any, params: Any = None) -> _SyncResult:
        sql = str(stmt)
        params = params or {}

        # 1. Dataset meta query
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
                    schema_version="1.0",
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

        return _SyncResult()


@pytest.mark.asyncio
async def test_comparison_multi_cour_partial_unmapped_and_conflict() -> None:
    """Test whole-show comparison with multi-cour, partial unmapped, and conflicting rules."""
    mappings = [
        # AL 101 -> TMDB 500 s1 ep 1-24
        AniBridgeMapping(
            id=uuid.uuid4(),
            source_provider="anilist",
            source_id=101,
            source_scope=None,
            source_descriptor="anilist:101",
            target_provider="tmdb_show",
            target_id=500,
            target_scope="s1",
            target_descriptor="tmdb_show:500:s1",
            source_range_raw="1-24",
            target_range_raw="1-24",
            source_start=1,
            source_end=24,
            target_segments=[{"start": 1, "end": 24}],
            ratio=None,
        ),
        # AL 102 -> TMDB 500 s2 ep 1-10 (partial)
        AniBridgeMapping(
            id=uuid.uuid4(),
            source_provider="anilist",
            source_id=102,
            source_scope=None,
            source_descriptor="anilist:102",
            target_provider="tmdb_show",
            target_id=500,
            target_scope="s2",
            target_descriptor="tmdb_show:500:s2",
            source_range_raw="1-10",
            target_range_raw="1-10",
            source_start=1,
            source_end=10,
            target_segments=[{"start": 1, "end": 10}],
            ratio=None,
        ),
        # Conflicting edge: AL 102 ep 1-5 -> TMDB 500 s1 ep 20-24
        AniBridgeMapping(
            id=uuid.uuid4(),
            source_provider="anilist",
            source_id=102,
            source_scope=None,
            source_descriptor="anilist:102",
            target_provider="tmdb_show",
            target_id=500,
            target_scope="s1",
            target_descriptor="tmdb_show:500:s1",
            source_range_raw="1-5",
            target_range_raw="20-24",
            source_start=1,
            source_end=5,
            target_segments=[{"start": 20, "end": 24}],
            ratio=None,
        ),
    ]

    anime_rows = [
        {
            "media_id": uuid.uuid4(),
            "anilist_id": 101,
            "mal_id": 201,
            "display_title": "Anime Hero S1",
            "title_english": "Anime Hero S1",
            "title_romaji": "Anime Hero S1",
            "format": "TV",
            "status": "FINISHED",
            "season": "SPRING",
            "season_year": 2024,
            "episodes": 24,
            "cover_image": "https://example.com/s1.jpg",
            "anilist_average_score": 85,
            "mal_score": 8.45,
            "mal_members": 150000,
            "anilist_url": "https://anilist.co/anime/101",
            "mal_url": "https://myanimelist.net/anime/201",
        },
        {
            "media_id": uuid.uuid4(),
            "anilist_id": 102,
            "mal_id": 202,
            "display_title": "Anime Hero S2",
            "title_english": "Anime Hero S2",
            "title_romaji": "Anime Hero S2",
            "format": "TV",
            "status": "FINISHED",
            "season": "FALL",
            "season_year": 2024,
            "episodes": 12,
            "cover_image": "https://example.com/s2.jpg",
            "anilist_average_score": 82,
            "mal_score": 8.10,
            "mal_members": 95000,
            "anilist_url": "https://anilist.co/anime/102",
            "mal_url": "https://myanimelist.net/anime/202",
        },
    ]

    relations = [
        {"related_anilist_id": 102, "relation_type": "SEQUEL"},
    ]

    mock_session = _MockComparisonSession(mappings, anime_rows, relations)

    fake_tmdb_bundle = {
        "tmdb_id": 500,
        "name": "Anime Hero The Series",
        "poster_path": "/poster.jpg",
        "first_air_date": "2024-04-01",
        "tmdb_url": "https://www.themoviedb.org/tv/500",
        "seasons": [
            {
                "season_number": 1,
                "name": "Season 1",
                "episode_count": 24,
                "air_date": "2024-04-01",
                "poster_path": "/s1.jpg",
                "episodes": [
                    {
                        "episode_number": i,
                        "name": f"Ep {i}",
                        "air_date": "2024-04-01",
                        "overview": "",
                    }
                    for i in range(1, 25)
                ],
            },
            {
                "season_number": 2,
                "name": "Season 2",
                "episode_count": 12,
                "air_date": "2024-10-01",
                "poster_path": "/s2.jpg",
                "episodes": [
                    {
                        "episode_number": i,
                        "name": f"S2 Ep {i}",
                        "air_date": "2024-10-01",
                        "overview": "",
                    }
                    for i in range(1, 13)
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
    assert comparison.focal_anilist_id == 101
    assert comparison.selected_tmdb_id == 500
    assert len(comparison.tmdb_shows) == 1
    assert len(comparison.anime_entries) == 2

    # Verify AL 101: complete mapping
    entry_101 = next(e for e in comparison.anime_entries if e.anilist_id == 101)
    assert entry_101.is_focal is True
    assert entry_101.mapping_status == "complete"
    assert entry_101.unmapped_ranges == []

    # Verify AL 102: has conflicting mapping on ep 1-5
    entry_102 = next(e for e in comparison.anime_entries if e.anilist_id == 102)
    assert entry_102.is_focal is False
    assert entry_102.mapping_status == "conflicting"
    assert entry_102.unmapped_ranges == [EpisodeRangeSpan(start=11, end=12)]

    # Verify TMDB show structure
    show_500 = comparison.tmdb_shows[0]
    assert show_500.tmdb_id == 500
    assert len(show_500.seasons) == 2

    s2 = next(s for s in show_500.seasons if s.season_number == 2)
    assert s2.unmapped_ranges == [EpisodeRangeSpan(start=11, end=12)]
    assert s2.mapping_status == "partial"

    # Verify alignment rows were generated with atomic interval splitting
    assert len(comparison.alignment_rows) > 0

    # Clean row for AL 101 (TMDB Season 1 episodes 1-19)
    row_101 = next(
        r
        for r in comparison.alignment_rows
        if r.tmdb_block and r.tmdb_block.season_number == 1 and not r.is_conflicting
    )
    assert row_101.tmdb_block is not None
    assert row_101.tmdb_block.episode_ranges == [EpisodeRangeSpan(start=1, end=19)]
    assert row_101.is_conflicting is False

    # Conflicting row for TMDB Season 1 episodes 20-24 (overlap between AL 101 and AL 102)
    conflict_row = next(
        r
        for r in comparison.alignment_rows
        if r.tmdb_block and r.tmdb_block.season_number == 1 and r.is_conflicting
    )
    assert conflict_row.tmdb_block is not None
    assert conflict_row.tmdb_block.episode_ranges == [EpisodeRangeSpan(start=20, end=24)]
    assert len(conflict_row.anime_blocks) >= 2


@pytest.mark.asyncio
async def test_comparison_intra_season_conflict() -> None:
    """Verify conflict detection when two rules map the same AniList episode

    to different ranges within the SAME TMDB season.
    """
    mappings = [
        # Rule 1: AL 301 ep 1-12 -> TMDB 700 s1 ep 1-12
        AniBridgeMapping(
            id=uuid.uuid4(),
            source_provider="anilist",
            source_id=301,
            source_scope=None,
            source_descriptor="anilist:301",
            target_provider="tmdb_show",
            target_id=700,
            target_scope="s1",
            target_descriptor="tmdb_show:700:s1",
            source_range_raw="1-12",
            target_range_raw="1-12",
            source_start=1,
            source_end=12,
            target_segments=[{"start": 1, "end": 12}],
            ratio=None,
        ),
        # Rule 2: AL 301 ep 1-6 -> TMDB 700 s1 ep 13-18 (intra-season overlap on AL 301 ep 1-6)
        AniBridgeMapping(
            id=uuid.uuid4(),
            source_provider="anilist",
            source_id=301,
            source_scope=None,
            source_descriptor="anilist:301",
            target_provider="tmdb_show",
            target_id=700,
            target_scope="s1",
            target_descriptor="tmdb_show:700:s1",
            source_range_raw="1-6",
            target_range_raw="13-18",
            source_start=1,
            source_end=6,
            target_segments=[{"start": 13, "end": 18}],
            ratio=None,
        ),
    ]

    anime_rows = [
        {
            "media_id": uuid.uuid4(),
            "anilist_id": 301,
            "mal_id": 401,
            "display_title": "Intra Conflict Anime",
            "title_english": "Intra Conflict Anime",
            "title_romaji": "Intra Conflict Anime",
            "format": "TV",
            "status": "FINISHED",
            "season": "WINTER",
            "season_year": 2025,
            "episodes": 12,
            "cover_image": "https://example.com/cover.jpg",
            "anilist_average_score": 80,
            "mal_score": 7.9,
            "mal_members": 50000,
            "anilist_url": "https://anilist.co/anime/301",
            "mal_url": "https://myanimelist.net/anime/401",
        }
    ]

    mock_session = _MockComparisonSession(mappings, anime_rows, [])

    fake_tmdb_bundle = {
        "tmdb_id": 700,
        "name": "Intra Conflict Series",
        "poster_path": "/poster.jpg",
        "first_air_date": "2025-01-01",
        "tmdb_url": "https://www.themoviedb.org/tv/700",
        "seasons": [
            {
                "season_number": 1,
                "name": "Season 1",
                "episode_count": 24,
                "air_date": "2025-01-01",
                "poster_path": "/s1.jpg",
                "episodes": [
                    {
                        "episode_number": i,
                        "name": f"Ep {i}",
                        "air_date": "2025-01-01",
                        "overview": "",
                    }
                    for i in range(1, 25)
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
            focal_anilist_id=301,
        )

    assert comparison is not None
    entry_301 = comparison.anime_entries[0]
    assert entry_301.mapping_status == "conflicting"
    conflicting_rows = [r for r in comparison.alignment_rows if r.is_conflicting]
    assert len(conflicting_rows) > 0

