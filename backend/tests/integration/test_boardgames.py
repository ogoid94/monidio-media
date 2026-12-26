"""Board game CSV import, browse and manual add (S-8 to S-10)."""

from __future__ import annotations

import csv
import io
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.boardgames import job as boardgame_job
from app.boardgames.job import run_boardgame_import
from app.boardgames.models import BoardGame
from app.boardgames.parser import CsvReport, InvalidBoardGameCsvError, read_boardgame_csv
from app.boardgames.subdomains import NAMES, parse_subdomain
from app.catalog.models import Media
from app.core.config import get_settings
from app.core.jobs import Job
from app.core.pagination import encode_cursor
from app.ingestion.models import IngestionRun

pytestmark = pytest.mark.docker

SessionMaker = async_sessionmaker[AsyncSession]


def make_csv(rows: list[dict[str, Any]], header: list[str] | None = None) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, header or list(dict.fromkeys(k for row in rows for k in row)))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def own_row(bgg_id: int, year: int = 2024, geek: float | str = 7, **extra: Any) -> dict[str, Any]:
    return {
        "id": bgg_id,
        "subtype": "boardgame",
        "name": f"Game {bgg_id}",
        "year_published": year,
        "geek_rating": geek,
        "users_rated": 100,
        **extra,
    }


FULL = own_row(
    1,
    name="Full Game",
    alternate_names="Volles Spiel; Jeu complet",
    average_rating="8.12345",
    overall_rank=12,
    weight="2.51",
    min_players=1,
    max_players=4,
    best_players="3",
    min_playtime=60,
    max_playtime=90,
    min_age=12,
    designers="Ann A; Bob B",
    categories="Animals",
    mechanics="Drafting; Hand Management",
    subdomains="Strategy Games; Children's Games; Something New",
    sub_ranks="Strategy Game Rank: 7; Children's Game Rank: Not Ranked",
    description="Long text",
    image_url="https://example.com/1.jpg",
)


async def load(maker: SessionMaker, tmp_path: Path, text: str | bytes) -> dict[str, int]:
    path = tmp_path / f"{uuid.uuid4()}.csv"
    path.write_bytes(text.encode() if isinstance(text, str) else text)
    try:
        return await run_boardgame_import(
            uuid.uuid4(),
            {"stored_path": str(path)},
            session_factory=maker,
        )
    finally:
        assert not path.exists()


async def games(maker: SessionMaker) -> dict[int, BoardGame]:
    async with maker() as session:
        return {g.bgg_id: g for g in await session.scalars(select(BoardGame))}


async def last_run(maker: SessionMaker) -> IngestionRun:
    async with maker() as session:
        run = await session.scalar(
            select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(1)
        )
    assert run is not None
    return run


async def test_import_stores_all_fields(session_factory: SessionMaker, tmp_path: Path) -> None:
    counts = await load(session_factory, tmp_path, "\ufeff" + make_csv([FULL]))
    assert counts == {"added": 1, "updated": 0, "expansions_skipped": 0, "rejected": 0}
    game = (await games(session_factory))[1]
    assert (game.title, game.release_year, game.overall_rank) == ("Full Game", 2024, 12)
    assert (float(game.average_rating or 0), float(game.weight or 0)) == (8.12, 2.51)
    assert (game.min_players, game.max_players, game.best_players) == (1, 4, "3")
    assert game.designers == ["Ann A", "Bob B"]
    assert game.mechanics == ["Drafting", "Hand Management"]
    assert game.subdomains == ["childrens", "strategy"]
    assert game.subdomain_ranks == {"strategy": 7}
    async with session_factory() as session:
        media = await session.get(Media, game.media_id)
    assert media is not None
    assert (media.kind, media.title, media.external_id) == ("boardgame", "Full Game", "1")


async def test_same_file_twice_changes_nothing(
    session_factory: SessionMaker, tmp_path: Path
) -> None:
    text = make_csv([own_row(i, geek=i / 10) for i in range(1, 8)])
    assert (await load(session_factory, tmp_path, text))["added"] == 7
    before = await games(session_factory)
    second = await load(session_factory, tmp_path, text)
    assert (second["added"], second["updated"]) == (0, 7)
    after = await games(session_factory)
    assert {k: v.media_id for k, v in after.items()} == {k: v.media_id for k, v in before.items()}


