"""Parser and validator for the AniBridge mappings.json schema."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_DESCRIPTOR_RE = re.compile(
    r"^(?P<provider>[a-z0-9_]+):(?P<id>\d+)(?::(?P<scope>[a-z0-9_]+))?$",
    re.IGNORECASE,
)
_SEASON_SCOPE_RE = re.compile(r"^s(?P<season>\d+)$", re.IGNORECASE)
_RANGE_SEGMENT_RE = re.compile(
    r"^\s*e?(?P<start>\d+)(?:\s*-\s*e?(?P<end>\d+)?)?\s*$",
    re.IGNORECASE,
)

SUPPORTED_PROVIDERS = frozenset({"anilist", "tmdb_show"})


@dataclass(frozen=True, slots=True)
class ParsedDescriptor:
    """Normalized AniBridge provider descriptor."""

    provider: str
    entry_id: int
    scope: str | None
    raw: str

    @property
    def season_number(self) -> int | None:
        if not self.scope:
            return None
        match = _SEASON_SCOPE_RE.match(self.scope)
        return int(match.group("season")) if match else None


@dataclass(frozen=True, slots=True)
class ParsedRangeSegment:
    """1-based inclusive episode range segment (`end=None` means open-ended)."""

    start: int
    end: int | None

    def to_dict(self) -> dict[str, int | None]:
        return {"start": self.start, "end": self.end}


@dataclass(frozen=True, slots=True)
class ParsedMappingEdge:
    """Validated directional mapping edge between anilist and tmdb_show."""

    source_provider: str
    source_id: int
    source_scope: str | None
    source_descriptor: str
    target_provider: str
    target_id: int
    target_scope: str | None
    target_descriptor: str
    source_range_raw: str
    target_range_raw: str
    source_start: int
    source_end: int | None
    target_segments: list[ParsedRangeSegment]
    ratio: int | None


@dataclass(slots=True)
class ParsedAniBridgeDataset:
    """Parsed and validated AniBridge dataset payload."""

    schema_version: str
    dataset_version: str
    edges: list[ParsedMappingEdge] = field(default_factory=list)
    malformed_count: int = 0
    ignored_provider_count: int = 0


def parse_descriptor(raw: str) -> ParsedDescriptor | None:
    """Parse an AniBridge descriptor string (`anilist:123` or `tmdb_show:456:s1`)."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    match = _DESCRIPTOR_RE.match(cleaned)
    if not match:
        return None

    provider = match.group("provider").lower()
    try:
        entry_id = int(match.group("id"))
    except ValueError:
        return None
    if entry_id <= 0:
        return None

    raw_scope = match.group("scope")
    scope = raw_scope.lower() if raw_scope else None

    if provider == "anilist":
        if scope is not None:
            return None
        canonical = f"anilist:{entry_id}"
    elif provider == "tmdb_show":
        if scope is None or not _SEASON_SCOPE_RE.match(scope):
            return None
        canonical = f"tmdb_show:{entry_id}:{scope}"
    else:
        canonical = f"{provider}:{entry_id}" + (f":{scope}" if scope else "")

    return ParsedDescriptor(
        provider=provider,
        entry_id=entry_id,
        scope=scope,
        raw=canonical,
    )


def parse_single_range(raw: str) -> ParsedRangeSegment | None:
    """Parse a single source range (`1`, `1-12`, `13-`, `e1-e12`)."""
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


def parse_target_range_spec(
    raw: str,
) -> tuple[list[ParsedRangeSegment], int | None] | None:
    """Parse target range specification with optional non-contiguous segments and `|ratio`."""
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
        # Only the final segment in a multi-segment target range may be open-ended
        if parsed_seg.end is None and idx < len(raw_segments) - 1:
            return None
        segments.append(parsed_seg)

    return segments, ratio


def validate_ratio_segment_length(
    src_len: int,
    tgt_len: int,
    ratio: int | None,
) -> bool:
    """Verify closed source/target episode counts are compatible with declared ratio.

    When `ratio` is None (or +/-1), closed ranges must strictly have equal length.
    """
    if src_len <= 0 or tgt_len <= 0:
        return False
    if ratio is None:
        return src_len == tgt_len
    if ratio in (1, -1):
        return src_len == tgt_len
    if ratio > 0:
        return (src_len == tgt_len * ratio) or (tgt_len == src_len * ratio)
    abs_ratio = abs(ratio)
    return (tgt_len == src_len * abs_ratio) or (src_len == tgt_len * abs_ratio)


