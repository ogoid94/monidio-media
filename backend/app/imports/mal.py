"""Secure streaming lxml parser for MAL XML (.xml and .xml.gz) exports (INGESTION §5)."""

from __future__ import annotations

import contextlib
import gzip
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import IO
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lxml import etree

from app.core.uploads import (
    MAX_DECOMPRESSED_BYTES,
    BoundedBinaryReader,
    InvalidUploadArchiveError,
)

# Defensive upper bounds for untrusted MAL XML counters (Finding 2)
MAX_MAL_WATCHED_EPISODES = 5000
MAX_MAL_TIMES_WATCHED = 100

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


@contextlib.contextmanager
def _open_bounded_mal_stream(
    path: Path,
    *,
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> Iterator[BoundedBinaryReader]:
    """Open a `.xml` or `.xml.gz` file as a bounded stream with XXE entity rejection."""
    with path.open("rb") as probe:
        magic = probe.read(2)

    try:
        with contextlib.ExitStack() as stack:
            raw_stream: IO[bytes] | gzip.GzipFile
            if magic == b"\x1f\x8b" or path.name.lower().endswith(".gz"):
                raw_stream = stack.enter_context(gzip.open(path, "rb"))
            else:
                raw_stream = stack.enter_context(path.open("rb"))

            reader = BoundedBinaryReader(
                raw_stream,
                max_bytes=max_decompressed_bytes,
                forbid_xml_entities=True,
            )
            yield reader
    except OSError as exc:
        raise InvalidUploadArchiveError(f"Unable to open MAL XML file: {exc}") from exc


def parse_mal_xml_file(
    path: Path,
    *,
    user_timezone: str = "Europe/Zurich",
    max_decompressed_bytes: int = MAX_DECOMPRESSED_BYTES,
) -> ParsedMalExport:
    """Stream-parse MAL XML file using lxml.etree.iterparse with entity/network disabled."""
    items: list[ParsedMalAnimeItem] = []

    with _open_bounded_mal_stream(
        path, max_decompressed_bytes=max_decompressed_bytes
    ) as xml_stream:
        try:
            context = etree.iterparse(
                xml_stream,
                events=("end",),
                resolve_entities=False,
                no_network=True,
                dtd_validation=False,
                load_dtd=False,
                huge_tree=False,
            )
            for _event, elem in context:
                if elem.tag != "anime":
                    continue

                def _text(tag: str, el: etree._Element = elem) -> str:
                    child = el.find(tag)
                    if child is None or child.text is None:
                        return ""
                    return child.text.strip()

                raw_id = _text("series_animedb_id")
                try:
                    mal_id = int(raw_id)
                except ValueError:
                    mal_id = 0

                if mal_id > 0:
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
                    try:
                        watched_episodes = max(0, int(raw_eps)) if raw_eps else 0
                    except ValueError:
                        watched_episodes = 0

                    raw_times = _text("my_times_watched")
                    try:
                        times_watched = max(0, int(raw_times)) if raw_times else 0
                    except ValueError:
                        times_watched = 0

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
                            watched_episodes=watched_episodes,
                            times_watched=times_watched,
                            start_date=start_date,
                            finish_date=finish_date,
                            notes=notes,
                        )
                    )

                # Clear processed <anime> subtree and preceding siblings to bound memory O(1)
                elem.clear(keep_tail=False)
                parent = elem.getparent()
                if parent is not None:
                    while elem.getprevious() is not None:
                        del parent[0]

        except InvalidUploadArchiveError:
            raise
        except etree.XMLSyntaxError as exc:
            raise InvalidUploadArchiveError(f"Invalid MAL XML syntax: {exc}") from exc

    return ParsedMalExport(items=items)