async def test_empty_cells_never_erase(session_factory: SessionMaker, tmp_path: Path) -> None:
    await load(session_factory, tmp_path, make_csv([FULL]))
    empty = {key: "" for key in FULL} | {"id": 1, "name": "Full Game", "year_published": 2024}
    await load(session_factory, tmp_path, make_csv([empty | {"weight": "N/A", "min_age": 0}]))
    game = (await games(session_factory))[1]
    assert (game.overall_rank, game.min_age, float(game.weight or 0)) == (12, 12, 2.51)
    assert game.designers == ["Ann A", "Bob B"]
    assert game.description == "Long text"
    assert game.image_url == "https://example.com/1.jpg"
    assert (game.subdomains, game.subdomain_ranks) == (["childrens", "strategy"], {"strategy": 7})


async def test_file_saved_by_excel(session_factory: SessionMaker, tmp_path: Path) -> None:
    """Excel adds a BOM and, depending on the country, writes semicolons and decimal commas."""
    text = make_csv([{**FULL, "geek_rating": "7,512", "weight": "2,51"}])
    rows = list(csv.reader(io.StringIO(text)))
    out = io.StringIO()
    csv.writer(out, delimiter=";").writerows(rows)
    counts = await load(session_factory, tmp_path, b"\xef\xbb\xbf" + out.getvalue().encode())
    assert (counts["added"], counts["rejected"]) == (1, 0)
    game = (await games(session_factory))[1]
    assert (float(game.geek_rating or 0), float(game.weight or 0)) == (7.512, 2.51)
    assert game.designers == ["Ann A", "Bob B"]


async def test_bgg_rankings_file_updates_the_rank(
    session_factory: SessionMaker, tmp_path: Path
) -> None:
    await load(session_factory, tmp_path, make_csv([FULL]))
    rankings = [
        {"id": 1, "name": "Full Game", "yearpublished": 2024, "rank": 3, "bayesaverage": "8.4",
         "average": "8.6", "usersrated": 5000, "is_expansion": 0, "strategygames_rank": 2,
         "wargames_rank": 9, "cgs_rank": "", "abstracts_rank": 0},
        {"id": 2, "name": "An Expansion", "yearpublished": 2024, "rank": 0, "bayesaverage": "8",
         "average": "8", "usersrated": 900, "is_expansion": 1},
        {"id": 3, "name": "Go", "yearpublished": -2200, "rank": 200, "bayesaverage": "7.4",
         "average": "7.6", "usersrated": 9000, "is_expansion": 0},
    ]
    counts = await load(session_factory, tmp_path, make_csv(rankings))
    assert (counts["added"], counts["updated"], counts["expansions_skipped"]) == (1, 1, 1)
    stored = await games(session_factory)
    assert (stored[1].overall_rank, stored[1].users_rated) == (3, 5000)
    assert stored[1].max_players == 4
    assert stored[1].subdomains == ["strategy", "wargames"]
    assert stored[1].subdomain_ranks == {"strategy": 2, "wargames": 9}
    assert (stored[3].subdomains, stored[3].subdomain_ranks) == ([], None)
    assert stored[3].release_year == -2200


async def test_every_game_of_the_file_is_imported(
    session_factory: SessionMaker, tmp_path: Path
) -> None:
    """More games of one year than a batch holds, with and without a rating."""
    count = boardgame_job.BATCH_SIZE + 20
    rows = [own_row(i, 2020, "" if i % 2 else 6) for i in range(1, count + 1)]
    counts = await load(session_factory, tmp_path, make_csv(rows))
    assert (counts["added"], counts["rejected"]) == (count, 0)
    assert len(await games(session_factory)) == count


async def test_file_that_breaks_in_the_middle_changes_nothing(
    session_factory: SessionMaker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(boardgame_job, "BATCH_SIZE", 10)
    good = make_csv([own_row(i) for i in range(1, 2001)]).encode()
    with pytest.raises(InvalidBoardGameCsvError, match="UTF-8"):
        await load(session_factory, tmp_path, good + b"9999,boardgame,\xff\xfe,2020,7,100\r\n")
    assert await games(session_factory) == {}


async def test_rejected_rows_are_reported(session_factory: SessionMaker, tmp_path: Path) -> None:
    rows = [
        own_row(1),
        own_row(1, name="Twice"),
        own_row(2, name=""),
        own_row(3, year="soon"),  # type: ignore[arg-type]
        own_row(4) | {"id": "abc"},
        own_row(5) | {"id": 99999999999},
        own_row(6, geek="nan", users_rated="1e999999", min_players="-3", weight="77"),
    ]
    counts = await load(session_factory, tmp_path, make_csv(rows))
    assert (counts["added"], counts["rejected"]) == (2, 5)
    game = (await games(session_factory))[6]
    assert (game.geek_rating, game.users_rated, game.weight) == (None, None, None)
    run = await last_run(session_factory)
    assert run.status == "done"
    assert "Twice: ID 1 appears twice" in (run.log_tail or "")
    assert "no valid year_published" in (run.log_tail or "")


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"name,year\nCatan,1995\n",
        b"id,name,year_published\n,,\n",
        b"\x89PNG\r\n\x1a\n\xff\xfe",
        b"id,name,year_published\n1,\xff\xfe,2020\n",
    ],
    ids=["empty", "columns", "no-rows", "binary", "encoding"],
)
async def test_bad_file_leaves_the_catalogue_intact(
    session_factory: SessionMaker, tmp_path: Path, content: bytes
) -> None:
    await load(session_factory, tmp_path, make_csv([FULL]))
    with pytest.raises(InvalidBoardGameCsvError):
        await load(session_factory, tmp_path, content)
    assert set(await games(session_factory)) == {1}
    assert (await last_run(session_factory)).status == "failed"


