"""Parser for the CSV export of a HowLongToBeat profile (INGESTION §5).

The column names were not confirmed with a real export yet (OPEN_QUESTIONS Q2). They are all
in `COLUMNS` and `TIME_COLUMNS`. A file with other columns is refused as a whole, and values
that can't be read are left out with a warning, never guessed.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from app.core.csv_files import open_csv_reader
from app.core.uploads import InvalidUploadArchiveError
from app.imports.mal import parse_mal_date_to_utc

MAX_GAMES = 5000
MAX_HOURS = Decimal(99999)
MAX_NOTES_LENGTH = 10_000
MAX_PLATFORM_LENGTH = 60

#: Field -> accepted column names, without spaces and punctuation
COLUMNS: dict[str, tuple[str, ...]] = {
    "title": ("title", "game", "name"),
    "platform": ("platform",),
    "playing": ("playing",),
    "completed": ("completed",),
    "retired": ("retired",),
    "backlog": ("backlog",),
    "review": ("review", "rating", "score"),
    "notes": ("generalnotes", "notes"),
    "review_notes": ("reviewnotes",),
    "completed_on": ("completiondate", "completeddate", "datecompleted"),
    "updated_on": ("updated", "lastupdated", "dateupdated"),
}
#: Times the person entered; the longest one is the time played
TIME_COLUMNS = ("progress", "mainstory", "mainextras", "mainextra", "completionist")
#: Lists and the status they stand for. The first one a game is on counts.
STATUS_COLUMNS = {
    "playing": "watching",
    "completed": "completed",
    "retired": "dropped",
    "backlog": "plan_to_watch",
}

_NOT_MARKED = frozenset({"", "0", "no", "n", "false", "-", "--"})
_DURATION = re.compile(
    r"^(?:(?P<h>\d+)\s*h[a-z]*)?\s*(?:(?P<m>\d+)\s*m[a-z]*)?\s*(?:(?P<s>\d+)\s*s[a-z]*)?$", re.I
)
_CLOCK = re.compile(r"^(?P<h>\d+):(?P<m>[0-5]\d):(?P<s>[0-5]\d)$")


@dataclass(slots=True)
class HltbGame:
    """One row: a game on one platform."""

    title: str
    platform: str | None = None
    #: None when the game is only on lists the app doesn't have (Replay, custom tabs)
    status: str | None = None
    is_completed: bool = False
    completed_on: datetime | None = None
    updated_on: datetime | None = None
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
    columns = {
        name: by_key[key]
        for name, keys in COLUMNS.items()
        if (key := next((k for k in keys if k in by_key), None))
    }
    columns |= {key: by_key[key] for key in TIME_COLUMNS if key in by_key}
    if "title" not in columns or not columns.keys() & STATUS_COLUMNS.keys():
        found = ", ".join(header for header in headers if header)[:500] or "none"
        raise InvalidUploadArchiveError(
            "This doesn't look like a HowLongToBeat export: it needs a title and at least one of "
            f"the lists Playing, Completed, Retired or Backlog. Columns found: {found}."
        )
    return columns


def _hours(value: str) -> Decimal | None:
    match = _CLOCK.match(value) or _DURATION.match(value)
    if match is None:
        raise ValueError(value)
    hours, minutes, seconds = (int(match[part] or 0) for part in "hms")
    total = (Decimal(hours * 3600 + minutes * 60 + seconds) / 3600).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )
    if total > MAX_HOURS:
        raise ValueError(value)
    return total or None


def _score(value: str) -> Decimal | None:
    try:
        score = Decimal(value.removesuffix("%").strip())
    except InvalidOperation as exc:
        raise ValueError(value) from exc
    if not 0 <= score <= 100:
        raise ValueError(value)
    return score or None


def _set_ratings(games: list[HltbGame], scores: list[tuple[Decimal | None, bool]]) -> None:
    """Convert to 1-10. The scale is 0-100 if any value in the file needs it."""
    is_percent = any(score is not None and (percent or score > 10) for score, percent in scores)
    for game, (score, _) in zip(games, scores, strict=True):
        if score is not None:
            value = score / 10 if is_percent else score
            game.rating = max(1, int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP)))


def parse_hltb_csv(path: Path, *, user_timezone: str = "Europe/Zurich") -> ParsedHltbExport:
    """Read an export. Raises InvalidUploadArchiveError if it can't be used at all."""
    export = ParsedHltbExport()
    unreadable: dict[str, tuple[int, str]] = {}
    scores: list[tuple[Decimal | None, bool]] = []

    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = open_csv_reader(file)
            columns = _find_columns(list(reader.fieldnames or []))

            def read[T](row: dict[str, str], name: str, convert: Callable[[str], T]) -> T | None:
                """Convert a cell; count it as unreadable if that fails."""
                value = text(row, name)
                if not value or value in ("--", "-"):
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

            def to_date(value: str) -> datetime | None:
                if value.startswith("0000-00-00"):
                    return None
                parsed = parse_mal_date_to_utc(value[:10], user_timezone)
                if parsed is None:
                    raise ValueError(value)
                return parsed

            for row in reader:
                title = text(row, "title")
                if not title:
                    continue
                if len(export.games) >= MAX_GAMES:
                    raise InvalidUploadArchiveError(f"More than {MAX_GAMES} games in the file.")
                marked = [
                    name for name in STATUS_COLUMNS if text(row, name).lower() not in _NOT_MARKED
                ]
                notes = [text(row, name) for name in ("notes", "review_notes")]
                hours = [read(row, name, _hours) for name in TIME_COLUMNS]
                export.games.append(
                    HltbGame(
                        title=title,
                        platform=text(row, "platform")[:MAX_PLATFORM_LENGTH] or None,
                        status=STATUS_COLUMNS[marked[0]] if marked else None,
                        is_completed="completed" in marked,
                        completed_on=read(row, "completed_on", to_date),
                        updated_on=read(row, "updated_on", to_date),
                        hours=max((h for h in hours if h is not None), default=None),
                        notes="\n\n".join(filter(None, notes))[:MAX_NOTES_LENGTH] or None,
                    )
                )
                scores.append((read(row, "review", _score), text(row, "review").endswith("%")))
    except UnicodeDecodeError as exc:
        raise InvalidUploadArchiveError(
            'Not a UTF-8 file. If you saved it with Excel, choose "CSV UTF-8".'
        ) from exc
    except csv.Error as exc:
        raise InvalidUploadArchiveError(f"Not a readable CSV file: {exc}.") from exc

    if not export.games:
        raise InvalidUploadArchiveError("No games in the file.")
    _set_ratings(export.games, scores)
    export.warnings = [
        f'{count} value(s) in the column "{column}" could not be read and were left out, for '
        f'example "{example[:60]}".'
        for column, (count, example) in unreadable.items()
    ]
    return export
