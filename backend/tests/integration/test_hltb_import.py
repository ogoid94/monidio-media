"""HowLongToBeat imports: IGDB matching and saving (I-11)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.models import Media
from app.core.upstream import UpstreamError
from app.games.client import IgdbClient
from app.imports.job import run_import_file_job
from app.imports.models import ImportRun
from app.tracking.models import LibraryEntry, Rating, WatchEvent
from app.users.models import User

pytestmark = [pytest.mark.docker, pytest.mark.usefixtures("clean_provider_caches")]

PC, SWITCH = "PC (Microsoft Windows)", "Nintendo Switch"


def game(
    igdb_id: int, name: str, released: int, *platforms: str, **extra: int
) -> dict[str, Any]:
    return extra | {
        "id": igdb_id,
        "name": name,
        "first_release_date": released,
        "platforms": [{"id": i, "name": platform} for i, platform in enumerate(platforms)],
    }


GAMES = [
    game(1, "Hades", 1600300800, PC, SWITCH),
    game(2, "Hades II", 1758758400, PC),
    game(3, "DOOM", 755568000, PC),
    game(4, "Doom", 1463097600, PC, SWITCH),
    game(5, "Pokémon™ Snap", 922579200, "Nintendo 64"),
    game(6, "Inside", 1467158400, PC),
    game(7, "Next Game", 4_000_000_000, PC),
    game(8, "Prey", 1493942400, PC),
    game(9, "Prey", 1152576000, PC),
    game(10, "Hades: Gold Edition", 1610000000, PC, version_parent=1),
    game(11, "Hades: Gold Edition", 1620000000, PC, version_parent=1),
    game(12, "Hades Collection", 1758758400, PC, game_type=3),
    game(13, "Doom: Lost Edition", 1463097600, PC, version_parent=999),
    # The game itself is preferred to an edition with its name
    game(14, "Inside", 1467158400, PC, version_parent=1),
    game(15, "Control", 1566864000, PC, total_rating_count=900),
    game(16, "Control", 946684800, SWITCH, total_rating_count=90),
    game(17, "Control", 978307200),
    game(18, "Limbo", 1279670400, PC, total_rating_count=899),
    game(19, "Limbo", 978307200, PC, total_rating_count=90),
]


class Igdb:
    """Answers searches and prefix filters from GAMES."""

    def __init__(self) -> None:
        self.queries: list[str] = []
        self.is_down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "id.twitch.tv":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 5_000_000})
        if self.is_down:
            return httpx.Response(503)
        body = request.content.decode()
        self.queries.append(body)
        if match := re.search(r"where id = \((\d+)\)", body):
            return httpx.Response(200, json=[g for g in GAMES if g["id"] == int(match[1])])
        is_special = "version_parent != null | game_type = 3" in body
        games = [g for g in GAMES if is_special == bool(g.keys() & {"version_parent", "game_type"})]
        if match := re.search(r'search "([^"]*)"', body):
            # Like a search that ranks other games higher
            found = [g for g in games if match[1].lower() in g["name"].lower() and g["id"] != 6]
            return httpx.Response(200, json=found)
        prefix = re.search(r'name ~ "([^"]*)"\*', body)
        assert prefix
        return httpx.Response(
            200, json=[g for g in games if g["name"].lower().startswith(prefix[1].lower())]
        )


class Importer:
    def __init__(
        self, factory: async_sessionmaker[AsyncSession], user: uuid.UUID, folder: Path
    ) -> None:
        self.factory = factory
        self.user_id = user
        self.file = folder / "upload"
        self.igdb = Igdb()
        self.client = IgdbClient(
            client_id="id", client_secret="secret", interval=0, backoff_seconds=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(self.igdb)),
        )

    async def run(self, *rows: str) -> ImportRun:
        """Import rows of Title,Platform,Playing,Backlog,Completed,Retired,... as a job."""
        header = (
            "Title,Platform,Playing,Backlog,Completed,Retired,Progress,Review,General Notes,"
            "Completion Date,Updated"
        )
        self.file.write_text("\n".join([header, *rows]))
        run = ImportRun(
            id=uuid.uuid4(), user_id=self.user_id, source="hltb", file_name="x.csv", status="queued"
        )
        async with self.factory() as session:
            session.add(run)
            await session.commit()
        payload = {
            "import_run_id": str(run.id), "user_id": str(self.user_id), "source": "hltb",
            "stored_path": str(self.file), "file_name": "x.csv",
        }
        try:
            await run_import_file_job(
                uuid.uuid4(), payload, session_factory=self.factory, igdb_client=self.client
            )
        finally:
            assert not self.file.exists()
            async with self.factory() as session:
                self.last = (
                    await session.scalars(select(ImportRun).where(ImportRun.id == run.id))
                ).one()
        return self.last

    async def entries(self) -> dict[str, LibraryEntry]:
        async with self.factory() as session:
            rows = await session.execute(
                select(Media.title, LibraryEntry).join(Media, Media.id == LibraryEntry.media_id)
            )
            return {title: entry for title, entry in rows}

    async def finishes(self) -> list[tuple[str, str | None, str]]:
        async with self.factory() as session:
            rows = await session.execute(
                select(Media.title, WatchEvent.watched_at, WatchEvent.source)
                .join(Media, Media.id == WatchEvent.media_id)
                .order_by(Media.title, WatchEvent.watched_at)
            )
            return [
                (title, date and date.astimezone(UTC).date().isoformat(), source)
                for title, date, source in rows
            ]


@pytest.fixture
def importer(
    session_factory: async_sessionmaker[AsyncSession], sample_user: User, tmp_path: Path
) -> Importer:
    return Importer(session_factory, sample_user.id, tmp_path)


async def test_games_are_saved_with_their_details(importer: Importer) -> None:
    rows = [
        "Hades,PC,,,X,,40:15:00,90,Escaped,2024-05-01,2024-05-02 18:00:00",
        "Hades II,PC,X,,,,3:00:00,0,,,",
        "Pokémon Snap,Nintendo 64,,,,X,--,,,,",
        "Inside,PC,,X,,,,,,,",
        "Next Game,PC,X,,X,,5:00:00,80,,2024-05-01,",
    ]
    run = await importer.run(*rows)
    assert run.status == "done"
    assert (run.counts["unmatched"], run.counts["ambiguous"]) == (0, 0)
    # 5 games, 1 playthrough and 1 rating
    assert (run.counts["imported"], run.counts["updated"]) == (7, 0)
    entries = await importer.entries()
    assert {title: (e.status, e.is_followed) for title, e in entries.items()} == {
        "Hades": ("completed", False),
        "Hades II": ("watching", False),
        "Pokémon™ Snap": ("dropped", False),
        "Inside": ("plan_to_watch", False),
        # Not out yet: only planned, and followed for the calendar (S-13)
        "Next Game": ("plan_to_watch", True),
    }
    hades = entries["Hades"]
    assert (float(hades.hours_played or 0), hades.platform, hades.notes) == (40.3, PC, "Escaped")
    assert entries["Next Game"].hours_played is None
    assert await importer.finishes() == [("Hades", "2024-05-01", "hltb")]
    async with importer.factory() as session:
        assert (await session.scalars(select(Rating.rating))).all() == [9]

    again = await importer.run(*rows)
    assert (again.counts["imported"], again.counts["updated"]) == (0, 0)
    assert await importer.finishes() == [("Hades", "2024-05-01", "hltb")]


async def test_unclear_titles_are_reported(importer: Importer) -> None:
    run = await importer.run(
        "Doom,PC,,X,,,,,,,",  # 1993 or 2016
        "Doom,Nintendo Switch,X,,,,,,,,",  # only the newer one is on Switch
        "Prey (2017),PC,X,,,,,,,,",
        "Prey (2001),PC,X,,,,,,,,",
        "Unknown Game,PC,X,,,,,,,,",
        "Hades,PC,,,,,,,,,",  # only on a custom list
        '""",PC,X,,,,,,,,',
    )
    assert [(e["title"], e["reason"]) for e in run.report["ambiguous"]] == [
        ("Doom", "2 games have this title (1993, 2016)")
    ]
    assert [e["title"] for e in run.report["unmatched"]] == [
        "Prey (2001)", "Unknown Game", "Hades", '",PC,X,,,,,,,,',
    ]
    async with importer.factory() as session:
        media = await session.scalars(
            select(Media.igdb_id).join(LibraryEntry, LibraryEntry.media_id == Media.id)
        )
        assert sorted(media) == [4, 8]