def _validate_range_compatibility(
    source_seg: ParsedRangeSegment,
    target_segments: list[ParsedRangeSegment],
    ratio: int | None,
) -> bool:
    """Verify closed source/target episode counts are compatible with the declared ratio."""
    if source_seg.end is None or any(s.end is None for s in target_segments):
        return True

    src_len = source_seg.end - source_seg.start + 1
    tgt_len = sum((s.end - s.start + 1) for s in target_segments if s.end is not None)
    return validate_ratio_segment_length(src_len, tgt_len, ratio)


def parse_anibridge_json(
    data: Any,
    *,
    release_fallback_version: str = "latest",
) -> ParsedAniBridgeDataset:
    """Validate and extract directional `anilist` <-> `tmdb_show` edges from parsed JSON."""
    if not isinstance(data, dict):
        raise ValueError("AniBridge dataset root must be a JSON object.")

    raw_meta = data.get("$meta")
    meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    schema_version = str(
        meta.get("schema_version")
        or meta.get("schemaVersion")
        or data.get("$schema")
        or "1.0"
    ).strip()
    dataset_version = str(
        meta.get("version")
        or meta.get("release")
        or meta.get("generated_at")
        or release_fallback_version
    ).strip()

    result = ParsedAniBridgeDataset(
        schema_version=schema_version or "1.0",
        dataset_version=dataset_version or release_fallback_version,
    )

    seen_edges: set[tuple[str, str, str, str]] = set()

    for raw_source_desc, targets_obj in data.items():
        if not isinstance(raw_source_desc, str) or raw_source_desc.startswith("$"):
            continue

        src_desc = parse_descriptor(raw_source_desc)
        if src_desc is None:
            result.malformed_count += 1
            continue

        if src_desc.provider not in SUPPORTED_PROVIDERS:
            result.ignored_provider_count += 1
            continue

        if not isinstance(targets_obj, dict):
            result.malformed_count += 1
            continue

        for raw_target_desc, range_map in targets_obj.items():
            if not isinstance(raw_target_desc, str) or raw_target_desc.startswith("$"):
                continue

            tgt_desc = parse_descriptor(raw_target_desc)
            if tgt_desc is None:
                result.malformed_count += 1
                continue

            if tgt_desc.provider not in SUPPORTED_PROVIDERS:
                result.ignored_provider_count += 1
                continue

            if src_desc.provider == tgt_desc.provider:
                result.malformed_count += 1
                continue

            if not isinstance(range_map, dict) or not range_map:
                result.malformed_count += 1
                continue

            for raw_src_range, raw_tgt_range in range_map.items():
                if not isinstance(raw_src_range, str) or not isinstance(raw_tgt_range, str):
                    result.malformed_count += 1
                    continue

                src_seg = parse_single_range(raw_src_range)
                tgt_parsed = parse_target_range_spec(raw_tgt_range)
                if src_seg is None or tgt_parsed is None:
                    result.malformed_count += 1
                    continue

                tgt_segments, ratio = tgt_parsed
                if not _validate_range_compatibility(src_seg, tgt_segments, ratio):
                    result.malformed_count += 1
                    continue

                norm_src_range = raw_src_range.strip()
                norm_tgt_range = raw_tgt_range.strip()
                edge_key = (
                    src_desc.raw,
                    tgt_desc.raw,
                    norm_src_range,
                    norm_tgt_range,
                )
                if edge_key in seen_edges:
                    continue
                seen_edges.add(edge_key)

                result.edges.append(
                    ParsedMappingEdge(
                        source_provider=src_desc.provider,
                        source_id=src_desc.entry_id,
                        source_scope=src_desc.scope,
                        source_descriptor=src_desc.raw,
                        target_provider=tgt_desc.provider,
                        target_id=tgt_desc.entry_id,
                        target_scope=tgt_desc.scope,
                        target_descriptor=tgt_desc.raw,
                        source_range_raw=norm_src_range,
                        target_range_raw=norm_tgt_range,
                        source_start=src_seg.start,
                        source_end=src_seg.end,
                        target_segments=tgt_segments,
                        ratio=ratio,
                    )
                )

    return result


def parse_anibridge_file(
    file_path: Path,
    *,
    release_fallback_version: str = "latest",
) -> ParsedAniBridgeDataset:
    """Load and parse an uncompressed `mappings.json` file from disk."""
    with file_path.open("rb") as fh:
        raw_data = json.load(fh)
    return parse_anibridge_json(
        raw_data,
        release_fallback_version=release_fallback_version,
    )
