"""Upload of the AniList catalogue as a file (PRD §10, INGESTION §1)."""

from __future__ import annotations

import csv
import io
import json
import uuid
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.anime.models import AnimeEntry
from app.core import config
from app.core.jobs import Job, JobType
from app.core.uploads import sweep_abandoned_uploads
from app.ingestion.anilist import job as anilist_job
from app.ingestion.anilist.job import run_anilist_ingest
from app.ingestion.models import IngestionRun, anime_tags_table

pytestmark = pytest.mark.docker

URL = "/api/v1/admin/anime/upload"
ROW = {
    "id": "101", "idMal": "1101", "title_romaji": "Kabe", "title_english": "Walls",
    "type": "ANIME", "format": "TV", "status": "FINISHED", "episodes": "12.0",
    "genres": '["Action"]', "tags": '[{"name": "Walls", "rank": 90}]', "seasonYear": "2013",
    "averageScore": "85", "isAdult": "False", "description": "Big<br>walls",
}


class NoAniList:
    """AniList can't be reached."""

    def __init__(self) -> None:
        self.asked = 0

    async def fetch_season(self, *_: Any) -> list[dict[str, Any]]:
        self.asked += 1
        raise ConnectionError("no network")


class AniList:
    """AniList knows one new title in every season."""

    def __init__(self) -> None:
        self.seasons: list[tuple[int, str]] = []

    async def fetch_season(self, year: int, season: str) -> list[dict[str, Any]]:
        self.seasons.append((year, season))
        return [{"id": 900, "title": {"romaji": "New"}, "status": "RELEASING"}]

    async def fetch_non_seasonal_for_year(self, year: int) -> list[dict[str, Any]]:
        return []

    async def fetch_by_ids(self, ids: list[int]) -> list[dict[str, Any]]:
        return []


def _csv(*rows: dict[str, str], delimiter: str = ",") -> bytes:
    out = io.StringIO()
    writer = csv.DictWriter(out, list(rows[0]), delimiter=delimiter)
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue().encode()


def _zip(**files: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name.replace("__", "."), content)
    return out.getvalue()


class Uploader:
    def __init__(
        self,
        client: httpx.AsyncClient,
        factory: async_sessionmaker[AsyncSession],
        headers: dict[str, str],
        folder: Path,
    ) -> None:
        self.client, self.factory, self.headers, self.folder = client, factory, headers, folder

    async def post(self, content: bytes, name: str = "anime.csv") -> httpx.Response:
        return await self.client.post(URL, headers=self.headers, files={"file": (name, content)})

    async def load(self, content: bytes, name: str = "anime.csv", anilist: Any = None) -> Any:
        """Upload a file and run its job; return the counts."""
        response = await self.post(content, name)
        assert response.status_code == 201, response.text
        async with self.factory() as session:
            job = (await session.scalars(select(Job))).one()
            payload = job.payload if isinstance(job.payload, dict) else json.loads(job.payload)
            assert job.type == JobType.ANILIST_INGEST.value
            await session.delete(job)
            await session.commit()
        try:
            return await run_anilist_ingest(
                uuid.uuid4(), payload, session_factory=self.factory,
                downloads_dir=self.folder / "downloads", graphql_client=anilist or AniList(),
            )
        finally:
            assert not Path(payload["stored_path"]).exists()

    async def entries(self) -> dict[int, AnimeEntry]:
        async with self.factory() as session:
            return {e.anilist_id: e for e in await session.scalars(select(AnimeEntry))}

    async def last_run(self) -> IngestionRun:
        async with self.factory() as session:
            stmt = select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(1)
            return (await session.scalars(stmt)).one()


