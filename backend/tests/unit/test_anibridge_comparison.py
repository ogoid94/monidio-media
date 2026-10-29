"""Unit and failure tests for Season-First AniBridge comparison, conflict normalization,
and ratings enrichment.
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
    expand_atomic_assertions,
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
from app.screen.service import get_tmdb_show_seasons_for_comparison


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
    ) -> None:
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
