"""AniBridge episode-range translation, atomic conflict normalization, and season-first engine."""

from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.models import AniBridgeDatasetMeta, AniBridgeMapping, AnimeRelation
from app.anime.schemas import (
    AlignmentAnimeBlock,
    AlignmentTmdbBlock,
    AnimeComparisonEntryItem,
    AnimeFranchiseCollection,
    AnimeFranchisePartItem,
    AnimeTmdbComparisonResponse,
    ComparisonAlignmentRow,
    ComparisonMainSeasonItem,
    ComparisonSeasonPartItem,
    ComparisonShowMetadata,
    ComparisonSpecialsSeason,
    DatasetStatusInfo,
    EpisodeRangeSpan,
    MappedEpisodeRef,
    MappingCompletenessStatus,
    NormalizedMappingRule,
    OtherRelatedAnimeEntry,
    TmdbEpisodeComparisonItem,
    TmdbSeasonComparisonItem,
    TmdbShowComparisonItem,
)
from app.catalog.service import get_or_create
from app.screen.service import get_tmdb_show_seasons_for_comparison
from app.tracking.models import LibraryEntry, WatchEvent

__all__ = [
    "build_anime_tmdb_comparison",
    "compress_episodes_to_spans",
    "expand_atomic_assertions",
    "translate_edge_episode_pairs",
]

_SEASON_RE = re.compile(r"^s(\d+)$", re.IGNORECASE)
_SPINE_RELATION_TYPES = frozenset({"PREQUEL", "SEQUEL", "PARENT"})
_ATTACHMENT_RELATION_TYPES = frozenset(
    {"SIDE_STORY", "SPIN_OFF", "SUMMARY", "ALTERNATIVE"}
)
_ALL_FRANCHISE_RELATION_TYPES = _SPINE_RELATION_TYPES | _ATTACHMENT_RELATION_TYPES
_NON_TV_STANDALONE_FORMATS = frozenset({"MOVIE", "OVA", "SPECIAL", "ONA", "MUSIC"})
_FORMAT_SORT_RANK: dict[str, int] = {
    "TV": 0,
    "TV_SHORT": 1,
    "MOVIE": 2,
    "ONA": 3,
    "OVA": 4,
    "SPECIAL": 5,
    "MUSIC": 6,
}


async def _collect_franchise_relations(
    session: AsyncSession,
    focal_anilist_id: int,
    *,
    max_hops: int = 8,
    max_nodes: int = 48,
) -> tuple[dict[int, str], dict[int, str]]:
    """Return (direct_relations, franchise_relations) around `focal_anilist_id`.

    - `direct_relations`: {related_anilist_id: relation_type} for 1-hop neighbors.
    - `franchise_relations`: {anilist_id: relation_type} across the connected spine
      (PREQUEL, SEQUEL, PARENT) plus 1-hop attachments (SIDE_STORY, SPIN_OFF, SUMMARY).
    """
    rel_stmt = select(
        AnimeRelation.related_anilist_id,
        AnimeRelation.relation_type,
    ).where(AnimeRelation.anilist_id == focal_anilist_id)
    direct_rows = (await session.execute(rel_stmt)).all()
    direct_relations: dict[int, str] = {
        int(r_id): str(r_type) for r_id, r_type in direct_rows
    }

    franchise_relations: dict[int, str] = {
        r_id: r_type
        for r_id, r_type in direct_relations.items()
        if r_type in _ALL_FRANCHISE_RELATION_TYPES
    }

    visited: set[int] = {focal_anilist_id} | set(franchise_relations.keys())
    spine_frontier: set[int] = {
        r_id
        for r_id, r_type in direct_relations.items()
        if r_type in _SPINE_RELATION_TYPES
    }
    # If the focal entry is a Side Story / Spin-off / Movie with no direct spine edge,
    # seed the spine frontier from its 1-hop franchise neighbors so we reach the main series.
    if not spine_frontier and franchise_relations:
        spine_frontier = set(franchise_relations.keys())

    spine_nodes: set[int] = {focal_anilist_id} | set(spine_frontier)

    for _hop in range(max_hops):
        if not spine_frontier or len(visited) >= max_nodes:
            break
        step_rows = (
            await session.execute(
                select(
                    AnimeRelation.anilist_id,
                    AnimeRelation.related_anilist_id,
                    AnimeRelation.relation_type,
                ).where(AnimeRelation.anilist_id.in_(sorted(spine_frontier)))
            )
        ).all()
        next_frontier: set[int] = set()
        for _src_id, rel_id, rel_type in step_rows:
            r_id = int(rel_id)
            r_type = str(rel_type)
            if r_type not in _ALL_FRANCHISE_RELATION_TYPES:
                continue
            if r_id not in visited and len(visited) < max_nodes:
                visited.add(r_id)
                franchise_relations.setdefault(r_id, r_type)
                if r_type in _SPINE_RELATION_TYPES:
                    next_frontier.add(r_id)
                    spine_nodes.add(r_id)
        spine_frontier = next_frontier

    # Also collect 1-hop SIDE_STORY / SPIN_OFF / SUMMARY attachments off discovered spine nodes
    if spine_nodes and len(visited) < max_nodes:
        attach_rows = (
            await session.execute(
                select(
                    AnimeRelation.related_anilist_id,
                    AnimeRelation.relation_type,
                ).where(AnimeRelation.anilist_id.in_(sorted(spine_nodes)))
            )
        ).all()
        for rel_id, rel_type in attach_rows:
            r_id = int(rel_id)
            r_type = str(rel_type)
            if (
                r_type in _ATTACHMENT_RELATION_TYPES
                and r_id not in visited
                and len(visited) < max_nodes
            ):
                visited.add(r_id)
                franchise_relations.setdefault(r_id, r_type)

    return direct_relations, franchise_relations

_ingestion_runs_table = sa.table(
    "ingestion_runs",
    sa.column("source", sa.String),
    sa.column("started_at", sa.DateTime(timezone=True)),
    sa.column("status", sa.String),
    sa.column("log_tail", sa.Text),
)


def _scope_to_season_number(scope: str | None) -> int | None:
    if not scope:
        return None
    m = _SEASON_RE.match(scope.strip())
    return int(m.group(1)) if m else None


def compress_episodes_to_spans(
    episodes: list[int],
    *,
    open_ended: bool = False,
) -> list[EpisodeRangeSpan]:
    """Compress a sorted list of 1-based episode numbers into contiguous inclusive spans."""
    unique_eps = sorted({ep for ep in episodes if ep >= 1})
    if not unique_eps:
        return []
    spans: list[EpisodeRangeSpan] = []
    start = unique_eps[0]
    prev = unique_eps[0]
    for ep in unique_eps[1:]:
        if ep == prev + 1:
            prev = ep
        else:
            spans.append(EpisodeRangeSpan(start=start, end=prev))
            start = ep
            prev = ep
    spans.append(EpisodeRangeSpan(start=start, end=None if open_ended else prev))
    return spans


def expand_segments(
    segments: list[dict[str, Any]],
    *,
    max_bound: int | None = None,
    fallback_open_length: int = 12,
) -> tuple[list[int], bool, bool]:
    """Expand JSONB range segments into a flat list of 1-based episode numbers.

    Returns (episodes, is_open_ended, was_unbounded).
    """
    episodes: list[int] = []
    is_open = False
    was_unbounded = False
    for seg in segments:
        start = int(seg["start"])
        raw_end = seg.get("end")
        if raw_end is None:
            is_open = True
            if max_bound is not None and max_bound >= start:
                end = max_bound
            else:
                was_unbounded = True
                end = start + fallback_open_length - 1
        else:
            end = int(raw_end)
        if end >= start:
            episodes.extend(range(start, end + 1))
    return episodes, is_open, was_unbounded


