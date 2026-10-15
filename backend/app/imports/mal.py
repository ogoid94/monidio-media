"""Secure lxml parser for MAL XML (.xml and .xml.gz) anime list exports (INGESTION §5)."""

from __future__ import annotations

import gzip
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lxml import etree

from app.core.uploads import (
    MAX_DECOMPRESSED_BYTES,
    InvalidUploadArchiveError,
    read_bounded_stream,
)

_DOCTYPE_ENTITY_RE = re.compile(rb"<!ENTITY\b", re.IGNORECASE)

MAL_STATUS_MAP: dict[str, str] = {
    "watching": "watching",
    "1": "watching",
    "completed": "completed",
    "2": "completed",
    "on-hold": "watching",
    "on hold": "watching",
    "3": "watching",
    "dropped": "dropped",
    "4": "dropped",
    "plan to watch": "plan_to_watch",
    "plantowatch": "plan_to_watch",
    "6": "plan_to_watch",
}


@dataclass(slots=True)
class ParsedMalAnimeItem:
    """Normalized record parsed from a `<anime>` element in a MAL export."""

    mal_id: int
    title: str
    status: str | None
    score: int | None
    watched_episodes: int
    times_watched: int
    start_date: datetime | None
    finish_date: datetime | None
    notes: str | None


@dataclass(slots=True)
class ParsedMalExport:
    """All anime entries parsed from a MAL XML export."""

    items: list[ParsedMalAnimeItem] = field(default_factory=list)


def parse_mal_date_to_utc(
    date_str: str | None,
    user_timezone: str = "Europe/Zurich",
) -> datetime | None:
    """Convert MAL `YYYY-MM-DD` date string to 12:00 in user's timezone (UTC timestamptz).

    Returns None for `'0000-00-00'`, empty strings, or partial dates with `'00'` month/day.
    """
    if not date_str:
        return None
    cleaned = date_str.strip()
    if not cleaned or cleaned == "0000-00-00":
        return None

    parts = cleaned.split("-")
    if len(parts) != 3:
        return None
    try:
        year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
        if year < 1900 or month < 1 or month > 12 or day < 1 or day > 31:
            return None
        try:
            tz = ZoneInfo(user_timezone)
        except (ZoneInfoNotFoundError, KeyError, ValueError):
            tz = ZoneInfo("Europe/Zurich")
        local_noon = datetime(year, month, day, 12, 0, 0, tzinfo=tz)
        return local_noon.astimezone(UTC)
    except ValueError:
        return None


def _read_mal_xml_bytes(
    path: Path,
    *,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> bytes:
    with path.open("rb") as fh:
        magic = fh.read(2)

    if magic == b"\x1f\x8b" or path.name.lower().endswith(".gz"):
        try:
            with gzip.open(path, "rb") as gz_stream:
                raw_bytes, _ = read_bounded_stream(
                    gz_stream, max_bytes=max_decompressed_bytes
                )
                return raw_bytes
        except InvalidUploadArchiveError:
            raise
        except OSError as exc:
            raise InvalidUploadArchiveError(f"Invalid gzip XML file: {exc}") from exc

    with path.open("rb") as raw_stream:
        raw_bytes, _ = read_bounded_stream(
            raw_stream, max_bytes=max_decompressed_bytes
        )
        return raw_bytes


def parse_mal_xml_file(
    path: Path,
    *,
    user_timezone: str = "Europe/Zurich",
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> ParsedMalExport:
    """Parse MAL XML file using lxml with entity resolution and network access disabled."""
    raw_xml = _read_mal_xml_bytes(path, max_decompressed_bytes=max_decompressed_bytes)
    if _DOCTYPE_ENTITY_RE.search(raw_xml):
        raise InvalidUploadArchiveError(
            "XML entity declarations (<!ENTITY ...>) are forbidden."
        )

    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        dtd_validation=False,
        load_dtd=False,
        huge_tree=False,
    )
    try:
        root = etree.fromstring(raw_xml, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise InvalidUploadArchiveError(f"Invalid MAL XML syntax: {exc}") from exc

    items: list[ParsedMalAnimeItem] = []
    for anime_el in root.findall(".//anime"):
        def _text(tag: str, el: etree._Element = anime_el) -> str:
            child = el.find(tag)
            if child is None or child.text is None:
                return ""
            return child.text.strip()

        raw_id = _text("series_animedb_id")
        try:
            mal_id = int(raw_id)
        except ValueError:
            continue
        if mal_id <= 0:
            continue

        title = _text("series_title") or f"MAL #{mal_id}"
        raw_status = _text("my_status").lower()
        status = MAL_STATUS_MAP.get(raw_status)

        raw_score = _text("my_score")
        score: int | None = None
        if raw_score.isdigit():
            val = int(raw_score)
            if 1 <= val <= 10:
                score = val

        raw_eps = _text("my_watched_episodes")
        watched_episodes = int(raw_eps) if raw_eps.isdigit() else 0

        raw_times = _text("my_times_watched")
        times_watched = int(raw_times) if raw_times.isdigit() else 0

        start_date = parse_mal_date_to_utc(_text("my_start_date"), user_timezone)
        finish_date = parse_mal_date_to_utc(_text("my_finish_date"), user_timezone)

        raw_comments = _text("my_comments")
        notes = raw_comments if raw_comments else None

        items.append(
            ParsedMalAnimeItem(
                mal_id=mal_id,
                title=title,
                status=status,
                score=score,
                watched_episodes=max(0, watched_episodes),
                times_watched=max(0, times_watched),
                start_date=start_date,
                finish_date=finish_date,
                notes=notes,
            )
        )

    return ParsedMalExport(items=items)
