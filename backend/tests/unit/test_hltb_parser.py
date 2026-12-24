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


#: The header of a real export (December 2026)
HEADER = (
    '"Title","Platform","Playing","Backlog","Replay","Custom Tab","Custom-2","Custom-3",'
    '"Completed","Retired","Retired Notes","Start Date","Completion Date","Playthrough",'
    '"Progress","Main Story","Main Story Notes","Main + Sides","Main + Sides Notes",'
    '"Completionist","Completionist Notes","Speed Any%","Speed Any% Notes","Speed 100%",'
    '"Speed 100% Notes","Co-Op","Multi-Player","General Notes","Storefront","Review",'
    '"Review Notes","Added","Updated"'
)


def row(**cells: str) -> str:
    """Write a row like the site does; `Main_Sides` stands for "Main + Sides"."""
    names = [name.strip('"') for name in HEADER.split(",")]
    times = ("Progress", "Main Story", "Main + Sides", "Completionist", "Speed Any%",
             "Speed 100%", "Co-Op", "Multi-Player")  # fmt: skip
    values = dict.fromkeys(names, "") | dict.fromkeys(times, "--") | {"Review": "0"}
    values |= {"Added": "2024-05-01 10:00:00", "Updated": "2024-05-01 10:00:00"}
    for key, value in cells.items():
        name = {"Main_Sides": "Main + Sides", "Co_Op": "Co-Op", "Multi_Player": "Multi-Player",
                "Speed_Any": "Speed Any%"}.get(key, key.replace("_", " "))  # fmt: skip
        assert name in values
        values[name] = value
    return ",".join(f'"{value}"' for value in values.values())


def test_reads_a_real_export(tmp_path: Path) -> None:
    rows = [
        row(
            Title="Hades", Platform="PC", Completed="X", Completion_Date="2024-05-01",
            Playthrough="First-Play", Progress="21:30:00", Main_Sides="40:15:00", Review="75",
            General_Notes="Escaped, twice", Review_Notes="Superb", Storefront="Steam",
            Updated="2024-05-02 23:10:05",
        ),
        row(Title="Celeste", Playing="X", Backlog="X"),
        row(Title="Doom", Retired="X", Retired_Notes="Enough", Main_Story="0:45:00", Review="5"),
        row(Title="Portal", Replay="X"),
        row(Title="It Takes Two", Completed="X", Co_Op="14:00:00", Speed_Any="99:00:00"),
        row(Title="Rocket League", Playing="X", Multi_Player="120:00:00", Review="100"),
        row(Title="", Playing="X"),
    ]
    export = parse(tmp_path, "\n".join([HEADER, *rows]) + "\n")
    assert export.warnings == []
    hades, celeste, doom, portal, takes_two, league = export.games
    assert (hades.title, hades.platform, hades.status, hades.is_completed) == (
        "Hades", "PC", "completed", True,
    )
    assert (hades.hours, hades.rating) == (Decimal("40.3"), 8)
    assert hades.notes == "Escaped, twice\n\nSuperb"
    # Dates are stored as 12:00 in the user's timezone
    assert hades.completed_on == datetime(2024, 5, 1, 10, tzinfo=UTC)
    assert hades.updated_at == datetime(2024, 5, 2, 23, 10, 5, tzinfo=UTC)
    assert (celeste.status, celeste.is_completed, celeste.hours) == ("watching", False, None)
    assert (celeste.platform, celeste.rating, celeste.notes) == (None, None, None)
    assert (doom.status, doom.hours, doom.rating, doom.notes) == (
        "dropped", Decimal("0.8"), 1, "Enough",
    )
    assert (portal.status, portal.completed_on) == (None, None)
    assert (takes_two.hours, league.hours, league.rating) == (14, 120, 10)


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_other_separators_and_excel_bom(tmp_path: Path, delimiter: str) -> None:
    rows = [["TITLE", "Back-log"], ["Pokémon", "yes"]]
    text = "\r\n".join(delimiter.join(row) for row in rows)
    export = parse(tmp_path, text, "utf-8-sig")
    assert [(game.title, game.status) for game in export.games] == [("Pokémon", "plan_to_watch")]


def test_unreadable_values_are_left_out_with_a_warning(tmp_path: Path) -> None:
    export = parse(
        tmp_path,
        "Title,Completed,Completion Date,Main Story,Review,Updated\n"
        "A,X,03/04/2024,12:30,NaN,yesterday\n"
        f"B,X,04/04/2024,{'9' * 40}:00:00,101,2024-13-01 10:00:00\n",
    )
    assert [(g.completed_on, g.hours, g.rating, g.updated_at) for g in export.games] == [
        (None, None, None, None)
    ] * 2
    assert len(export.warnings) == 4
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