async def test_failure_while_writing_changes_nothing_and_rerun_works(
    session_factory: SessionMaker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def write_then_fail(session: AsyncSession, rows: Any) -> None:
        await original(session, rows)
        if len(rows) == 1:  # the last batch
            raise ConnectionError("database went away")

    original = boardgame_job._write_games
    monkeypatch.setattr(boardgame_job, "BATCH_SIZE", 2)
    text = make_csv([own_row(i) for i in range(1, 6)])
    monkeypatch.setattr(boardgame_job, "_write_games", write_then_fail)
    with pytest.raises(ConnectionError):
        await load(session_factory, tmp_path, text)
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(Media)) == 0
    monkeypatch.setattr(boardgame_job, "_write_games", original)
    assert (await load(session_factory, tmp_path, text))["added"] == 5


def test_large_file_is_read_in_batches(tmp_path: Path) -> None:
    path = tmp_path / "large.csv"
    with path.open("w") as file:
        file.write("id,name,yearpublished,rank,bayesaverage,average,usersrated,is_expansion\n")
        for i in range(1, 60_001):
            file.write(f"{i},Game {i},{1980 + i % 45},{i},{5 + i % 400 / 100},7,{i},0\n")
    sizes = [len(batch) for batch in read_boardgame_csv(path, CsvReport(), 500)]
    assert (sum(sizes), max(sizes)) == (60_000, 500)


async def _upload(
    client: httpx.AsyncClient, headers: dict[str, str], name: str = "games.csv", data: bytes = b"x"
) -> httpx.Response:
    return await client.post(
        "/api/v1/admin/boardgames/upload", headers=headers, files={"file": (name, data)}
    )


@pytest.fixture
def upload_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(get_settings(), "uploads_dir", str(tmp_path))
    return tmp_path


async def test_upload_is_admin_only_and_queued_once(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    admin_headers: dict[str, str],
    session_factory: SessionMaker,
    upload_dir: Path,
) -> None:
    assert (await _upload(async_client, user_headers)).status_code == 403
    assert (await _upload(async_client, admin_headers, "games.xlsx")).status_code == 400

    assert (await _upload(async_client, admin_headers)).status_code == 201
    async with session_factory() as session:
        job = (await session.scalars(select(Job))).one()
    assert (job.type, job.lane) == ("boardgame_import", "other")
    assert Path(job.payload["stored_path"]).exists()

    # A second upload is refused and leaves no file behind
    assert (await _upload(async_client, admin_headers)).status_code == 409
    stored = [p for p in upload_dir.rglob("*") if p.is_file()]
    assert stored == [Path(job.payload["stored_path"])]

    direct = await async_client.post(
        "/api/v1/admin/jobs", headers=admin_headers, json={"type": "boardgame_import"}
    )
    assert direct.status_code == 400


async def _browse(
    client: httpx.AsyncClient, headers: dict[str, str], **params: Any
) -> dict[str, Any]:
    response = await client.get("/api/v1/boardgames", headers=headers, params=params)
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()
    return result


