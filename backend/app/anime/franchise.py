"""BFS franchise relation graph traversal and chronological chain assembly for Anime."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.models import AnimeRelation
from app.anime.schemas import (
    AnimeComparisonEntryItem,
    AnimeFranchiseCollection,
    AnimeFranchisePartItem,
    ComparisonShowMetadata,
    OtherRelatedAnimeEntry,
)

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


async def collect_franchise_relations(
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


def chronological_sort_key(
    start_date: str | None,
    season_year: int | None,
    fmt: str | None,
    aid: int,
) -> tuple[str, int, int]:
    """Return a chronological sorting tuple for franchise and related anime entries."""
    if start_date and len(start_date) >= 4:
        date_key = start_date
    elif season_year is not None:
        date_key = f"{season_year:04d}-99-99"
    else:
        date_key = "9999-99-99"
    fmt_rank = _FORMAT_SORT_RANK.get((fmt or "").upper(), 9)
    return (date_key, fmt_rank, aid)


def build_other_related_entries(
    *,
    focal_anilist_id: int,
    direct_relations: dict[int, str],
    franchise_relations: dict[int, str],
    mapped_in_hierarchy_ids: set[int],
    anime_rows_by_id: dict[int, dict[str, Any]],
    anime_by_id: dict[int, AnimeComparisonEntryItem],
    resolved_media_ids: dict[int, uuid.UUID | None],
    mapped_anibridge_aids: set[int],
    eff_hide_unmapped: bool,
) -> list[OtherRelatedAnimeEntry]:
    """Build deduplicated, chronologically ordered `other_related_entries`."""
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
                    a_entry.display_title if a_entry else f"AniList #{rel_aid}"
                ),
                format=a_entry.format if a_entry else None,
                season_year=a_entry.season_year if a_entry else None,
                start_date=raw_row.get("start_date"),
                episodes=a_entry.episodes if a_entry else None,
                cover_image=a_entry.cover_image if a_entry else None,
                mal_score=a_entry.mal_score if a_entry else None,
                anilist_score=a_entry.anilist_average_score if a_entry else None,
                relation_type=rel_label if (rel_label := rel_type) else rel_type,
                is_current=False,
            )
        )

    other_related_entries.sort(
        key=lambda e: chronological_sort_key(
            e.start_date, e.season_year, e.format, e.anilist_id
        )
    )
    return other_related_entries


def build_franchise_collection(
    *,
    focal_anilist_id: int,
    direct_relations: dict[int, str],
    franchise_relations: dict[int, str],
    anime_rows_by_id: dict[int, dict[str, Any]],
    anime_by_id: dict[int, AnimeComparisonEntryItem],
    resolved_media_ids: dict[int, uuid.UUID | None],
    watched_by_media: dict[uuid.UUID, set[int]],
    status_by_media: dict[uuid.UUID, str],
    mapped_anibridge_aids: set[int],
    eff_hide_unmapped: bool,
    show_metadata: ComparisonShowMetadata | None,
) -> AnimeFranchiseCollection | None:
    """Build the 'Part of the Franchise' collection when connected franchise entries exist."""
    franchise_node_ids = sorted({focal_anilist_id} | set(franchise_relations.keys()))
    if len(franchise_node_ids) <= 1:
        return None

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
            else direct_relations.get(aid, franchise_relations.get(aid, "RELATED"))
        )
        f_mid = resolved_media_ids.get(aid)
        franchise_parts.append(
            AnimeFranchisePartItem(
                anilist_id=aid,
                media_id=f_mid,
                display_title=(
                    a_entry.display_title if a_entry else f"AniList #{aid}"
                ),
                format=a_entry.format if a_entry else None,
                season_year=a_entry.season_year if a_entry else None,
                start_date=raw_row.get("start_date"),
                episodes=a_entry.episodes if a_entry else None,
                episodes_watched=len(watched_by_media.get(f_mid, set())) if f_mid else 0,
                library_status=status_by_media.get(f_mid) if f_mid else None,
                cover_image=a_entry.cover_image if a_entry else None,
                mal_score=a_entry.mal_score if a_entry else None,
                anilist_score=a_entry.anilist_average_score if a_entry else None,
                relation_type=rel_label,
                is_current=(aid == focal_anilist_id),
            )
        )

    if not franchise_parts:
        return None

    franchise_parts.sort(
        key=lambda p: chronological_sort_key(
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
    return AnimeFranchiseCollection(
        name=f"{base_name} Franchise",
        parts=franchise_parts,
    )