@pytest.fixture
def uploader(
    async_client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    admin_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Uploader:
    monkeypatch.setattr(config.get_settings(), "uploads_dir", tmp_path / "uploads")

    def no_download(*_: Any) -> Path:
        raise AssertionError("Kaggle must not be needed")

    monkeypatch.setattr(anilist_job, "_download_kaggle_csv", no_download)
    return Uploader(async_client, session_factory, admin_headers, tmp_path)


async def test_upload_replaces_the_download(uploader: Uploader) -> None:
    anilist = AniList()
    file = _csv(ROW, {**ROW, "id": "102", "title_english": ""})
    counts = await uploader.load(file, anilist=anilist)
    assert (counts["from_upload"], counts["seeded_from_kaggle"]) == (True, False)
    assert (counts["total_anime"], counts["rejected"]) == (2, 0)
    entries = await uploader.entries()
    assert set(entries) == {101, 102, 900}  # 900 is newer than the file and comes from AniList
    assert (entries[101].title_english, entries[101].episodes) == ("Walls", 12)
    assert anilist.seasons[0][0] <= 2025
    run = await uploader.last_run()
    assert (run.source, run.status) == ("anilist", "done")


async def test_later_syncs_do_not_download_either(uploader: Uploader) -> None:
    await uploader.load(_csv(ROW))
    await run_anilist_ingest(
        session_factory=uploader.factory, downloads_dir=uploader.folder / "downloads",
        graphql_client=AniList(),  # type: ignore[arg-type]
    )
    assert (await uploader.last_run()).status == "done"


async def test_zip_as_downloaded_from_kaggle(uploader: Uploader) -> None:
    other = _csv({"id": "1", "title_english": "x"})
    file = _zip(small__csv=other, anilist_anime_data__csv=_csv(*[ROW] * 5), readme__md=b"x")
    await uploader.load(file, "archive.zip")
    assert (await uploader.entries())[101].title_english == "Walls"


@pytest.mark.parametrize("delimiter", [";", "\t"])
async def test_other_separators_and_byte_order_mark(uploader: Uploader, delimiter: str) -> None:
    await uploader.load(b"\xef\xbb\xbf" + _csv(ROW, delimiter=delimiter))
    assert (await uploader.entries())[101].synopsis == "Big\nwalls"


async def test_smaller_file_keeps_what_is_known(uploader: Uploader) -> None:
    await uploader.load(_csv({**ROW, "isAdult": "True"}))
    await uploader.load(_csv({"id": "101", "title_english": "Walls!", "averageScore": "86"}))
    entry = (await uploader.entries())[101]
    assert (entry.title_english, entry.anilist_average_score) == ("Walls!", 86)
    assert (entry.episodes, entry.genres, entry.is_adult) == (12, ["Action"], True)
    async with uploader.factory() as session:
        tags = list(await session.scalars(select(anime_tags_table.c.tag)))
    assert tags == ["Walls"]


async def test_adult_titles_without_their_column(uploader: Uploader) -> None:
    row = {"id": "103", "title_romaji": "x", "genres": '["Hentai"]'}
    await uploader.load(_csv(row))
    assert (await uploader.entries())[103].is_adult


async def test_anilist_unreachable_keeps_the_file_data(uploader: Uploader) -> None:
    counts = await uploader.load(_csv(ROW), anilist=NoAniList())
    assert counts["upserted"] == 1 and 101 in await uploader.entries()
    run = await uploader.last_run()
    assert run.status == "done" and "could not be reached" in (run.log_tail or "")
    anilist = AniList()  # the next sync still starts where the file ends
    await run_anilist_ingest(session_factory=uploader.factory, graphql_client=anilist)  # type: ignore[arg-type]
    assert (2025, "FALL") in anilist.seasons


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"name;year\nWalls;2013\n", "columns id and title_english"),
        (_csv({"id": "x", "title_english": "Walls"}), "0 valid"),
        (b"\x00\x01\x02", "columns id"),
        (_csv(ROW, *[{**ROW, "id": ""}] * 5), "exceeds 5%"),
    ],
)
async def test_other_files_fail_with_a_reason(
    uploader: Uploader, content: bytes, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        await uploader.load(content)
    run = await uploader.last_run()
    assert run.status == "failed" and message in (run.log_tail or "")


async def test_refused_uploads(uploader: Uploader, monkeypatch: pytest.MonkeyPatch) -> None:
    traversal = _zip(**{"../../evil__csv": b"x"})
    for content, name, status in [
        (b"{}", "anime.json", 400), (b"", "anime.csv", 400), (b"no zip", "anime.zip", 400),
        (traversal, "anime.zip", 400),
    ]:
        assert (await uploader.post(content, name)).status_code == status, name
    monkeypatch.setitem(
        __import__("app.core.uploads", fromlist=["x"]).MAX_UPLOAD_BYTES_BY_SOURCE, "anilist", 10
    )
    assert (await uploader.post(_csv(ROW))).status_code == 413
    folder = uploader.folder / "uploads"
    assert not [path for path in folder.rglob("*") if path.is_file()]


async def test_only_admins(
    uploader: Uploader, user_headers: dict[str, str], async_client: httpx.AsyncClient
) -> None:
    response = await async_client.post(
        URL, headers=user_headers, files={"file": ("anime.csv", _csv(ROW))}
    )
    assert response.status_code == 403


async def test_second_upload_while_one_is_loading(uploader: Uploader) -> None:
    assert (await uploader.post(_csv(ROW))).status_code == 201
    response = await uploader.post(_csv(ROW))
    assert response.status_code == 409 and "Try again" in response.text
    files = [path for path in (uploader.folder / "uploads").rglob("*") if path.is_file()]
    assert len(files) == 1
    async with uploader.factory() as session:  # the daily clean-up leaves a waiting file alone
        await session.execute(update(Job).values(attempts=1))
        assert await sweep_abandoned_uploads(session, max_age_hours=-1) == 0


@pytest.mark.parametrize("by_upload", [False, True])
async def test_interrupted_first_load_is_repeated(
    uploader: Uploader, monkeypatch: pytest.MonkeyPatch, by_upload: bool
) -> None:
    """A retry after a crash loads the whole dataset, not only the newest titles (NF-8)."""
    file = _csv(*[{**ROW, "id": str(number)} for number in range(1, 31)])
    downloads = 0

    def download(*_: Any) -> Path:
        nonlocal downloads
        downloads += 1
        path = uploader.folder / f"kaggle{downloads}.csv"
        path.write_bytes(file)
        return path

    upsert = anilist_job._upsert_anime_batch
    batches = 0

    async def crash_in_third_batch(*args: Any, **kwargs: Any) -> int:
        nonlocal batches
        batches += 1
        if batches == 3:
            raise ConnectionError("database restarted")
        return await upsert(*args, **kwargs)

    async def run(anilist: Any = None) -> Any:
        return await run_anilist_ingest(
            session_factory=uploader.factory, downloads_dir=uploader.folder / "downloads",
            graphql_client=anilist or AniList(), batch_size=10,
        )

    monkeypatch.setattr(anilist_job, "_download_kaggle_csv", download)
    monkeypatch.setattr(anilist_job, "_upsert_anime_batch", crash_in_third_batch)
    if by_upload:
        monkeypatch.setattr(anilist_job.run_anilist_ingest, "__kwdefaults__", {
            **anilist_job.run_anilist_ingest.__kwdefaults__, "batch_size": 10,
        })
    with pytest.raises(ConnectionError):
        await (uploader.load(file) if by_upload else run())
    assert len(await uploader.entries()) == 20

    with pytest.raises(ConnectionError):  # the dataset is loaded, but AniList is down
        await run(NoAniList())
    assert len(await uploader.entries()) == 30
    loaded = downloads

    anilist = AniList()
    await run(anilist)
    assert len(await uploader.entries()) == 31
    assert (2025, "FALL") in anilist.seasons
    assert downloads == loaded == (1 if by_upload else 2)  # not downloaded again