async def test_browse_filters_sorts_and_pages(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    session_factory: SessionMaker,
    tmp_path: Path,
) -> None:
    rows = [
        # Every third game has no rating, no rank and the same title: ties and NULLs across pages
        own_row(
            i,
            2020 + i % 4,
            "" if i % 3 == 0 else round(5 + i % 7 / 2, 1),
            name="Same" if i % 3 == 0 else f"Title {i % 10}",
            overall_rank="" if i % 3 == 0 else i,
        )
        for i in range(1, 61)
    ]
    rows.append(own_row(100, 2019, 9, name="Duo", alternate_names="Zwei 100%", min_players=2,
                        max_players=2, max_playtime=30, weight=2))
    rows.append(own_row(101, 2019, 8.9, name="Party", min_players=3, max_players=8,
                        max_playtime=120, weight=5))
    await load(session_factory, tmp_path, make_csv(rows))

    for sort_by in ("geek_rating", "rank", "votes", "year", "title"):
        seen: list[str] = []
        cursor = None
        for _ in range(4):
            page = await _browse(
                async_client,
                user_headers,
                sort_by=sort_by,
                **({"cursor": cursor} if cursor else {}),
            )
            seen += [item["external_id"] for item in page["items"]]
            cursor = page["next_cursor"]
            if cursor is None:
                break
        assert len(seen) == len(set(seen)) == 62, sort_by

    async def ids(**params: Any) -> list[str]:
        page = await _browse(async_client, user_headers, **params)
        return [i["external_id"] for i in page["items"]]

    assert (await ids())[:2] == ["100", "101"]
    assert await ids(players=2) == ["100"]
    assert await ids(players=5) == ["101"]
    assert await ids(max_playtime=60) == ["100"]
    # Games without a weight are left out; a limit belongs to the higher level
    assert await ids(min_weight=1) == ["100", "101"]
    assert await ids(min_weight=2, below_weight=3) == ["100"]
    assert await ids(min_weight=1, below_weight=2) == []
    assert await ids(min_weight=4) == ["101"]
    assert await ids(year_from=2019, year_to=2019, sort_by="title") == ["100", "101"]
    assert await ids(q="zwei") == ["100"]
    assert await ids(q="100%") == ["100"]
    assert await ids(q="%") == ["100"]

    malformed = [encode_cursor({"v": v, "id": i}) for v, i in (("x", "x"), ("x", 1), (1, 1.5))]
    for cursor in ("nonsense", *malformed):
        response = await async_client.get(
            "/api/v1/boardgames", headers=user_headers, params={"cursor": cursor}
        )
        assert response.status_code == 400
    for value in (5, 5.5, True, [1]):
        response = await async_client.get(
            "/api/v1/boardgames",
            headers=user_headers,
            params={"sort_by": "title", "cursor": encode_cursor({"v": value, "id": 1})},
        )
        assert response.status_code == 400


async def test_subdomains_ranks_and_votes(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    session_factory: SessionMaker,
    tmp_path: Path,
) -> None:
    both, strategy = "Strategy Games; Family Games", "Strategy Games"
    rows = [
        own_row(1, geek=8, overall_rank=3, users_rated=50, subdomains=both, min_players=2,
                max_players=4, min_playtime=60, max_playtime=90,
                sub_ranks="Strategy Game Rank: 2; Family Game Rank: 1"),
        own_row(2, geek=9, overall_rank=1, users_rated=900, subdomains=strategy,
                sub_ranks="Strategy Game Rank: 1"),
        own_row(3, geek=7, overall_rank=9, users_rated=10, subdomains="Family Games",
                sub_ranks="Family Game Rank: 5", min_players=1, max_players=1),
        # Without ranks in the file the rating decides, after all ranked games
        own_row(4, geek=5, users_rated="", subdomains=both),
        own_row(5, geek=9.5, users_rated=70, subdomains=strategy),
        own_row(6, geek="", users_rated=60),
    ]
    await load(session_factory, tmp_path, make_csv(rows))

    async def found(**params: Any) -> list[str]:
        page = await _browse(async_client, user_headers, **params)
        return [i["external_id"] for i in page["items"]]

    assert await found(sort_by="rank") == ["2", "1", "3", "5", "4", "6"]
    assert await found(sort_by="rank", subdomain="strategy") == ["2", "1", "5", "4"]
    assert await found(sort_by="rank", subdomain="family") == ["1", "3", "4"]
    assert await found(sort_by="votes") == ["2", "5", "6", "1", "3", "4"]
    assert await found(subdomain="party") == []
    wrong = await async_client.get(
        "/api/v1/boardgames", headers=user_headers, params={"subdomain": "chess"}
    )
    assert wrong.status_code == 422

    async def card(**params: Any) -> dict[str, Any]:
        page = await _browse(async_client, user_headers, **params)
        return next(i for i in page["items"] if i["external_id"] == "1")

    first = await card()
    assert (first["subtitle"], first["tags"]) == (
        "2–4 players · 60–90 min", ["Family", "Strategy"]  # noqa: RUF001
    )
    assert (first["score"], first["votes"]) == (8.0, 50)
    assert first["details"] == "#3 overall · #1 Family"
    assert (await card(subdomain="strategy"))["details"] == "#2 Strategy · #3 overall"
    single = (await _browse(async_client, user_headers, players=1))["items"][0]
    assert (single["external_id"], single["subtitle"]) == ("3", "1 player")

    detail = (await async_client.get("/api/v1/boardgames/1", headers=user_headers)).json()
    assert detail["subdomains"] == [
        {"id": "family", "name": "Family", "rank": 1},
        {"id": "strategy", "name": "Strategy", "rank": 2},
    ]


