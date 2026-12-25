"""AniBridge cross-provider mapping models, episode-range math, and lookup queries."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.catalog.models import Media
from app.core.db import Base

logger = logging.getLogger(__name__)

#: Every stored edge has AniList on exactly one side and one of these on the other
OTHER_PROVIDERS = ("tmdb_show", "tmdb_movie", "tvdb_show")
_PROVIDER_LIST = ", ".join(f"'{provider}'" for provider in ("anilist", *OTHER_PROVIDERS))

_SEASON_SCOPE_RE = re.compile(r"^s(?P<season>\d+)$", re.IGNORECASE)
_RANGE_SEGMENT_RE = re.compile(
    r"^\s*e?(?P<start>\d+)(?:\s*-\s*e?(?P<end>\d+)?)?\s*$",
    re.IGNORECASE,
)


class AniBridgeDatasetMeta(Base):
    """Metadata row for the currently imported AniBridge dataset."""

    __tablename__ = "anibridge_dataset_meta"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_anibridge_dataset_meta_singleton"),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        server_default=text("1"),
        default=1,
    )
    schema_version: Mapped[str] = mapped_column(String, nullable=False)
    dataset_version: Mapped[str] = mapped_column(String, nullable=False)
    source_url: Mapped[str] = mapped_column(String, nullable=False)
    entry_count: Mapped[int] = mapped_column(
        Integer,
        server_default=text("0"),
        nullable=False,
        default=0,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class AniBridgeMapping(Base):
    """Directional AniBridge mapping edge between AniList and a TMDB or TVDB title."""

    __tablename__ = "anibridge_mappings"
    __table_args__ = (
        CheckConstraint(
            f"source_provider IN ({_PROVIDER_LIST})",
            name="ck_anibridge_mappings_source_provider",
        ),
        CheckConstraint(
            f"target_provider IN ({_PROVIDER_LIST})",
            name="ck_anibridge_mappings_target_provider",
        ),
        CheckConstraint(
            "source_provider <> target_provider",
            name="ck_anibridge_mappings_cross_provider",
        ),
        CheckConstraint(
            "source_start >= 1 AND (source_end IS NULL OR source_end >= source_start)",
            name="ck_anibridge_mappings_source_bounds",
        ),
        CheckConstraint(
            "ratio IS NULL OR ratio <> 0",
            name="ck_anibridge_mappings_nonzero_ratio",
        ),
        UniqueConstraint(
            "source_descriptor",
            "target_descriptor",
            "source_range_raw",
            "target_range_raw",
            name="uq_anibridge_mappings_edge",
        ),
        Index(
            "ix_anibridge_mappings_source_lookup",
            "source_provider",
            "source_id",
            "source_scope",
        ),
        Index(
            "ix_anibridge_mappings_target_lookup",
            "target_provider",
            "target_id",
            "target_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    source_provider: Mapped[str] = mapped_column(String, nullable=False)
    source_id: Mapped[int] = mapped_column(Integer, nullable=False)
    source_scope: Mapped[str | None] = mapped_column(String, nullable=True)
    source_descriptor: Mapped[str] = mapped_column(String, nullable=False)
    target_provider: Mapped[str] = mapped_column(String, nullable=False)
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)
    target_scope: Mapped[str | None] = mapped_column(String, nullable=True)
    target_descriptor: Mapped[str] = mapped_column(String, nullable=False)
    source_range_raw: Mapped[str] = mapped_column(String, nullable=False)
    target_range_raw: Mapped[str] = mapped_column(String, nullable=False)
    source_start: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_segments: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    ratio: Mapped[int | None] = mapped_column(Integer, nullable=True)


def edges_with_anilist(provider: str, anilist_ids: Any) -> sa.ColumnElement[bool]:
    """Edges between AniList entries (IDs or a column) and titles of `provider`."""
    return sa.or_(
        sa.and_(
            AniBridgeMapping.source_provider == "anilist",
            AniBridgeMapping.source_id.in_(anilist_ids),
            AniBridgeMapping.target_provider == provider,
        ),
        sa.and_(
            AniBridgeMapping.target_provider == "anilist",
            AniBridgeMapping.target_id.in_(anilist_ids),
            AniBridgeMapping.source_provider == provider,
        ),
    )


def edges_with_titles(provider: str, title_ids: Any) -> sa.ColumnElement[bool]:
    """Edges between titles of `provider` and AniList entries."""
    return sa.or_(
        sa.and_(
            AniBridgeMapping.source_provider == provider,
            AniBridgeMapping.source_id.in_(title_ids),
        ),
        sa.and_(
            AniBridgeMapping.target_provider == provider,
            AniBridgeMapping.target_id.in_(title_ids),
        ),
    )


@dataclass(frozen=True, slots=True)
class ParsedRangeSegment:
    """1-based inclusive episode range segment (`end=None` means open-ended)."""

    start: int
    end: int | None

    def to_dict(self) -> dict[str, int | None]:
        return {"start": self.start, "end": self.end}


def parse_scope(scope: str | None) -> int | None:
    """Parse an AniBridge season scope like 's1' or 's0' into an integer season number."""
    if not scope or not isinstance(scope, str):
        return None
    match = _SEASON_SCOPE_RE.match(scope.strip())
    return int(match.group("season")) if match else None


def parse_single_range(raw: str) -> ParsedRangeSegment | None:
    """Parse a single source range ('1', '1-12', '13-', 'e1-e12')."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    has_hyphen = "-" in cleaned
    match = _RANGE_SEGMENT_RE.match(cleaned)
    if not match:
        return None

    start = int(match.group("start"))
    if start < 1:
        return None

    end_str = match.group("end")
    if end_str is not None:
        end = int(end_str)
        if end < start:
            return None
        return ParsedRangeSegment(start=start, end=end)

    if has_hyphen:
        return ParsedRangeSegment(start=start, end=None)

    return ParsedRangeSegment(start=start, end=start)