async def test_best_known_game_of_a_shared_title(importer: Importer) -> None:
    """Backlog rows have no platform. Only a clear difference in ratings decides."""
    run = await importer.run("Control,,,X,,,,,,,", "Limbo,,,X,,,,,,,")
    assert run.report["warnings"] == [
        '3 games are called "Control". The best known one, from 2019, was used.'
    ]
    assert [e["title"] for e in run.report["ambiguous"]] == ["Limbo"]

    # A platform still comes first
    run = await importer.run("Control,Nintendo Switch,X,,,,,,,,")
    assert run.report["warnings"] == []
    async with importer.factory() as session:
        saved = await session.execute(
            select(Media.igdb_id, LibraryEntry.status)
            .join(LibraryEntry, LibraryEntry.media_id == Media.id)
            .order_by(Media.igdb_id)
        )
        assert [tuple(row) for row in saved] == [(15, "plan_to_watch"), (16, "watching")]


async def test_editions_and_collections(importer: Importer) -> None:
    run = await importer.run(
        # Saved as the game they belong to
        "Hades - Gold Edition,PC,,,X,,20:00:00,,,,",
        "Hades Collection,PC,,X,,,,,,,",
        "Doom: Lost Edition,PC,X,,,,,,,,",
    )
    assert [e["title"] for e in run.report["unmatched"]] == ["Doom: Lost Edition"]
    entries = await importer.entries()
    assert {title: entry.status for title, entry in entries.items()} == {
        "Hades": "completed", "Hades Collection": "plan_to_watch",
    }
    assert await importer.finishes() == [("Hades", None, "hltb")]


