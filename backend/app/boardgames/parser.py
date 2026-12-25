"""Board game CSV parsing (INGESTION §6)."""

from __future__ import annotations

import csv
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from app.boardgames.subdomains import Subdomain, parse_subdomain
from app.core.csv_files import open_csv_reader

MAX_LISTED_REJECTIONS = 20
MAX_INT32 = 2**31 - 1
_EMPTY = frozenset({"", "none", "null", "n/a", "nan"})

type GameRow = dict[str, Any]


class InvalidBoardGameCsvError(ValueError):
    """The file can't be used at all; nothing was changed."""


@dataclass(slots=True)
class CsvReport:
    """What was skipped while reading a file."""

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


def _subdomain_ranks(row: dict[str, str]) -> dict[Subdomain, int]:
    """Read the ranks per subdomain: one column each on BGG, one text in the own layout."""
    ranks: dict[Subdomain, int] = {}
    # "Strategy Game Rank: 12; Family Game Rank: 40"
    for part in (row.get("sub_ranks") or "").split(";"):
        name, _, value = part.rpartition(":")
        if (subdomain := parse_subdomain(name)) and (rank := _integer(value.strip(" #"))):
            ranks[subdomain] = rank
    for header, value in row.items():
        # Cells beyond the header line are stored under None
        if not header or not header.endswith("_rank"):
            continue
        if (subdomain := parse_subdomain(header)) and (rank := _integer(value or "")):
            ranks[subdomain] = rank
    return ranks


def _read_game(row: dict[str, str], headers: dict[str, str]) -> GameRow:
    game: GameRow = {
        column: COLUMNS[column][1](row.get(header) or "") for column, header in headers.items()
    }
    ranks = _subdomain_ranks(row)
    named = {parse_subdomain(name) for name in (row.get("subdomains") or "").split(";")}
    # A game is ranked in every subdomain it belongs to
    game["subdomains"] = sorted((named - {None}) | set(ranks)) or None
    game["subdomain_ranks"] = ranks or None
    return game


def read_boardgame_csv(path: Path, report: CsvReport, batch_size: int) -> Iterator[list[GameRow]]:
    """Yield the games of a CSV in batches, so that a file of any length needs little memory.

    Raises InvalidBoardGameCsvError when the file can't be used, also after the first batches.
    """
    batch: list[GameRow] = []
    seen: set[int] = set()
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = open_csv_reader(file)
            reader.fieldnames = [(name or "").strip().lower() for name in reader.fieldnames or []]
            headers = _resolve_headers(reader.fieldnames)
            for row in reader:
                if _is_expansion(row):
                    report.expansions += 1
                    continue
                game = _read_game(row, headers)
                bgg_id = game["bgg_id"]
                problem = next((COLUMNS[c][0][0] for c in REQUIRED if game[c] is None), None)
                if problem:
                    report.reject(
                        reader.line_num, f"{game['title'] or 'no title'}: no valid {problem}"
                    )
                elif bgg_id in seen:
                    report.reject(
                        reader.line_num, f"{game['title']}: ID {bgg_id} appears twice"
                    )
                else:
                    seen.add(bgg_id)
                    batch.append(game)
                    if len(batch) == batch_size:
                        yield batch
                        batch = []
    except UnicodeDecodeError as exc:
        raise InvalidBoardGameCsvError(
            "Not a UTF-8 file. In Excel, save it as \"CSV UTF-8\"."
        ) from exc
    except csv.Error as exc:
        raise InvalidBoardGameCsvError(f"Not a readable CSV file: {exc}.") from exc

    if not seen:
        raise InvalidBoardGameCsvError(
            "No usable games in the file. " + " ".join(report.rejections[:3])
        )
    if batch:
        yield batch