def parse_range_spec(raw: str) -> tuple[list[ParsedRangeSegment], int | None] | None:
    """Parse target range specification with optional non-contiguous segments and '|ratio'."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None

    ratio: int | None = None
    if "|" in cleaned:
        parts = cleaned.split("|")
        if len(parts) != 2:
            return None
        range_part, ratio_part = parts[0].strip(), parts[1].strip()
        if not ratio_part:
            return None
        try:
            ratio = int(ratio_part)
        except ValueError:
            return None
        if ratio == 0:
            return None
    else:
        range_part = cleaned

    raw_segments = [seg.strip() for seg in range_part.split(",")]
    if not raw_segments or any(not s for s in raw_segments):
        return None

    segments: list[ParsedRangeSegment] = []
    for idx, seg_str in enumerate(raw_segments):
        parsed_seg = parse_single_range(seg_str)
        if parsed_seg is None:
            return None
        if parsed_seg.end is None and idx < len(raw_segments) - 1:
            return None
        segments.append(parsed_seg)

    return segments, ratio


def expand_range_episodes(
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


def map_episode_across_ranges(
    *,
    source_start: int,
    source_end: int | None,
    target_segments: list[dict[str, Any]],
    ratio: int | None,
    source_max_ep: int | None = None,
    target_max_ep: int | None = None,
    fallback_open_length: int = 12,
) -> tuple[list[tuple[int, int]], bool]:
    """Compute (source_episode, target_episode) pairs for a directional mapping edge."""
    is_open = source_end is None or any(s.get("end") is None for s in target_segments)
    tgt_eps, _, _ = expand_range_episodes(
        target_segments,
        max_bound=target_max_ep,
        fallback_open_length=fallback_open_length,
    )

    if source_end is not None:
        src_eps = list(range(source_start, source_end + 1))
    elif source_max_ep is not None and source_max_ep >= source_start:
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


async def get_anibridge_mapped_show_ids(
    session: AsyncSession,
    tmdb_ids: Sequence[int],
) -> set[int]:
    """Return subset of tmdb_ids present in anibridge_mappings."""
    if not tmdb_ids:
        return set()
    try:
        tids_list = list(
            dict.fromkeys(
                int(t)
                for t in tmdb_ids
                if isinstance(t, (int, str)) and str(t).isdigit()
            )
        )
        if not tids_list:
            return set()
        stmt = (
            select(
                sa.case(
                    (
                        AniBridgeMapping.source_provider == "tmdb_show",
                        AniBridgeMapping.source_id,
                    ),
                    else_=AniBridgeMapping.target_id,
                )
            )
            .where(edges_with_titles("tmdb_show", tids_list))
            .distinct()
        )
        res = await session.execute(stmt)
        return {int(row[0]) for row in res.all() if row[0] is not None}
    except Exception as exc:
        logger.debug("Failed querying anibridge_mappings for shows: %s", exc)
        return set()


async def get_anibridge_anilist_id_for_tmdb(
    session: AsyncSession,
    tmdb_id: int,
) -> int | None:
    """Return AniList ID for a TMDB show mapped in anibridge_mappings, preferring 's1' scope."""
    try:
        scope_col = sa.case(
            (
                AniBridgeMapping.source_provider == "tmdb_show",
                AniBridgeMapping.source_scope,
            ),
            else_=AniBridgeMapping.target_scope,
        )
        anilist_id_col = sa.case(
            (
                AniBridgeMapping.source_provider == "tmdb_show",
                AniBridgeMapping.target_id,
            ),
            else_=AniBridgeMapping.source_id,
        )
        stmt = (
            select(anilist_id_col.label("anilist_id"))
            .select_from(
                sa.join(
                    AniBridgeMapping,
                    Media,
                    sa.and_(
                        Media.kind == "anime",
                        Media.anilist_id == anilist_id_col,
                    ),
                )
            )
            .where(edges_with_titles("tmdb_show", [tmdb_id]))
            .order_by(
                sa.case(
                    (scope_col == "s1", 0),
                    else_=1,
                ),
                AniBridgeMapping.id,
            )
            .limit(1)
        )
        row = (await session.execute(stmt)).first()
        return int(row[0]) if row and row[0] is not None else None
    except Exception as exc:
        logger.debug("Failed checking anibridge anilist mapping for tmdb_id=%s: %s", tmdb_id, exc)
        return None
