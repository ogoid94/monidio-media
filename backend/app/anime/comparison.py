"""AniBridge episode-range translation, ratio math, and comparison alignment engine."""

from __future__ import annotations

import re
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
    AnimeTmdbComparisonResponse,
    ComparisonAlignmentRow,
    DatasetStatusInfo,
    EpisodeRangeSpan,
    MappingCompletenessStatus,
    NormalizedMappingRule,
    TmdbEpisodeComparisonItem,
    TmdbSeasonComparisonItem,
    TmdbShowComparisonItem,
)
from app.screen.service import get_tmdb_show_seasons_for_comparison

__all__ = [
    "build_anime_tmdb_comparison",
    "compress_episodes_to_spans",
    "translate_edge_episode_pairs",
]

_SEASON_RE = re.compile(r"^s(\d+)$", re.IGNORECASE)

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
) -> AnimeTmdbComparisonResponse:
    """Resolve AniBridge mappings, TMDB seasons, and related AniList entries for comparison."""
    dataset_status = await _get_dataset_status(session)

    rel_stmt = select(
        AnimeRelation.related_anilist_id,
        AnimeRelation.relation_type,
    ).where(AnimeRelation.anilist_id == focal_anilist_id)
    direct_relations = {
        int(r_id): str(r_type)
        for r_id, r_type in (await session.execute(rel_stmt)).all()
    }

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

    if not candidate_tmdb_ids and direct_relations:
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

    mapped_anilist_ids = {
        edge.source_id
        if edge.source_provider == "anilist"
        else edge.target_id
        for edge in all_show_edges
    }
    all_anilist_ids = sorted(
        {focal_anilist_id} | set(direct_relations.keys()) | mapped_anilist_ids
    )

    anime_rows_by_id: dict[int, dict[str, Any]] = {}
    if all_anilist_ids:
        av_res = await session.execute(
            text(
                """
                SELECT
                    media_id, anilist_id, mal_id, anilist_url,
                    display_title, title_english, title_romaji,
                    format, status, season, season_year, episodes,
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

    grouped_raw_edges: dict[
        tuple[int, int, int, str, str], list[AniBridgeMapping]
    ] = defaultdict(list)

    for edge in all_show_edges:
        if edge.source_provider == "anilist":
            al_id = edge.source_id
            tm_id = edge.target_id
            s_num = _scope_to_season_number(edge.target_scope)
            if s_num is None:
                continue
            al_max = (anime_rows_by_id.get(al_id) or {}).get("episodes")
            tm_max = season_ep_counts.get((tm_id, s_num))
            raw_pairs, _ = translate_edge_episode_pairs(
                source_start=edge.source_start,
                source_end=edge.source_end,
                target_segments=edge.target_segments,
                ratio=edge.ratio,
                source_max_ep=al_max,
                target_max_ep=tm_max,
            )
            al_tm_pairs = raw_pairs
        else:
            tm_id = edge.source_id
            al_id = edge.target_id
            s_num = _scope_to_season_number(edge.source_scope)
            if s_num is None:
                continue
            tm_max = season_ep_counts.get((tm_id, s_num))
            al_max = (anime_rows_by_id.get(al_id) or {}).get("episodes")
            raw_pairs, _ = translate_edge_episode_pairs(
                source_start=edge.source_start,
                source_end=edge.source_end,
                target_segments=edge.target_segments,
                ratio=edge.ratio,
                source_max_ep=tm_max,
                target_max_ep=al_max,
            )
            al_tm_pairs = [(al_ep, tm_ep) for tm_ep, al_ep in raw_pairs]

        if not al_tm_pairs:
            continue

        pair_sig = ",".join(f"{a}:{t}" for a, t in sorted(set(al_tm_pairs)))
        key = (al_id, tm_id, s_num, f"s{s_num}", pair_sig)
        grouped_raw_edges[key].append(edge)

    resolved_rules: list[_ResolvedRulePair] = []
    for rule_idx, ((al_id, tm_id, s_num, s_scope, _sig), edges_group) in enumerate(
        grouped_raw_edges.items()
    ):
        dirs = {
            "anilist_to_tmdb" if e.source_provider == "anilist" else "tmdb_to_anilist"
            for e in edges_group
        }
        if len(dirs) > 1:
            merged_dir: Literal["anilist_to_tmdb", "tmdb_to_anilist", "bidirectional"] = (
                "bidirectional"
            )
        elif "anilist_to_tmdb" in dirs:
            merged_dir = "anilist_to_tmdb"
        else:
            merged_dir = "tmdb_to_anilist"

        rep = edges_group[0]
        al_max = (anime_rows_by_id.get(al_id) or {}).get("episodes")
        tm_max = season_ep_counts.get((tm_id, s_num))
        if rep.source_provider == "anilist":
            pairs, is_open = translate_edge_episode_pairs(
                source_start=rep.source_start,
                source_end=rep.source_end,
                target_segments=rep.target_segments,
                ratio=rep.ratio,
                source_max_ep=al_max,
                target_max_ep=tm_max,
            )
            al_open_unbounded = rep.source_end is None and al_max is None
            tm_open_unbounded = (
                any(s.get("end") is None for s in rep.target_segments)
                and tm_max is None
            )
        else:
            inv_pairs, is_open = translate_edge_episode_pairs(
                source_start=rep.source_start,
                source_end=rep.source_end,
                target_segments=rep.target_segments,
                ratio=rep.ratio,
                source_max_ep=tm_max,
                target_max_ep=al_max,
            )
            pairs = [(a, t) for t, a in inv_pairs]
            tm_open_unbounded = rep.source_end is None and tm_max is None
            al_open_unbounded = (
                any(s.get("end") is None for s in rep.target_segments)
                and al_max is None
            )

        is_non_contig = any(len(e.target_segments) > 1 for e in edges_group)
        ratio_val = next((e.ratio for e in edges_group if e.ratio is not None), None)
        resolved_rules.append(
            _ResolvedRulePair(
                rule_index=rule_idx,
                anilist_id=al_id,
                tmdb_id=tm_id,
                season_number=s_num,
                season_scope=s_scope,
                direction=merged_dir,
                source_range_raw=rep.source_range_raw,
                target_range_raw=rep.target_range_raw,
                pairs=sorted(set(pairs)),
                anilist_open_unbounded=al_open_unbounded,
                tmdb_open_unbounded=tm_open_unbounded,
                ratio=ratio_val,
                is_open_ended=is_open,
                is_non_contiguous=is_non_contig,
            )
        )

    # Track episode-level mappings and detect both cross-season and intra-season conflicts
    tmdb_ep_to_al: dict[tuple[int, int, int], list[tuple[int, int]]] = defaultdict(list)
    tmdb_ep_to_rules: dict[tuple[int, int, int], set[int]] = defaultdict(set)
    al_ep_to_rules: dict[tuple[int, int], set[int]] = defaultdict(set)

    for rule in resolved_rules:
        for al_ep, tm_ep in rule.pairs:
            t_key = (rule.tmdb_id, rule.season_number, tm_ep)
            if (rule.anilist_id, al_ep) not in tmdb_ep_to_al[t_key]:
                tmdb_ep_to_al[t_key].append((rule.anilist_id, al_ep))
            tmdb_ep_to_rules[t_key].add(rule.rule_index)
            al_ep_to_rules[(rule.anilist_id, al_ep)].add(rule.rule_index)

    conflicting_tmdb_eps: set[tuple[int, int, int]] = {
        t_key for t_key, r_set in tmdb_ep_to_rules.items() if len(r_set) > 1
    }
    conflicting_al_ids: set[int] = {
        aid for (aid, _aep), r_set in al_ep_to_rules.items() if len(r_set) > 1
    }

    # Build TmdbShowComparisonItem list (Main View)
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
                        episode_number=ep_n,
                        name=f"Episode {ep_n}",
                        is_mapped=True,
                        is_conflicting=(tid, s_num, ep_n) in conflicting_tmdb_eps,
                        mapped_anilist_episodes=[
                            {"anilist_id": aid, "episode_number": aep}
                            for aid, aep in tmdb_ep_to_al[(tid, s_num, ep_n)]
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
                ep_items.append(
                    TmdbEpisodeComparisonItem(
                        episode_number=ep_num,
                        name=str(ep_meta.get("name") or f"Episode {ep_num}"),
                        air_date=ep_meta.get("air_date"),
                        runtime=ep_meta.get("runtime"),
                        vote_average=ep_meta.get("vote_average"),
                        is_mapped=is_mapped,
                        is_conflicting=is_conf,
                        mapped_anilist_episodes=[
                            {"anilist_id": aid, "episode_number": aep}
                            for aid, aep in al_targets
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

    # Build AnimeComparisonEntryItem list (Anime View)
    anime_entries_out: list[AnimeComparisonEntryItem] = []
    for aid in all_anilist_ids:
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
                media_id=anime_row["media_id"] if anime_row else None,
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
                    anime_row.get("anilist_average_score") if anime_row else None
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

    return AnimeTmdbComparisonResponse(
        focal_anilist_id=focal_anilist_id,
        selected_tmdb_id=selected_tmdb_id,
        candidate_tmdb_ids=candidate_tmdb_ids,
        has_conflicting_tmdb_shows=has_conflicting_tmdb_shows,
        dataset_status=dataset_status,
        tmdb_shows=tmdb_shows_out,
        anime_entries=anime_entries_out,
        alignment_rows=alignment_rows,
    )
