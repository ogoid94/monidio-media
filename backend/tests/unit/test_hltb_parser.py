"""HowLongToBeat CSV parser (I-11)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.uploads import InvalidUploadArchiveError
from app.imports.hltb import ParsedHltbExport, parse_hltb_csv


def parse(tmp_path: Path, text: str, encoding: str = "utf-8") -> ParsedHltbExport:
    file = tmp_path / "export.csv"
    file.write_bytes(text.encode(encoding))
    return parse_hltb_csv(file)


def test_reads_lists_times_dates_and_reviews(tmp_path: Path) -> None:
    export = parse(
        tmp_path,
        "Title,Platform,Playing,Backlog,Replay,Completed,Retired,Main Story,Main + Extras,"
        "Completionist,General Notes,Review,Review Notes,Updated,Completion Date\n"
        'Hades,PC,,,,X,,21h 30m 0s,,40:15:00,"Escaped, twice",90%,Superb,2024-05-02,2024-05-01\n'
        "Celeste,Nintendo Switch,X,X,,,,,,,,,,,\n"
        "Doom,PC,,,,,X,45m,,,,5%,,,\n"
        "Portal,PC,,,X,,,,,,,0%,,,0000-00-00\n"
        ",PC,X,,,,,,,,,,,,\n",
    )
    assert export.warnings == []
    hades, celeste, doom, portal = export.games
    assert (hades.title, hades.platform, hades.status, hades.is_completed) == (
        "Hades", "PC", "completed", True,
    )
    assert (hades.hours, hades.rating) == (Decimal("40.3"), 9)
    assert hades.notes == "Escaped, twice\n\nSuperb"
    # Dates are stored as 12:00 in the user's timezone
    assert hades.completed_on == datetime(2024, 5, 1, 10, tzinfo=UTC)
    assert (celeste.status, celeste.is_completed, celeste.hours) == ("watching", False, None)
    assert (doom.status, doom.hours, doom.rating) == ("dropped", Decimal("0.8"), 1)
    assert (portal.status, portal.rating, portal.completed_on) == (None, None, None)


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_other_separators_and_excel_bom(tmp_path: Path, delimiter: str) -> None:
    rows = [["TITLE", "Back-log"], ["Pokémon", "yes"]]
    text = "\r\n".join(delimiter.join(row) for row in rows)
    export = parse(tmp_path, text, "utf-8-sig")
    assert [(game.title, game.status) for game in export.games] == [("Pokémon", "plan_to_watch")]


def test_review_scale_depends_on_the_whole_file(tmp_path: Path) -> None:
    out_of_ten = parse(tmp_path, "Title,Completed,Review\nA,X,7.5\nB,X,10\n")
    assert [game.rating for game in out_of_ten.games] == [8, 10]
    out_of_hundred = parse(tmp_path, "Title,Completed,Review\nA,X,75\nB,X,10\n")
    assert [game.rating for game in out_of_hundred.games] == [8, 1]


def test_unreadable_values_are_left_out_with_a_warning(tmp_path: Path) -> None:
    export = parse(
        tmp_path,
        "Title,Completed,Completion Date,Main Story,Review\n"
        "A,X,03/04/2024,12:30,great\nB,X,04/04/2024,--,-\n",
    )
    assert [(g.completed_on, g.hours, g.rating) for g in export.games] == [(None, None, None)] * 2
    assert len(export.warnings) == 3
    dates = next(warning for warning in export.warnings if "Completion Date" in warning)
    assert dates.startswith("2 value(s)") and "03/04/2024" in dates


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("Name,Hours\nHades,3\n", "Columns found: Name, Hours."),
        ("Playing,Completed\nX,\n", "Columns found: Playing, Completed."),
        ("", "Columns found: none."),
        ("Title,Completed\n", "No games in the file."),
        ("Title,Completed\n" + "A,X\n" * 5001, "More than 5000 games"),
    ],
)
def test_unknown_files_are_refused(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(InvalidUploadArchiveError, match=message):
        parse(tmp_path, text)


def test_file_that_is_not_text_is_refused(tmp_path: Path) -> None:
    with pytest.raises(InvalidUploadArchiveError, match="UTF-8"):
        parse(tmp_path, "Title,Completed\nPokémon,X\n", "latin-1")
