"""Board game CSV parsing and selection (INGESTION §6)."""

from __future__ import annotations

import csv
import heapq
from collections import defaultdict
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

FIRST_SINGLE_YEAR = 1990
MAX_LISTED_REJECTIONS = 20
MAX_INT32 = 2**31 - 1
_EMPTY = frozenset({"", "none", "null", "n/a", "nan"})

type GameRow = dict[str, Any]


class InvalidBoardGameCsvError(ValueError):
    """The file can't be used at all; nothing was changed."""


@dataclass(slots=True)
class ParsedCsv:
    """Games to write, plus the numbers for the report."""

    games: list[GameRow] = field(default_factory=list)
    left_out: int = 0
    expansions: int = 0
    rejected: int = 0
    rejections: list[str] = field(default_factory=list)

    def reject(self, line: int, reason: str) -> None:
        self.rejected += 1
        if len(self.rejections) < MAX_LISTED_REJECTIONS:
            self.rejections.append(f"Line {line}: {reason}")


def _text(value: str) -> str | None:
    # Postgres can't store NUL characters
    cleaned = value.replace("\x00", "").strip()
    return None if cleaned.lower() in _EMPTY else cleaned


def _number(value: str, digits: str, *, allow_negative: bool = False) -> Decimal | None:
    """Parse a number rounded to `digits`; empty and non-positive values are unknown."""
    text = _text(value)
    if text is None:
        return None
    try:
        number = Decimal(text)
        if not number.is_finite() or abs(number) > MAX_INT32:
            return None
        number = number.quantize(Decimal(digits))
    except InvalidOperation:
        return None
    return number if number > 0 or (allow_negative and number != 0) else None


def _integer(value: str) -> int | None:
    number = _number(value, "1")
    return None if number is None else int(number)


def _year(value: str) -> int | None:
    # Ancient games have negative years on BGG (Go: -2200)
    number = _number(value, "1", allow_negative=True)
    return int(number) if number is not None and -5000 <= number <= 2100 else None


def _score(value: str) -> Decimal | None:
    number = _number(value.replace(",", "."), "0.001")
    return number if number is not None and number <= 10 else None


def _weight(value: str) -> Decimal | None:
    number = _number(value.replace(",", "."), "0.01")
    return number if number is not None and number <= 5 else None


def _names(value: str) -> list[str] | None:
    names = [name for part in value.split(";") if (name := _text(part))]
    return names or None


def _url(value: str) -> str | None:
    text = _text(value)
    return text if text and text.startswith(("https://", "http://")) else None


#: Stored column -> (accepted CSV headers, converter). The first header is the own layout.
COLUMNS: dict[str, tuple[tuple[str, ...], Callable[[str], Any]]] = {
    "bgg_id": (("id", "bgg_id"), _integer),
    "title": (("name", "title"), _text),
    "release_year": (("year_published", "yearpublished"), _year),
    "alternate_names": (("alternate_names",), _text),
    "geek_rating": (("geek_rating", "bayesaverage"), _score),
    "average_rating": (("average_rating", "average"), _score),
    "users_rated": (("users_rated", "usersrated"), _integer),
    "overall_rank": (("overall_rank", "rank"), _integer),
    "min_players": (("min_players",), _integer),
    "max_players": (("max_players",), _integer),
    "best_players": (("best_players",), _text),
    "min_playtime": (("min_playtime",), _integer),
    "max_playtime": (("max_playtime",), _integer),
    "min_age": (("min_age",), _integer),
    "weight": (("weight",), _weight),
    "designers": (("designers",), _names),
    "categories": (("categories",), _names),
    "mechanics": (("mechanics",), _names),
    "short_description": (("short_description",), _text),
    "description": (("description",), _text),
    "image_url": (("image_url",), _url),
}
REQUIRED = ("bgg_id", "title", "release_year")


def _is_expansion(row: dict[str, str]) -> bool:
    if (row.get("is_expansion") or "").strip().lower() in {"1", "true"}:
        return True
    return (_text(row.get("subtype") or "") or "boardgame") != "boardgame"


def _resolve_headers(headers: Collection[str]) -> dict[str, str]:
    resolved = {
        column: header
        for column, (names, _) in COLUMNS.items()
        if (header := next((name for name in names if name in headers), None))
    }
    missing = [COLUMNS[column][0][0] for column in REQUIRED if column not in resolved]
    if missing:
        raise InvalidBoardGameCsvError(f"Missing columns: {', '.join(missing)}.")
    return resolved


def parse_boardgame_csv(path: Path, known_ids: Collection[int], per_year: int) -> ParsedCsv:
    """Read a CSV and return the best `per_year` games of each year plus all known ones.

    Known games count towards `per_year`, so loading the same file again adds nothing. Only
    the selected rows are kept in memory, so BGG's full rankings file is fine.
    """
    result = ParsedCsv()
    known: dict[int, GameRow] = {}
    seen: set[int] = set()
    # Year group -> heap with the weakest selected game first
    best: dict[int, list[tuple[Decimal, int, int, GameRow]]] = defaultdict(list)

    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            # Excel writes semicolons in countries with a decimal comma
            header = file.readline()
            file.seek(0)
            delimiter = max(",;\t", key=header.count)
            reader = csv.DictReader(file, delimiter=delimiter)
            reader.fieldnames = [(name or "").strip().lower() for name in reader.fieldnames or []]
            headers = _resolve_headers(reader.fieldnames)
            for raw in reader:
                line = reader.line_num
                if _is_expansion(raw):
                    result.expansions += 1
                    continue
                game = {
                    column: COLUMNS[column][1](raw.get(header) or "")
                    for column, header in headers.items()
                }
                problem = next((COLUMNS[c][0][0] for c in REQUIRED if game[c] is None), None)
                if problem:
                    result.reject(line, f"{game['title'] or 'no title'}: no valid {problem}")
                    continue
                bgg_id = game["bgg_id"]
                if bgg_id in seen:
                    result.reject(line, f"{game['title']}: ID {bgg_id} appears twice")
                    continue
                seen.add(bgg_id)
                if bgg_id in known_ids:
                    known[bgg_id] = game
                group = max(game["release_year"], FIRST_SINGLE_YEAR - 1)
                rank = (
                    game.get("geek_rating") or Decimal(0),
                    game.get("users_rated") or 0,
                    -bgg_id,
                    game,
                )
                if len(best[group]) < per_year:
                    heapq.heappush(best[group], rank)
                else:
                    dropped = heapq.heappushpop(best[group], rank)
                    result.left_out += dropped[3]["bgg_id"] not in known_ids
    except UnicodeDecodeError as exc:
        raise InvalidBoardGameCsvError(
            "Not a UTF-8 file. In Excel, save it as \"CSV UTF-8\"."
        ) from exc
    except csv.Error as exc:
        raise InvalidBoardGameCsvError(f"Not a readable CSV file: {exc}.") from exc

    selected = {entry[3]["bgg_id"]: entry[3] for heap in best.values() for entry in heap}
    result.games = list((known | selected).values())
    if not result.games:
        raise InvalidBoardGameCsvError(
            "No usable games in the file. " + " ".join(result.rejections[:3])
        )
    return result