async def test_same_game_on_two_platforms(importer: Importer) -> None:
    rows = [
        "Hades,Nintendo Switch,,,X,,20:00:00,,,2023-01-01,",
        "Hades,PC,X,,X,,8:00:00,,,,",
    ]
    await importer.run(*rows)
    entry = (await importer.entries())["Hades"]
    assert (entry.status, float(entry.hours_played or 0), entry.platform) == ("watching", 8, PC)
    finishes = [("Hades", "2023-01-01", "hltb"), ("Hades", None, "hltb")]
    assert await importer.finishes() == finishes
    await importer.run(*rows)
    assert await importer.finishes() == finishes


async def test_changes_in_the_app_and_in_the_file(importer: Importer) -> None:
    await importer.run("Hades,PC,X,,,,10:00:00,,,,2024-05-02 09:00:00")
    # Changed before the first upload, but nothing changed in the app since then
    changed = "Hades,PC,,,X,,12:00:00,70,,2024-05-02,2024-05-02 09:30:00"
    await importer.run(changed)
    entry = (await importer.entries())["Hades"]
    assert (entry.status, float(entry.hours_played or 0)) == ("completed", 12)

    async with importer.factory() as session:
        now = entry.updated_at.replace(year=entry.updated_at.year + 1)
        await session.execute(
            update(LibraryEntry).values(
                status="dropped", hours_played=30, status_updated_at=now, updated_at=now
            )
        )
        await session.commit()
    await importer.run(changed)
    entry = (await importer.entries())["Hades"]
    assert (entry.status, float(entry.hours_played or 0)) == ("dropped", 30)


async def test_playthrough_logged_in_the_app_is_not_added_again(importer: Importer) -> None:
    await importer.run("Hades,PC,X,,,,,,,,")
    async with importer.factory() as session:
        media_id = (await session.scalars(select(LibraryEntry.media_id))).one()
        session.add(WatchEvent(user_id=importer.user_id, media_id=media_id, source="app"))
        await session.commit()
    await importer.run("Hades,PC,,,X,,,,,2024-05-01,")
    assert await importer.finishes() == [("Hades", None, "app")]


async def test_failures_change_nothing(importer: Importer) -> None:
    importer.igdb.is_down = True
    with pytest.raises(UpstreamError):
        await importer.run("Hades,PC,X,,,,,,,,")
    assert importer.last.status == "failed"
    assert "IGDB" in importer.last.report["error"]
    assert await importer.entries() == {}


async def test_upload_checks_the_file_type(
    async_client: httpx.AsyncClient, user_headers: dict[str, str]
) -> None:
    async def upload(name: str) -> httpx.Response:
        files = {"file": (name, b"Title,Playing\nHades,X\n")}
        return await async_client.post("/api/v1/imports/hltb", headers=user_headers, files=files)

    assert (await upload("games.csv")).status_code == 201
    assert (await upload("games.xlsx")).status_code == 400
