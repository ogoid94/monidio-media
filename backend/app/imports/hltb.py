"""Parser for the CSV export of a HowLongToBeat profile (INGESTION §5).

A file with other columns is refused as a whole, and values that can't be read are left out
with a warning, never guessed.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from app.core.csv_files import open_csv_reader
from app.core.uploads import InvalidUploadArchiveError
from app.imports.mal import parse_mal_date_to_utc

MAX_GAMES = 5000
MAX_NOTES_LENGTH = 10_000
MAX_PLATFORM_LENGTH = 60

#: Field -> column name, without spaces and punctuation
COLUMNS = {
    "title": "title",
    "platform": "platform",
    "playing": "playing",
    "completed": "completed",
    "retired": "retired",
    "backlog": "backlog",
    "review": "review",
    "general_notes": "generalnotes",
    "review_notes": "reviewnotes",
    "retired_notes": "retirednotes",
    "completed_on": "completiondate",
    "updated_at": "updated",
    "progress": "progress",
    "main_story": "mainstory",
    "main_sides": "mainsides",
    "completionist": "completionist",
    "co_op": "coop",
    "multi_player": "multiplayer",
}
#: Times the person entered; the longest one is the time played. Speedruns are left out.
TIME_COLUMNS = (
    "progress",
    "main_story",
    "main_sides",
    "completionist",
    "co_op",
    "multi_player",
)
NOTES_COLUMNS = ("general_notes", "review_notes", "retired_notes")
#: Lists and the status they stand for. The first one a game is on counts.
STATUS_COLUMNS = {
    "playing": "watching",
    "completed": "completed",
    "retired": "dropped",
    "backlog": "plan_to_watch",
}

_DURATION = re.compile(r"^(\d{1,5}):([0-5]\d):([0-5]\d)$")


@dataclass(slots=True)
class HltbGame:
    """One row: a game on one platform."""

    title: str
    platform: str | None = None
    #: None when the game is only on lists the app doesn't have (Replay, custom tabs)
    status: str | None = None
    is_completed: bool = False
    completed_on: datetime | None = None
    updated_at: datetime | None = None
    hours: Decimal | None = None
    rating: int | None = None
    notes: str | None = None


@dataclass(slots=True)
class ParsedHltbExport:
    games: list[HltbGame] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _key(name: str | None) -> str:
    return "".join(c for c in (name or "").lower() if c.isalnum())


def _find_columns(headers: list[str]) -> dict[str, str]:
    by_key = {_key(header): header for header in reversed(headers)}
    columns = {name: by_key[key] for name, key in COLUMNS.items() if key in by_key}
    if "title" not in columns or not columns.keys() & STATUS_COLUMNS.keys():
        found = ", ".join(header for header in headers if header)[:500] or "none"
        raise InvalidUploadArchiveError(
            "This doesn't look like a HowLongToBeat export: it needs a title and at least one of "
            f"the lists Playing, Completed, Retired or Backlog. Columns found: {found}."
        )
    return columns


def _hours(value: str) -> Decimal | None:
    match = _DURATION.match(value)
    if match is None:
        raise ValueError(value)
    hours, minutes, seconds = map(int, match.groups())
    total = (Decimal(hours * 3600 + minutes * 60 + seconds) / 3600).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )
    return total or None


def _rating(value: str) -> int | None:
    """Convert a review from 0-100, where 0 is "not rated", to 1-10."""
    review = int(value)
    if not 0 <= review <= 100:
        raise ValueError(value)
    return max(1, (review + 5) // 10) if review else None


def _utc_time(value: str) -> datetime:
    """Read the time of a change. The file names no timezone; the times fit UTC."""
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


def parse_hltb_csv(path: Path, *, user_timezone: str = "Europe/Zurich") -> ParsedHltbExport:
    """Read an export. Raises InvalidUploadArchiveError if it can't be used at all."""
    export = ParsedHltbExport()
    unreadable: dict[str, tuple[int, str]] = {}

    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = open_csv_reader(file)
            columns = _find_columns(list(reader.fieldnames or []))

            def read[T](row: dict[str, str], name: str, convert: Callable[[str], T]) -> T | None:
                """Convert a cell; count it as unreadable if that fails."""
                value = text(row, name)
                if not value or value == "--":
                    return None
                try:
                    return convert(value)
                except ValueError:
                    count, example = unreadable.get(columns[name], (0, value))
                    unreadable[columns[name]] = (count + 1, example)
                    return None

            def text(row: dict[str, str], name: str) -> str:
                # Postgres can't store NUL characters
                raw = row.get(columns[name]) if name in columns else None
                return (raw or "").replace("\x00", "").strip()

            def to_date(value: str) -> datetime:
                parsed = parse_mal_date_to_utc(value, user_timezone)
                if parsed is None:
                    raise ValueError(value)
                return parsed

            for row in reader:
                title = text(row, "title")
                if not title:
                    continue
                if len(export.games) >= MAX_GAMES:
                    raise InvalidUploadArchiveError(f"More than {MAX_GAMES} games in the file.")
                marked = [name for name in STATUS_COLUMNS if text(row, name)]
                notes = [text(row, name) for name in NOTES_COLUMNS]
                hours = [read(row, name, _hours) for name in TIME_COLUMNS]
                export.games.append(
                    HltbGame(
                        title=title,
                        platform=text(row, "platform")[:MAX_PLATFORM_LENGTH] or None,
                        status=STATUS_COLUMNS[marked[0]] if marked else None,
                        is_completed="completed" in marked,
                        completed_on=read(row, "completed_on", to_date),
                        updated_at=read(row, "updated_at", _utc_time),
                        hours=max((h for h in hours if h is not None), default=None),
                        rating=read(row, "review", _rating),
                        notes="\n\n".join(filter(None, notes))[:MAX_NOTES_LENGTH] or None,
                    )
                )
    except UnicodeDecodeError as exc:
        raise InvalidUploadArchiveError(
            'Not a UTF-8 file. If you saved it with Excel, choose "CSV UTF-8".'
        ) from exc
    except csv.Error as exc:
        raise InvalidUploadArchiveError(f"Not a readable CSV file: {exc}.") from exc

    if not export.games:
        raise InvalidUploadArchiveError("No games in the file.")
    export.warnings = [
        f'{count} value(s) in the column "{column}" could not be read and were left out, for '
        f'example "{example[:60]}".'
        for column, (count, example) in unreadable.items()
    ]
    return export