def test_subdomain_names_of_both_layouts() -> None:
    names = {
        "Abstract Games": "abstract", "abstracts_rank": "abstract", "Children's Games": "childrens",
        "childrensgames_rank": "childrens", "Customizable Games": "customizable",
        "cgs_rank": "customizable", "Family Game Rank": "family", "partygames_rank": "party",
        "Strategy Games": "strategy", "thematic_rank": "thematic", "Thematic Rank": "thematic",
        "Wargames": "wargames", "War Game Rank": "wargames", "wargames_rank": "wargames",
    }
    assert {name: parse_subdomain(name) for name in names} == names
    assert set(names.values()) == set(NAMES)
    assert [parse_subdomain(text) for text in ("", "Board Game Rank", "overall_rank")] == [None] * 3


async def test_detail_shows_the_year_rank_and_status(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    session_factory: SessionMaker,
    tmp_path: Path,
) -> None:
    rows = [own_row(1, 2020, 9), own_row(2, 2020, 8), own_row(3, 2021, 9.5), own_row(4, 2020, "")]
    await load(session_factory, tmp_path, make_csv(rows))

    async def detail(bgg_id: int) -> dict[str, Any]:
        response = await async_client.get(f"/api/v1/boardgames/{bgg_id}", headers=user_headers)
        result: dict[str, Any] = response.json()
        return result

    assert (await detail(2))["year_rank"] == 2
    assert (await detail(2))["source_url"] == "https://boardgamegeek.com/boardgame/2"
    assert (await detail(3))["year_rank"] == 1
    assert (await detail(4))["year_rank"] is None
    missing = await async_client.get("/api/v1/boardgames/5", headers=user_headers)
    assert missing.status_code == 404

    media_id = (await detail(2))["media_id"]
    await async_client.put(
        "/api/v1/library", headers=user_headers, json={"media_id": media_id, "status": "watching"}
    )
    page = await _browse(async_client, user_headers)
    assert {i["external_id"]: i["library_status"] for i in page["items"]}["2"] == "watching"


async def test_add_a_missing_game(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    second_user_headers: dict[str, str],
    session_factory: SessionMaker,
) -> None:
    async def add(headers: dict[str, str], **body: Any) -> httpx.Response:
        return await async_client.post("/api/v1/boardgames", headers=headers, json=body)

    link = "https://boardgamegeek.com/boardgame/13/catan"
    first = await add(user_headers, bgg_link=link, title="Catan", max_players=4)
    assert first.json() == {"external_id": "13", "created": True}
    # Added again by someone else: only empty fields are filled in
    second = await add(
        second_user_headers, bgg_link="www.boardgamegeek.com/boardgame/13", title="Hacked",
        max_players=99, min_players=3, image_url="https://example.com/catan.jpg",
    )
    assert second.json() == {"external_id": "13", "created": False}
    game = (await games(session_factory))[13]
    assert (game.title, game.min_players, game.max_players) == ("Catan", 3, 4)
    assert game.image_url == "https://example.com/catan.jpg"

    ancient = await add(user_headers, bgg_link=link.replace("13", "14"), title="A", release_year=0)
    assert ancient.status_code == 201
    assert (await games(session_factory))[14].release_year is None  # 0 means unknown

    for bad in (
        {"bgg_link": "https://example.com/boardgame/13/catan", "title": "X"},
        {"bgg_link": "https://boardgamegeek.com/thread/13", "title": "X"},
        {"bgg_link": "https://boardgamegeek.com.evil.example/boardgame/13", "title": "X"},
        {"bgg_link": "http://[broken/boardgame/13", "title": "X"},
        {"bgg_link": link, "title": "  "},
        {"bgg_link": link, "title": "X", "min_players": 5, "max_players": 2},
        {"bgg_link": link, "title": "X", "image_url": "javascript:alert(1)"},
    ):
        assert (await add(user_headers, **bad)).status_code == 422, bad