def translate_edge_episode_pairs(
    *,
    source_start: int,
    source_end: int | None,
    target_segments: list[dict[str, Any]],
    ratio: int | None,
    source_max_ep: int | None = None,
    target_max_ep: int | None = None,
) -> tuple[list[tuple[int, int]], bool]:
    """Compute (source_episode, target_episode) pairs for a directional mapping edge."""
    is_open = source_end is None or any(s.get("end") is None for s in target_segments)
    tgt_eps, _, _ = expand_segments(target_segments, max_bound=target_max_ep)

    if source_end is not None:
        src_eps = list(range(source_start, source_end + 1))
    else:
        if source_max_ep is not None and source_max_ep >= source_start:
            src_eps = list(range(source_start, source_max_ep + 1))
        elif tgt_eps:
            if ratio is not None and ratio > 1:
                inferred_len = len(tgt_eps) * ratio
            elif ratio is not None and ratio < -1:
                inferred_len = max(1, len(tgt_eps) // abs(ratio))
            else:
                inferred_len = len(tgt_eps)
            src_eps = list(range(source_start, source_start + inferred_len))
        else:
            src_eps = [source_start]

    if not src_eps or not tgt_eps:
        return [], is_open

    pairs: list[tuple[int, int]] = []
    if ratio is None or ratio in (1, -1):
        for idx, s_ep in enumerate(src_eps):
            if idx < len(tgt_eps):
                pairs.append((s_ep, tgt_eps[idx]))
        return pairs, is_open

    if ratio > 1:
        if len(src_eps) >= len(tgt_eps) * ratio:
            for idx, s_ep in enumerate(src_eps):
                t_idx = idx // ratio
                if t_idx < len(tgt_eps):
                    pairs.append((s_ep, tgt_eps[t_idx]))
        else:
            for idx, s_ep in enumerate(src_eps):
                for offset in range(ratio):
                    t_idx = idx * ratio + offset
                    if t_idx < len(tgt_eps):
                        pairs.append((s_ep, tgt_eps[t_idx]))
        return pairs, is_open

    step = abs(ratio)
    if len(tgt_eps) >= len(src_eps) * step:
        for idx, s_ep in enumerate(src_eps):
            for offset in range(step):
                t_idx = idx * step + offset
                if t_idx < len(tgt_eps):
                    pairs.append((s_ep, tgt_eps[t_idx]))
    else:
        for idx, s_ep in enumerate(src_eps):
            t_idx = idx // step
            if t_idx < len(tgt_eps):
                pairs.append((s_ep, tgt_eps[t_idx]))
    return pairs, is_open


def format_ratio_label(
    anilist_ep_count: int,
    tmdb_ep_count: int,
    raw_ratio: int | None,
) -> str:
    """Return a human-readable ratio label (e.g. '1:1', '2 TMDB : 1 AL', '1 TMDB : 2 AL')."""
    if anilist_ep_count > 0 and tmdb_ep_count > 0 and anilist_ep_count != tmdb_ep_count:
        if tmdb_ep_count % anilist_ep_count == 0:
            factor = tmdb_ep_count // anilist_ep_count
            return f"{factor} TMDB : 1 AL"
        if anilist_ep_count % tmdb_ep_count == 0:
            factor = anilist_ep_count // tmdb_ep_count
            return f"1 TMDB : {factor} AL"
    if raw_ratio is not None and abs(raw_ratio) > 1:
        return f"Ratio {raw_ratio}"
    return "1:1"


@dataclass(slots=True)
class _ResolvedRulePair:
    rule_index: int
    anilist_id: int
    tmdb_id: int
    season_number: int
    season_scope: str
    direction: Literal["anilist_to_tmdb", "tmdb_to_anilist", "bidirectional"]
    source_range_raw: str
    target_range_raw: str
    pairs: list[tuple[int, int]]  # (anilist_ep, tmdb_ep)
    anilist_open_unbounded: bool
    tmdb_open_unbounded: bool
    ratio: int | None
    is_open_ended: bool
    is_non_contiguous: bool


def expand_atomic_assertions(
    edges: list[AniBridgeMapping],
    *,
    anime_rows_by_id: dict[int, dict[str, Any]],
    season_ep_counts: dict[tuple[int, int], int],
) -> tuple[
    set[tuple[int, int, int, int, int]],
    list[_ResolvedRulePair],
    set[tuple[int, int, int]],
    set[int],
]:
    """Expand forward & reverse edges into deduplicated atomic assertions and detect conflicts.

    Atomic tuple format: (anilist_id, al_ep, tmdb_id, season_number, tmdb_ep).

    A mapping is flagged conflicting strictly if:
    - A single (anilist_id, al_ep) maps to > 1 distinct (tmdb_id, season_number, tmdb_ep)
      (excluding explicit 1:N ratio expansions).
    - A single (tmdb_id, season_number, tmdb_ep) maps to > 1 distinct (anilist_id, al_ep)
      (excluding explicit N:1 ratio compressions).
    - Differing range chunk sizes between forward and reverse edges are merged, never flagged.
    """
    canonical_assertions: set[tuple[int, int, int, int, int]] = set()
    authorized_1_to_n: dict[tuple[int, int], set[tuple[int, int, int]]] = defaultdict(set)
    authorized_n_to_1: dict[tuple[int, int, int], set[tuple[int, int]]] = defaultdict(set)

    # Group edges by (anilist_id, tmdb_id, season_number) so differing forward/reverse chunking
    # consolidates into unified rules per (anilist_id, tmdb_id, season_number).
    edges_by_group: dict[tuple[int, int, int], list[AniBridgeMapping]] = defaultdict(list)
    pairs_by_group: dict[tuple[int, int, int], set[tuple[int, int]]] = defaultdict(set)
    open_flags_by_group: dict[tuple[int, int, int], list[tuple[bool, bool, bool]]] = defaultdict(
        list
    )

    for edge in edges:
        if edge.source_provider == "anilist":
            al_id = edge.source_id
            tm_id = edge.target_id
            s_num = _scope_to_season_number(edge.target_scope)
            if s_num is None:
                continue
            al_max = (anime_rows_by_id.get(al_id) or {}).get("episodes")
            tm_max = season_ep_counts.get((tm_id, s_num))
            raw_pairs, is_open = translate_edge_episode_pairs(
                source_start=edge.source_start,
                source_end=edge.source_end,
                target_segments=edge.target_segments,
                ratio=edge.ratio,
                source_max_ep=al_max,
                target_max_ep=tm_max,
            )
            al_tm_pairs = raw_pairs
            al_open_unbounded = edge.source_end is None and al_max is None
            tm_open_unbounded = (
                any(s.get("end") is None for s in edge.target_segments) and tm_max is None
            )
        else:
            tm_id = edge.source_id
            al_id = edge.target_id
            s_num = _scope_to_season_number(edge.source_scope)
            if s_num is None:
                continue
            tm_max = season_ep_counts.get((tm_id, s_num))
            al_max = (anime_rows_by_id.get(al_id) or {}).get("episodes")
            raw_pairs, is_open = translate_edge_episode_pairs(
                source_start=edge.source_start,
                source_end=edge.source_end,
                target_segments=edge.target_segments,
                ratio=edge.ratio,
                source_max_ep=tm_max,
                target_max_ep=al_max,
            )
            al_tm_pairs = [(al_ep, tm_ep) for tm_ep, al_ep in raw_pairs]
            tm_open_unbounded = edge.source_end is None and tm_max is None
            al_open_unbounded = (
                any(s.get("end") is None for s in edge.target_segments) and al_max is None
            )

        if not al_tm_pairs:
            continue

        g_key = (al_id, tm_id, s_num)
        edges_by_group[g_key].append(edge)
        open_flags_by_group[g_key].append((is_open, al_open_unbounded, tm_open_unbounded))

        # Track ratio-authorized 1:N or N:1 expansions within this edge
        edge_al_to_tm: dict[int, set[int]] = defaultdict(set)
        edge_tm_to_al: dict[int, set[int]] = defaultdict(set)
        for al_ep, tm_ep in al_tm_pairs:
            canonical_assertions.add((al_id, al_ep, tm_id, s_num, tm_ep))
            pairs_by_group[g_key].add((al_ep, tm_ep))
            edge_al_to_tm[al_ep].add(tm_ep)
            edge_tm_to_al[tm_ep].add(al_ep)

        if edge.ratio is not None and abs(edge.ratio) > 1:
            for al_ep, tm_eps in edge_al_to_tm.items():
                if len(tm_eps) > 1:
                    for tm_ep in tm_eps:
                        authorized_1_to_n[(al_id, al_ep)].add((tm_id, s_num, tm_ep))
            for tm_ep, al_eps in edge_tm_to_al.items():
                if len(al_eps) > 1:
                    for al_ep in al_eps:
                        authorized_n_to_1[(tm_id, s_num, tm_ep)].add((al_id, al_ep))

    # Evaluate conflict invalidation rule strictly on canonical atomic assertions
    al_ep_to_targets: dict[tuple[int, int], set[tuple[int, int, int]]] = defaultdict(set)
    tmdb_ep_to_sources: dict[tuple[int, int, int], set[tuple[int, int]]] = defaultdict(set)

    for al_id, al_ep, tm_id, s_num, tm_ep in canonical_assertions:
        al_ep_to_targets[(al_id, al_ep)].add((tm_id, s_num, tm_ep))
        tmdb_ep_to_sources[(tm_id, s_num, tm_ep)].add((al_id, al_ep))

    conflicting_tmdb_eps: set[tuple[int, int, int]] = set()
    conflicting_al_ids: set[int] = set()

    for (al_id, al_ep), targets in al_ep_to_targets.items():
        if len(targets) > 1:
            auth_targets = authorized_1_to_n.get((al_id, al_ep), set())
            if not targets.issubset(auth_targets):
                conflicting_al_ids.add(al_id)
                conflicting_tmdb_eps.update(targets)

    for t_key, sources in tmdb_ep_to_sources.items():
        if len(sources) > 1:
            auth_sources = authorized_n_to_1.get(t_key, set())
            if not sources.issubset(auth_sources):
                conflicting_tmdb_eps.add(t_key)
                for al_id, _ in sources:
                    conflicting_al_ids.add(al_id)

    resolved_rules: list[_ResolvedRulePair] = []
    for rule_idx, ((al_id, tm_id, s_num), group_edges) in enumerate(
        sorted(edges_by_group.items())
    ):
        dirs = {
            "anilist_to_tmdb" if e.source_provider == "anilist" else "tmdb_to_anilist"
            for e in group_edges
        }
        if len(dirs) > 1:
            merged_dir: Literal["anilist_to_tmdb", "tmdb_to_anilist", "bidirectional"] = (
                "bidirectional"
            )
        elif "anilist_to_tmdb" in dirs:
            merged_dir = "anilist_to_tmdb"
        else:
            merged_dir = "tmdb_to_anilist"

        sorted_pairs = sorted(pairs_by_group[(al_id, tm_id, s_num)])
        flags = open_flags_by_group[(al_id, tm_id, s_num)]
        is_open = any(f[0] for f in flags)
        al_open_unb = any(f[1] for f in flags)
        tm_open_unb = any(f[2] for f in flags)
        is_non_contig = any(len(e.target_segments) > 1 for e in group_edges)
        ratio_val = next((e.ratio for e in group_edges if e.ratio is not None), None)
        rep = group_edges[0]

        resolved_rules.append(
            _ResolvedRulePair(
                rule_index=rule_idx,
                anilist_id=al_id,
                tmdb_id=tm_id,
                season_number=s_num,
                season_scope=f"s{s_num}",
                direction=merged_dir,
                source_range_raw=rep.source_range_raw,
                target_range_raw=rep.target_range_raw,
                pairs=sorted_pairs,
                anilist_open_unbounded=al_open_unb,
                tmdb_open_unbounded=tm_open_unb,
                ratio=ratio_val,
                is_open_ended=is_open,
                is_non_contiguous=is_non_contig,
            )
        )

    return canonical_assertions, resolved_rules, conflicting_tmdb_eps, conflicting_al_ids


async def _get_dataset_status(session: AsyncSession) -> DatasetStatusInfo:
    meta = (
        await session.execute(
            select(AniBridgeDatasetMeta).where(AniBridgeDatasetMeta.id == 1)
        )
    ).scalar_one_or_none()

    last_run_row = (
        await session.execute(
            select(
                _ingestion_runs_table.c.status,
                _ingestion_runs_table.c.log_tail,
            )
            .where(_ingestion_runs_table.c.source == "anibridge")
            .order_by(_ingestion_runs_table.c.started_at.desc())
            .limit(1)
        )
    ).first()

    last_status = str(last_run_row[0]) if last_run_row else None
    last_log = str(last_run_row[1]) if last_run_row and last_run_row[1] else None

    if meta is None:
        return DatasetStatusInfo(
            state="unavailable",
            last_refresh_status=last_status,
            last_refresh_error=last_log if last_status == "failed" else None,
        )

    state: Literal["ready", "degraded", "unavailable"] = (
        "degraded" if last_status == "failed" else "ready"
    )
    return DatasetStatusInfo(
        state=state,
        schema_version=meta.schema_version,
        dataset_version=meta.dataset_version,
        last_updated_at=meta.updated_at,
        last_refresh_status=last_status or "done",
        last_refresh_error=last_log if last_status == "failed" else None,
    )


async def build_anime_tmdb_comparison(
    session: AsyncSession,
    *,
    focal_anilist_id: int,
    preferred_tmdb_id: int | None = None,
    tmdb_client: Any = None,
    user_id: uuid.UUID | None = None,
    user_preferences: dict[str, Any] | None = None,
) -> AnimeTmdbComparisonResponse:
    """Resolve AniBridge mappings, TMDB seasons, and related AniList entries for comparison."""
    eff_hide_unmapped = bool(
        (user_preferences or {}).get("hide_unmapped_anime")
        or ((user_preferences or {}).get("anime") or {}).get("hide_unmapped_anime")
    )
    dataset_status = await _get_dataset_status(session)

    direct_relations, franchise_relations = await _collect_franchise_relations(
        session, focal_anilist_id
    )

    # Fetch focal anime format early so standalone Movies/OVAs never hijack parent TV shows
    focal_meta_row = (
        await session.execute(
            text(
                """
                SELECT format, episodes
                FROM anime_view
                WHERE anilist_id = :aid
                """
            ),
            {"aid": focal_anilist_id},
        )
    ).mappings().first()
    focal_format: str | None = (
        str(focal_meta_row["format"]).upper()
        if focal_meta_row and focal_meta_row.get("format")
        else None
    )
    focal_episodes_count: int | None = (
        int(focal_meta_row["episodes"])
        if focal_meta_row and focal_meta_row.get("episodes") is not None
        else None
    )

    is_movie_format = focal_format == "MOVIE"

    initial_edges: list[AniBridgeMapping] = []
    if not is_movie_format:
        initial_edges = list(
            (
                await session.execute(
                    select(AniBridgeMapping).where(
                        or_(
                            (AniBridgeMapping.source_provider == "anilist")
                            & (AniBridgeMapping.source_id == focal_anilist_id),
                            (AniBridgeMapping.target_provider == "anilist")
                            & (AniBridgeMapping.target_id == focal_anilist_id),
                        )
                    )
                )
            )
            .scalars()
            .all()
        )

    candidate_tmdb_ids = sorted(
        {
            edge.target_id
            if edge.source_provider == "anilist"
            else edge.source_id
            for edge in initial_edges
        }
    )

    # Only fallback to direct_relations when the focal entry is a TV/TV_SHORT series
    # (or unknown format), never when it is a standalone MOVIE, OVA, SPECIAL, ONA, or MUSIC entry.
    if (
        not candidate_tmdb_ids
        and direct_relations
        and focal_format not in _NON_TV_STANDALONE_FORMATS
    ):
        rel_ids = list(direct_relations.keys())
        rel_edges = list(
            (
                await session.execute(
                    select(AniBridgeMapping).where(
                        or_(
                            (AniBridgeMapping.source_provider == "anilist")
                            & (AniBridgeMapping.source_id.in_(rel_ids)),
                            (AniBridgeMapping.target_provider == "anilist")
                            & (AniBridgeMapping.target_id.in_(rel_ids)),
                        )
                    )
                )
            )
            .scalars()
            .all()
        )
        candidate_tmdb_ids = sorted(
            {
                edge.target_id
                if edge.source_provider == "anilist"
                else edge.source_id
                for edge in rel_edges
            }
        )

    is_standalone_movie = is_movie_format or (
        focal_format in _NON_TV_STANDALONE_FORMATS
        and not candidate_tmdb_ids
        and (focal_episodes_count == 1 or focal_episodes_count is None)
    )

    has_conflicting_tmdb_shows = len(candidate_tmdb_ids) > 1
    if preferred_tmdb_id is not None and preferred_tmdb_id in candidate_tmdb_ids:
        active_tmdb_ids = [preferred_tmdb_id]
        selected_tmdb_id: int | None = preferred_tmdb_id
    elif len(candidate_tmdb_ids) == 1:
        active_tmdb_ids = candidate_tmdb_ids
        selected_tmdb_id = candidate_tmdb_ids[0]
    else:
        active_tmdb_ids = candidate_tmdb_ids
        selected_tmdb_id = None

    all_show_edges: list[AniBridgeMapping] = []
    if active_tmdb_ids:
        all_show_edges = list(
            (
                await session.execute(
                    select(AniBridgeMapping).where(
                        or_(
                            (AniBridgeMapping.source_provider == "tmdb_show")
                            & (AniBridgeMapping.source_id.in_(active_tmdb_ids)),
                            (AniBridgeMapping.target_provider == "tmdb_show")
                            & (AniBridgeMapping.target_id.in_(active_tmdb_ids)),
                        )
                    )
                )
            )
            .scalars()
            .all()
        )

    mapped_anibridge_aids = {
        edge.source_id
        if edge.source_provider == "anilist"
        else edge.target_id
        for edge in (all_show_edges + initial_edges)
        if edge.source_provider == "anilist" or edge.target_provider == "anilist"
    }
    mapped_anilist_ids = mapped_anibridge_aids
    all_anilist_ids = sorted(
        {focal_anilist_id}
        | set(direct_relations.keys())
        | set(franchise_relations.keys())
        | mapped_anilist_ids
    )

    anime_rows_by_id: dict[int, dict[str, Any]] = {}
    if all_anilist_ids:
        av_res = await session.execute(
            text(
                """
                SELECT
                    media_id, anilist_id, mal_id, anilist_url,
                    display_title, title_english, title_romaji,
                    format, status, season, season_year, start_date, episodes,
                    cover_image, anilist_average_score,
                    mal_score, mal_members, mal_url
                FROM anime_view
                WHERE anilist_id = ANY(:ids)
                """
            ),
            {"ids": all_anilist_ids},
        )
        for db_row in av_res.mappings().all():
            anime_rows_by_id[int(db_row["anilist_id"])] = dict(db_row)

    # Ensure canonical kind='anime' media_id is available for mapped AniList IDs
    resolved_media_ids: dict[int, uuid.UUID | None] = {}
    for aid in all_anilist_ids:
        row = anime_rows_by_id.get(aid)
        if row and row.get("media_id") is not None:
            raw_mid = row["media_id"]
            resolved_media_ids[aid] = (
                raw_mid if isinstance(raw_mid, uuid.UUID) else uuid.UUID(str(raw_mid))
            )
        else:
            try:
                media_obj = await get_or_create(session, kind="anime", anilist_id=aid)
                resolved_media_ids[aid] = media_obj.id
            except Exception:
                resolved_media_ids[aid] = None

    watched_by_media: dict[uuid.UUID, set[int]] = defaultdict(set)
    status_by_media: dict[uuid.UUID, str] = {}
    all_media_ids = [mid for mid in resolved_media_ids.values() if mid is not None]

    if user_id is not None and all_media_ids:
        we_rows = (
            await session.execute(
                select(WatchEvent.media_id, WatchEvent.episode_number).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id.in_(all_media_ids),
                    WatchEvent.episode_number.is_not(None),
                )
            )
        ).all()
        for mid, ep_num in we_rows:
            if ep_num is not None:
                watched_by_media[mid].add(int(ep_num))

        le_rows = (
            await session.execute(
                select(LibraryEntry.media_id, LibraryEntry.status).where(
                    LibraryEntry.user_id == user_id,
                    LibraryEntry.media_id.in_(all_media_ids),
                )
            )
        ).all()
        for mid, st in le_rows:
            status_by_media[mid] = str(st)

    def _calc_part_watched(
        p_mid: uuid.UUID | None, spans: list[EpisodeRangeSpan]
    ) -> int:
        if p_mid is None or p_mid not in watched_by_media:
            return 0
        w_set = watched_by_media[p_mid]
        if spans:
            span_eps = {
                ep
                for s in spans
                for ep in range(s.start, (s.end or s.start) + 1)
            }
            return len(w_set & span_eps)
        return len(w_set)

    tmdb_bundles: dict[int, dict[str, Any]] = {}
    for tid in active_tmdb_ids:
        bundle = await get_tmdb_show_seasons_for_comparison(
            session,
            tid,
            tmdb_client=tmdb_client,
        )
        if bundle is not None:
            tmdb_bundles[tid] = bundle

    season_ep_counts: dict[tuple[int, int], int] = {}
    for tid, b in tmdb_bundles.items():
        for s in b.get("seasons", []):
            cnt = int(s.get("episode_count") or 0)
            if cnt > 0:
                season_ep_counts[(tid, int(s["season_number"]))] = cnt

    (
        canonical_assertions,
        resolved_rules,
        conflicting_tmdb_eps,
        conflicting_al_ids,
    ) = expand_atomic_assertions(
        all_show_edges,
        anime_rows_by_id=anime_rows_by_id,
        season_ep_counts=season_ep_counts,
    )

    tmdb_ep_to_al: dict[tuple[int, int, int], list[tuple[int, int]]] = defaultdict(list)
    for al_id, al_ep, tm_id, s_num, tm_ep in sorted(canonical_assertions):
        t_key = (tm_id, s_num, tm_ep)
        if (al_id, al_ep) not in tmdb_ep_to_al[t_key]:
            tmdb_ep_to_al[t_key].append((al_id, al_ep))

    # Build TmdbShowComparisonItem list
    tmdb_shows_out: list[TmdbShowComparisonItem] = []
    for tid in active_tmdb_ids:
        bundle = tmdb_bundles.get(tid)
        if bundle is None:
            season_nums_from_edges = sorted(
                {r.season_number for r in resolved_rules if r.tmdb_id == tid}
            )
            seasons_skeleton: list[TmdbSeasonComparisonItem] = []
            for s_num in season_nums_from_edges:
                mapped_tm_eps = sorted(
                    {
                        tm_ep
                        for (t_i, s_i, tm_ep) in tmdb_ep_to_al
                        if t_i == tid and s_i == s_num
                    }
                )
                has_s_conf = any(
                    (tid, s_num, ep_n) in conflicting_tmdb_eps
                    for ep_n in mapped_tm_eps
                )
                ep_items = [
                    TmdbEpisodeComparisonItem(
                        season_number=s_num,
                        episode_number=ep_n,
                        name=f"Episode {ep_n}",
                        is_mapped=True,
                        is_conflicting=(tid, s_num, ep_n) in conflicting_tmdb_eps,
                        fallback_media_id=resolved_media_ids.get(focal_anilist_id),
                        mapped_anilist_episodes=[
                            MappedEpisodeRef(
                                anilist_id=aid,
                                season_number=None,
                                episode_number=aep,
                                media_id=resolved_media_ids.get(aid),
                                display_title=(anime_rows_by_id.get(aid) or {}).get(
                                    "display_title"
                                ),
                            )
                            for aid, aep in tmdb_ep_to_al[(tid, s_num, ep_n)]
                            if aid in anime_rows_by_id or aid == focal_anilist_id
                        ],
                    )
                    for ep_n in mapped_tm_eps
                ]
                seasons_skeleton.append(
                    TmdbSeasonComparisonItem(
                        tmdb_id=tid,
                        season_number=s_num,
                        scope=f"s{s_num}",
                        name=f"Season {s_num}" if s_num > 0 else "Specials",
                        episode_count=len(ep_items),
                        mapping_status="conflicting"
                        if has_s_conf
                        else ("complete" if ep_items else "unmapped"),
                        mapped_episode_count=len(ep_items),
                        unmapped_ranges=[],
                        episodes=ep_items,
                    )
                )
            tmdb_shows_out.append(
                TmdbShowComparisonItem(
                    tmdb_id=tid,
                    name=f"TMDB Show #{tid}",
                    tmdb_url=f"https://www.themoviedb.org/tv/{tid}",
                    seasons=seasons_skeleton,
                )
            )
            continue

        seasons_items: list[TmdbSeasonComparisonItem] = []
        for s_data in bundle["seasons"]:
            s_num = int(s_data["season_number"])
            raw_eps = s_data.get("episodes", [])
            ep_count = int(s_data.get("episode_count") or len(raw_eps))
            ep_nums = (
                [int(e["episode_number"]) for e in raw_eps]
                if raw_eps
                else list(range(1, ep_count + 1))
            )
            raw_ep_by_num = {int(e["episode_number"]): e for e in raw_eps}

            ep_items = []
            mapped_ep_nums: list[int] = []
            unmapped_ep_nums: list[int] = []
            has_season_conflict = False

            for ep_num in ep_nums:
                t_key = (tid, s_num, ep_num)
                al_targets = tmdb_ep_to_al.get(t_key, [])
                is_mapped = len(al_targets) > 0
                is_conf = t_key in conflicting_tmdb_eps
                if is_conf:
                    has_season_conflict = True
                if is_mapped:
                    mapped_ep_nums.append(ep_num)
                else:
                    unmapped_ep_nums.append(ep_num)

                ep_meta = raw_ep_by_num.get(ep_num, {})
                vote_avg = ep_meta.get("vote_average")
                ep_items.append(
                    TmdbEpisodeComparisonItem(
                        season_number=s_num,
                        episode_number=ep_num,
                        name=str(ep_meta.get("name") or f"Episode {ep_num}"),
                        overview=ep_meta.get("overview"),
                        air_date=ep_meta.get("air_date"),
                        runtime=ep_meta.get("runtime"),
                        still_path=ep_meta.get("still_path"),
                        vote_average=vote_avg,
                        tmdb_vote_average=ep_meta.get("tmdb_vote_average", vote_avg),
                        imdb_rating=ep_meta.get("imdb_rating"),
                        imdb_votes=ep_meta.get("imdb_votes"),
                        is_mapped=is_mapped,
                        is_conflicting=is_conf,
                        fallback_media_id=resolved_media_ids.get(focal_anilist_id),
                        mapped_anilist_episodes=[
                            MappedEpisodeRef(
                                anilist_id=aid,
                                season_number=None,
                                episode_number=aep,
                                media_id=resolved_media_ids.get(aid),
                                display_title=(anime_rows_by_id.get(aid) or {}).get(
                                    "display_title"
                                ),
                            )
                            for aid, aep in al_targets
                            if aid in anime_rows_by_id or aid == focal_anilist_id
                        ],
                    )
                )

            if has_season_conflict:
                s_status: MappingCompletenessStatus = "conflicting"
            elif not mapped_ep_nums:
                s_status = "unmapped"
            elif len(mapped_ep_nums) == len(ep_nums) and len(ep_nums) > 0:
                s_status = "complete"
            else:
                s_status = "partial"

            seasons_items.append(
                TmdbSeasonComparisonItem(
                    tmdb_id=tid,
                    season_number=s_num,
                    scope=f"s{s_num}",
                    name=str(s_data["name"]),
                    air_date=s_data.get("air_date"),
                    episode_count=len(ep_nums),
                    poster_path=s_data.get("poster_path"),
                    tmdb_score=s_data.get("tmdb_vote_average"),
                    imdb_score=s_data.get("imdb_rating"),
                    mapping_status=s_status,
                    mapped_episode_count=len(mapped_ep_nums),
                    unmapped_ranges=compress_episodes_to_spans(unmapped_ep_nums),
                    episodes=ep_items,
                )
            )

        tmdb_shows_out.append(
            TmdbShowComparisonItem(
                tmdb_id=tid,
                name=str(bundle["name"]),
                poster_path=bundle.get("poster_path"),
                first_air_date=bundle.get("first_air_date"),
                tmdb_url=str(bundle["tmdb_url"]),
                seasons=seasons_items,
            )
        )

    # Build AnimeComparisonEntryItem list
    anime_entries_out: list[AnimeComparisonEntryItem] = []
    for aid in all_anilist_ids:
        if aid != focal_anilist_id and aid not in anime_rows_by_id:
            continue
        anime_row = anime_rows_by_id.get(aid)
        entry_rules = [r for r in resolved_rules if r.anilist_id == aid]
        norm_rules: list[NormalizedMappingRule] = []
        mapped_al_eps: set[int] = set()

        for r in entry_rules:
            al_eps = sorted({a for a, _ in r.pairs})
            tm_eps = sorted({t for _, t in r.pairs})
            mapped_al_eps.update(al_eps)
            norm_rules.append(
                NormalizedMappingRule(
                    anilist_id=aid,
                    tmdb_id=r.tmdb_id,
                    season_number=r.season_number,
                    season_scope=r.season_scope,
                    direction=r.direction,
                    source_range_raw=r.source_range_raw,
                    target_range_raw=r.target_range_raw,
                    anilist_ranges=compress_episodes_to_spans(
                        al_eps, open_ended=r.anilist_open_unbounded
                    ),
                    tmdb_ranges=compress_episodes_to_spans(
                        tm_eps, open_ended=r.tmdb_open_unbounded
                    ),
                    ratio=r.ratio,
                    ratio_label=format_ratio_label(len(al_eps), len(tm_eps), r.ratio),
                    is_open_ended=r.is_open_ended,
                    is_non_contiguous=r.is_non_contiguous,
                )
            )

        total_eps = (
            int(anime_row["episodes"])
            if anime_row and anime_row.get("episodes")
            else None
        )
        unmapped_al_eps: list[int] = []
        if total_eps and total_eps > 0:
            unmapped_al_eps = [
                ep for ep in range(1, total_eps + 1) if ep not in mapped_al_eps
            ]

        if aid in conflicting_al_ids:
            al_status: MappingCompletenessStatus = "conflicting"
        elif not norm_rules:
            al_status = "unmapped"
        elif total_eps is not None and len(unmapped_al_eps) > 0:
            al_status = "partial"
        else:
            al_status = "complete"

        anime_entries_out.append(
            AnimeComparisonEntryItem(
                media_id=resolved_media_ids.get(aid),
                anilist_id=aid,
                mal_id=anime_row.get("mal_id") if anime_row else None,
                display_title=(
                    str(anime_row["display_title"])
                    if anime_row and anime_row.get("display_title")
                    else f"AniList #{aid}"
                ),
                title_english=anime_row.get("title_english") if anime_row else None,
                title_romaji=anime_row.get("title_romaji") if anime_row else None,
                format=anime_row.get("format") if anime_row else None,
                status=anime_row.get("status") if anime_row else None,
                season=anime_row.get("season") if anime_row else None,
                season_year=anime_row.get("season_year") if anime_row else None,
                episodes=total_eps,
                cover_image=anime_row.get("cover_image") if anime_row else None,
                anilist_average_score=(
                    int(anime_row["anilist_average_score"])
                    if anime_row and anime_row.get("anilist_average_score") is not None
                    else None
                ),
                anilist_url=(
                    str(anime_row["anilist_url"])
                    if anime_row and anime_row.get("anilist_url")
                    else f"https://anilist.co/anime/{aid}"
                ),
                mal_score=float(anime_row["mal_score"])
                if anime_row and anime_row.get("mal_score") is not None
                else None,
                mal_members=anime_row.get("mal_members") if anime_row else None,
                mal_url=anime_row.get("mal_url") if anime_row else None,
                relation_type=(
                    "CURRENT"
                    if aid == focal_anilist_id
                    else direct_relations.get(aid, "MAPPED")
                ),
                is_focal=(aid == focal_anilist_id),
                mapping_status=al_status,
                mapped_rules=norm_rules,
                unmapped_ranges=compress_episodes_to_spans(unmapped_al_eps),
            )
        )

    def _anime_sort_key(item: AnimeComparisonEntryItem) -> tuple[int, int, int, int]:
        if item.mapped_rules:
            first_r = min(
                item.mapped_rules,
                key=lambda r: (
                    r.season_number == 0,
                    r.season_number,
                    r.tmdb_ranges[0].start if r.tmdb_ranges else 9999,
                ),
            )
            return (
                0,
                first_r.season_number if first_r.season_number > 0 else 999,
                first_r.tmdb_ranges[0].start if first_r.tmdb_ranges else 9999,
                item.anilist_id,
            )
        return (1, item.season_year or 9999, 9999, item.anilist_id)

    anime_entries_out.sort(key=_anime_sort_key)
    anime_by_id = {a.anilist_id: a for a in anime_entries_out}

    # -----------------------------------------------------------------------
    # Build Season-First Hierarchy: show_metadata, main_seasons,
    # specials_season, other_related_entries
    # -----------------------------------------------------------------------
    focal_tmdb_id = selected_tmdb_id or (active_tmdb_ids[0] if len(active_tmdb_ids) == 1 else None)
    show_metadata: ComparisonShowMetadata | None = None
    main_seasons: list[ComparisonMainSeasonItem] = []
    specials_season: ComparisonSpecialsSeason | None = None
    mapped_in_hierarchy_ids: set[int] = set()

    if focal_tmdb_id is not None:
        focal_bundle = tmdb_bundles.get(focal_tmdb_id)
        focal_show_item = next(
            (s for s in tmdb_shows_out if s.tmdb_id == focal_tmdb_id),
            None,
        )
        if focal_bundle is not None:
            show_metadata = ComparisonShowMetadata(
                tmdb_id=focal_tmdb_id,
                name=str(focal_bundle["name"]),
                poster_path=focal_bundle.get("poster_path"),
                backdrop_path=focal_bundle.get("backdrop_path"),
                first_air_date=focal_bundle.get("first_air_date"),
                tmdb_url=str(focal_bundle["tmdb_url"]),
                tmdb_vote_average=focal_bundle.get("tmdb_vote_average"),
                tmdb_vote_count=focal_bundle.get("tmdb_vote_count"),
                imdb_id=focal_bundle.get("imdb_id"),
                imdb_rating=focal_bundle.get("imdb_rating"),
                imdb_votes=focal_bundle.get("imdb_votes"),
                imdb_url=focal_bundle.get("imdb_url"),
                trailer_url=focal_bundle.get("trailer_url"),
            )
        elif focal_show_item is not None:
            show_metadata = ComparisonShowMetadata(
                tmdb_id=focal_tmdb_id,
                name=focal_show_item.name,
                poster_path=focal_show_item.poster_path,
                first_air_date=focal_show_item.first_air_date,
                tmdb_url=focal_show_item.tmdb_url,
            )

        if focal_show_item is not None:
            for s_item in focal_show_item.seasons:
                s_num = s_item.season_number
                s_rules = [
                    r
                    for r in resolved_rules
                    if r.tmdb_id == focal_tmdb_id and r.season_number == s_num
                ]
                s_rules.sort(
                    key=lambda r: (
                        min((tm_ep for _, tm_ep in r.pairs), default=9999),
                        r.anilist_id,
                    )
                )

                if s_num == 0:
                    valid_s0_rules = [
                        r
                        for r in s_rules
                        if r.anilist_id in anime_rows_by_id or r.anilist_id == focal_anilist_id
                    ]
                    if s_item.episode_count == 0 and not valid_s0_rules:
                        continue
                    s0_parts: list[ComparisonSeasonPartItem] = []
                    for r in valid_s0_rules:
                        a_entry = anime_by_id.get(r.anilist_id)
                        al_eps = sorted({a for a, _ in r.pairs})
                        tm_eps = sorted({t for _, t in r.pairs})
                        title = (
                            a_entry.display_title
                            if a_entry
                            else f"AniList #{r.anilist_id}"
                        )
                        mapped_in_hierarchy_ids.add(r.anilist_id)
                        s0_mid = resolved_media_ids.get(r.anilist_id)
                        s0_al_spans = compress_episodes_to_spans(
                            al_eps, open_ended=r.anilist_open_unbounded
                        )
                        s0_parts.append(
                            ComparisonSeasonPartItem(
                                anilist_id=r.anilist_id,
                                media_id=s0_mid,
                                part_label=title,
                                display_title=title,
                                tmdb_episode_spans=compress_episodes_to_spans(
                                    tm_eps, open_ended=r.tmdb_open_unbounded
                                ),
                                anilist_episode_spans=s0_al_spans,
                                episode_count=len(tm_eps),
                                episodes_watched=_calc_part_watched(s0_mid, s0_al_spans),
                                library_status=status_by_media.get(s0_mid) if s0_mid else None,
                                mal_score=a_entry.mal_score if a_entry else None,
                                anilist_score=(
                                    a_entry.anilist_average_score if a_entry else None
                                ),
                                mal_url=a_entry.mal_url if a_entry else None,
                                anilist_url=a_entry.anilist_url if a_entry else None,
                                is_focal=(r.anilist_id == focal_anilist_id),
                                is_conflicting=(
                                    r.anilist_id in conflicting_al_ids
                                    or any(
                                        (focal_tmdb_id, 0, t_ep) in conflicting_tmdb_eps
                                        for t_ep in tm_eps
                                    )
                                ),
                            )
                        )

                    specials_season = ComparisonSpecialsSeason(
                        season_number=0,
                        scope="s0",
                        name="Specials & OVAs (Season 0)",
                        poster_path=s_item.poster_path,
                        total_episodes=s_item.episode_count,
                        mapped_anime_count=len(s0_parts),
                        auto_expand=any(p.is_focal for p in s0_parts),
                        unmapped_ranges=s_item.unmapped_ranges,
                        parts=s0_parts,
                        episodes=s_item.episodes,
                    )
                    continue

                # Main Season (S1..Sn)
                valid_s_rules = [
                    r
                    for r in s_rules
                    if r.anilist_id in anime_rows_by_id or r.anilist_id == focal_anilist_id
                ]
                is_multi_part = len(valid_s_rules) > 1
                season_parts: list[ComparisonSeasonPartItem] = []
                for idx, r in enumerate(valid_s_rules, start=1):
                    a_entry = anime_by_id.get(r.anilist_id)
                    al_eps = sorted({a for a, _ in r.pairs})
                    tm_eps = sorted({t for _, t in r.pairs})
                    title = (
                        a_entry.display_title
                        if a_entry
                        else f"AniList #{r.anilist_id}"
                    )
                    p_label = f"Part {idx}" if is_multi_part else s_item.name
                    mapped_in_hierarchy_ids.add(r.anilist_id)
                    part_mid = resolved_media_ids.get(r.anilist_id)
                    part_al_spans = compress_episodes_to_spans(
                        al_eps, open_ended=r.anilist_open_unbounded
                    )
                    season_parts.append(
                        ComparisonSeasonPartItem(
                            anilist_id=r.anilist_id,
                            media_id=part_mid,
                            part_label=p_label,
                            display_title=title,
                            tmdb_episode_spans=compress_episodes_to_spans(
                                tm_eps, open_ended=r.tmdb_open_unbounded
                            ),
                            anilist_episode_spans=part_al_spans,
                            episode_count=len(tm_eps),
                            episodes_watched=_calc_part_watched(part_mid, part_al_spans),
                            library_status=status_by_media.get(part_mid) if part_mid else None,
                            mal_score=a_entry.mal_score if a_entry else None,
                            anilist_score=(
                                a_entry.anilist_average_score if a_entry else None
                            ),
                            mal_url=a_entry.mal_url if a_entry else None,
                            anilist_url=a_entry.anilist_url if a_entry else None,
                            is_focal=(r.anilist_id == focal_anilist_id),
                            is_conflicting=(
                                r.anilist_id in conflicting_al_ids
                                or any(
                                    (focal_tmdb_id, s_num, t_ep) in conflicting_tmdb_eps
                                    for t_ep in tm_eps
                                )
                            ),
                        )
                    )

                single_mal = (
                    season_parts[0].mal_score
                    if len(season_parts) == 1
                    else None
                )
                single_al = (
                    season_parts[0].anilist_score
                    if len(season_parts) == 1
                    else None
                )
                is_s_conflicting = s_item.mapping_status == "conflicting" or any(
                    p.is_conflicting for p in season_parts
                )
                status_note: str | None = None
                if is_s_conflicting:
                    status_note = "Conflicting episode mappings detected"
                elif not season_parts:
                    status_note = "Unmapped in AniBridge"

                season_episodes_watched = sum(
                    1
                    for ep in s_item.episodes
                    if ep.mapped_anilist_episodes
                    and all(
                        ref.episode_number in watched_by_media.get(ref.media_id, set())
                        for ref in ep.mapped_anilist_episodes
                        if ref.media_id and ref.episode_number is not None
                    )
                )

                main_seasons.append(
                    ComparisonMainSeasonItem(
                        season_number=s_num,
                        scope=s_item.scope,
                        name=s_item.name,
                        poster_path=s_item.poster_path,
                        air_date=s_item.air_date,
                        episode_count=s_item.episode_count,
                        episodes_watched=season_episodes_watched,
                        tmdb_score=s_item.tmdb_score,
                        imdb_score=s_item.imdb_score,
                        mal_score=single_mal,
                        anilist_score=single_al,
                        is_multi_part=is_multi_part,
                        is_conflicting=is_s_conflicting,
                        status_note=status_note,
                        unmapped_ranges=s_item.unmapped_ranges,
                        parts=season_parts,
                        episodes=s_item.episodes,
                    )
                )

    # Build deduplicated other_related_entries across connected franchise & direct relations
    combined_related_types: dict[int, str] = {
        **franchise_relations,
        **direct_relations,
    }
    other_related_entries: list[OtherRelatedAnimeEntry] = []
    for rel_aid, rel_type in sorted(combined_related_types.items()):
        if rel_aid == focal_anilist_id or rel_aid in mapped_in_hierarchy_ids:
            continue
        if rel_aid not in anime_rows_by_id:
            continue
        if eff_hide_unmapped and rel_aid not in mapped_anibridge_aids:
            continue
        a_entry = anime_by_id.get(rel_aid)
        raw_row = anime_rows_by_id.get(rel_aid) or {}
        other_related_entries.append(
            OtherRelatedAnimeEntry(
                anilist_id=rel_aid,
                media_id=resolved_media_ids.get(rel_aid),
                display_title=(
                    a_entry.display_title
                    if a_entry
                    else f"AniList #{rel_aid}"
                ),
                format=a_entry.format if a_entry else None,
                season_year=a_entry.season_year if a_entry else None,
                start_date=raw_row.get("start_date"),
                episodes=a_entry.episodes if a_entry else None,
                cover_image=a_entry.cover_image if a_entry else None,
                mal_score=a_entry.mal_score if a_entry else None,
                anilist_score=a_entry.anilist_average_score if a_entry else None,
                relation_type=rel_type,
                is_current=False,
            )
        )

    def _chronological_sort_key(
        start_date: str | None,
        season_year: int | None,
        fmt: str | None,
        aid: int,
    ) -> tuple[str, int, int]:
        if start_date and len(start_date) >= 4:
            date_key = start_date
        elif season_year is not None:
            date_key = f"{season_year:04d}-99-99"
        else:
            date_key = "9999-99-99"
        fmt_rank = _FORMAT_SORT_RANK.get((fmt or "").upper(), 9)
        return (date_key, fmt_rank, aid)

    other_related_entries.sort(
        key=lambda e: _chronological_sort_key(
            e.start_date, e.season_year, e.format, e.anilist_id
        )
    )

    # Build "Part of the Franchise" collection when connected franchise entries exist
    franchise_node_ids = sorted({focal_anilist_id} | set(franchise_relations.keys()))
    franchise_collection: AnimeFranchiseCollection | None = None
    if len(franchise_node_ids) > 1:
        franchise_parts: list[AnimeFranchisePartItem] = []
        for aid in franchise_node_ids:
            if aid != focal_anilist_id and aid not in anime_rows_by_id:
                continue
            if eff_hide_unmapped and aid != focal_anilist_id and aid not in mapped_anibridge_aids:
                continue
            a_entry = anime_by_id.get(aid)
            raw_row = anime_rows_by_id.get(aid) or {}
            rel_label = (
                "CURRENT"
                if aid == focal_anilist_id
                else direct_relations.get(
                    aid, franchise_relations.get(aid, "RELATED")
                )
            )
            f_mid = resolved_media_ids.get(aid)
            franchise_parts.append(
                AnimeFranchisePartItem(
                    anilist_id=aid,
                    media_id=f_mid,
                    display_title=(
                        a_entry.display_title
                        if a_entry
                        else f"AniList #{aid}"
                    ),
                    format=a_entry.format if a_entry else None,
                    season_year=a_entry.season_year if a_entry else None,
                    start_date=raw_row.get("start_date"),
                    episodes=a_entry.episodes if a_entry else None,
                    episodes_watched=len(watched_by_media.get(f_mid, set())) if f_mid else 0,
                    library_status=status_by_media.get(f_mid) if f_mid else None,
                    cover_image=a_entry.cover_image if a_entry else None,
                    mal_score=a_entry.mal_score if a_entry else None,
                    anilist_score=(
                        a_entry.anilist_average_score if a_entry else None
                    ),
                    relation_type=rel_label,
                    is_current=(aid == focal_anilist_id),
                )
            )

        franchise_parts.sort(
            key=lambda p: _chronological_sort_key(
                p.start_date, p.season_year, p.format, p.anilist_id
            )
        )
        root_tv = next(
            (p for p in franchise_parts if (p.format or "").upper() == "TV"),
            franchise_parts[0],
        )
        base_name = (
            show_metadata.name if show_metadata is not None else root_tv.display_title
        )
        franchise_collection = AnimeFranchiseCollection(
            name=f"{base_name} Franchise",
            parts=franchise_parts,
        )

    # Build legacy alignment_rows for backwards compatibility
    alignment_rows: list[ComparisonAlignmentRow] = []
    for show_item in tmdb_shows_out:
        for season_item in show_item.seasons:
            tid = show_item.tmdb_id
            s_num = season_item.season_number
            s_rules = [
                r
                for r in resolved_rules
                if r.tmdb_id == tid and r.season_number == s_num
            ]

            if not s_rules and season_item.episode_count == 0:
                continue

            if not s_rules:
                ep_list = [e.episode_number for e in season_item.episodes]
                alignment_rows.append(
                    ComparisonAlignmentRow(
                        row_id=f"unmapped-tmdb-{tid}-s{s_num}",
                        kind="unmapped_tmdb",
                        tmdb_block=AlignmentTmdbBlock(
                            tmdb_id=tid,
                            season_number=s_num,
                            season_scope=season_item.scope,
                            season_name=season_item.name,
                            episode_ranges=compress_episodes_to_spans(ep_list),
                            episode_numbers=ep_list,
                            episode_count=len(ep_list),
                            is_mapped=False,
                        ),
                        anime_blocks=[],
                        ratio_label="Unmapped",
                    )
                )
                continue

            all_season_ep_nums = sorted(
                {e.episode_number for e in season_item.episodes}
                | {tm_ep for r in s_rules for _, tm_ep in r.pairs}
            )
            if not all_season_ep_nums:
                continue

            segments_by_owner: list[tuple[tuple[int, ...], list[int]]] = []
            for ep_num in all_season_ep_nums:
                owners = tuple(
                    sorted({aid for aid, _ in tmdb_ep_to_al.get((tid, s_num, ep_num), [])})
                )
                if segments_by_owner and segments_by_owner[-1][0] == owners:
                    segments_by_owner[-1][1].append(ep_num)
                else:
                    segments_by_owner.append((owners, [ep_num]))

            for seg_idx, (owners, tm_eps_in_seg) in enumerate(segments_by_owner):
                tm_spans = compress_episodes_to_spans(tm_eps_in_seg)
                if not owners:
                    alignment_rows.append(
                        ComparisonAlignmentRow(
                            row_id=f"unmapped-tmdb-{tid}-s{s_num}-{seg_idx}",
                            kind="unmapped_tmdb",
                            tmdb_block=AlignmentTmdbBlock(
                                tmdb_id=tid,
                                season_number=s_num,
                                season_scope=season_item.scope,
                                season_name=season_item.name,
                                episode_ranges=tm_spans,
                                episode_numbers=tm_eps_in_seg,
                                episode_count=len(tm_eps_in_seg),
                                is_mapped=False,
                            ),
                            anime_blocks=[],
                            ratio_label="Unmapped",
                        )
                    )
                    continue

                tm_ep_set = set(tm_eps_in_seg)
                anime_blocks: list[AlignmentAnimeBlock] = []
                row_conflict = (
                    len(owners) > 1
                    or any((tid, s_num, e) in conflicting_tmdb_eps for e in tm_eps_in_seg)
                    or any(aid in conflicting_al_ids for aid in owners)
                )

                for aid in owners:
                    a_item = anime_by_id.get(aid)
                    if a_item is None:
                        continue
                    al_eps_for_seg = sorted(
                        {
                            aep
                            for e in tm_eps_in_seg
                            for mapped_aid, aep in tmdb_ep_to_al.get((tid, s_num, e), [])
                            if mapped_aid == aid
                        }
                    )
                    matching_rule = next(
                        (
                            r
                            for r in s_rules
                            if r.anilist_id == aid
                            and any(t in tm_ep_set for _, t in r.pairs)
                        ),
                        None,
                    )
                    r_val = matching_rule.ratio if matching_rule else None
                    r_label = format_ratio_label(
                        len(al_eps_for_seg),
                        len(tm_eps_in_seg),
                        r_val,
                    )
                    anime_blocks.append(
                        AlignmentAnimeBlock(
                            anilist_id=aid,
                            media_id=a_item.media_id,
                            display_title=a_item.display_title,
                            format=a_item.format,
                            episodes_total=a_item.episodes,
                            cover_image=a_item.cover_image,
                            anilist_score=a_item.anilist_average_score,
                            mal_id=a_item.mal_id,
                            mal_score=a_item.mal_score,
                            mal_url=a_item.mal_url,
                            anilist_url=a_item.anilist_url,
                            is_focal=a_item.is_focal,
                            mapping_status=a_item.mapping_status,
                            episode_ranges=compress_episodes_to_spans(
                                al_eps_for_seg,
                                open_ended=bool(
                                    matching_rule and matching_rule.anilist_open_unbounded
                                ),
                            ),
                            episode_numbers=al_eps_for_seg,
                            episode_count=len(al_eps_for_seg),
                            ratio=r_val,
                            ratio_label=r_label,
                        )
                    )

                primary_ratio = anime_blocks[0].ratio_label if anime_blocks else "1:1"
                alignment_rows.append(
                    ComparisonAlignmentRow(
                        row_id=f"mapped-{tid}-s{s_num}-{seg_idx}",
                        kind="conflict" if row_conflict else "mapped",
                        tmdb_block=AlignmentTmdbBlock(
                            tmdb_id=tid,
                            season_number=s_num,
                            season_scope=season_item.scope,
                            season_name=season_item.name,
                            episode_ranges=tm_spans,
                            episode_numbers=tm_eps_in_seg,
                            episode_count=len(tm_eps_in_seg),
                            is_mapped=True,
                        ),
                        anime_blocks=anime_blocks,
                        ratio_label=primary_ratio,
                        is_conflicting=row_conflict,
                        conflict_reason=(
                            "Conflicting AniBridge mappings claim "
                            "overlapping episodes in this range."
                            if row_conflict
                            else None
                        ),
                    )
                )

    for a_item in anime_entries_out:
        if a_item.mapping_status == "unmapped":
            ep_nums = (
                list(range(1, a_item.episodes + 1))
                if a_item.episodes and a_item.episodes > 0
                else []
            )
            alignment_rows.append(
                ComparisonAlignmentRow(
                    row_id=f"unmapped-anime-{a_item.anilist_id}",
                    kind="unmapped_anime",
                    tmdb_block=None,
                    anime_blocks=[
                        AlignmentAnimeBlock(
                            anilist_id=a_item.anilist_id,
                            media_id=a_item.media_id,
                            display_title=a_item.display_title,
                            format=a_item.format,
                            episodes_total=a_item.episodes,
                            cover_image=a_item.cover_image,
                            anilist_score=a_item.anilist_average_score,
                            mal_id=a_item.mal_id,
                            mal_score=a_item.mal_score,
                            mal_url=a_item.mal_url,
                            anilist_url=a_item.anilist_url,
                            is_focal=a_item.is_focal,
                            mapping_status="unmapped",
                            episode_ranges=compress_episodes_to_spans(ep_nums),
                            episode_numbers=ep_nums,
                            episode_count=len(ep_nums),
                            ratio=None,
                            ratio_label="Unmapped",
                        )
                    ],
                    ratio_label="Unmapped",
                )
            )
        elif a_item.mapping_status == "partial" and a_item.unmapped_ranges:
            unmapped_eps = [
                ep
                for span in a_item.unmapped_ranges
                for ep in range(span.start, (span.end or span.start) + 1)
            ]
            alignment_rows.append(
                ComparisonAlignmentRow(
                    row_id=f"partial-unmapped-anime-{a_item.anilist_id}",
                    kind="unmapped_anime",
                    tmdb_block=None,
                    anime_blocks=[
                        AlignmentAnimeBlock(
                            anilist_id=a_item.anilist_id,
                            media_id=a_item.media_id,
                            display_title=a_item.display_title,
                            format=a_item.format,
                            episodes_total=a_item.episodes,
                            cover_image=a_item.cover_image,
                            anilist_score=a_item.anilist_average_score,
                            mal_id=a_item.mal_id,
                            mal_score=a_item.mal_score,
                            mal_url=a_item.mal_url,
                            anilist_url=a_item.anilist_url,
                            is_focal=a_item.is_focal,
                            mapping_status="partial",
                            episode_ranges=a_item.unmapped_ranges,
                            episode_numbers=unmapped_eps,
                            episode_count=len(unmapped_eps),
                            ratio=None,
                            ratio_label="Unmapped Episodes",
                        )
                    ],
                    ratio_label="Unmapped",
                )
            )

    if eff_hide_unmapped:
        main_seasons = [s for s in main_seasons if len(s.parts) > 0]
        if specials_season and len(specials_season.parts) == 0:
            specials_season = None
        alignment_rows = [
            r for r in alignment_rows if r.kind not in ("unmapped_anime", "unmapped_tmdb")
        ]

    return AnimeTmdbComparisonResponse(
        focal_anilist_id=focal_anilist_id,
        focal_format=focal_format,
        is_standalone_movie=is_standalone_movie,
        selected_tmdb_id=selected_tmdb_id,
        candidate_tmdb_ids=candidate_tmdb_ids,
        has_conflicting_tmdb_shows=has_conflicting_tmdb_shows,
        show_metadata=show_metadata,
        dataset_status=dataset_status,
        main_seasons=main_seasons,
        specials_season=specials_season,
        other_related_entries=other_related_entries,
        franchise_collection=franchise_collection,
        tmdb_shows=tmdb_shows_out,
        anime_entries=anime_entries_out,
        alignment_rows=alignment_rows,
    )
