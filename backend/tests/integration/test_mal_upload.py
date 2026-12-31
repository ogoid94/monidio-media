"""Upload of MyAnimeList scores as a file (PRD §10, INGESTION §2)."""

from __future__ import annotations

import asyncio
import io
import json
import uuid
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.anime.models import AnimeEntry, MalStat
from app.catalog.models import Media
from app.core import config
from app.core.jobs import Job, JobType
from app.core.uploads import sweep_abandoned_uploads
from app.ingestion.mal import upload as mal_upload
from app.ingestion.mal.job import run_mal_sync
from app.ingestion.models import IngestionRun

pytestmark = pytest.mark.docker

URL = "/api/v1/admin/mal/upload"
SIMPLE = b"mal_id,score,members\n1,8.75,2081941\n5,8.38,420000\n"


class Uploader:
    def __init__(
        self, client: httpx.AsyncClient, factory: async_sessionmaker[AsyncSession],
        headers: dict[str, str], folder: Path,
    ) -> None:
        self.client, self.factory, self.headers, self.folder = client, factory, headers, folder

    async def post(self, content: bytes, name: str = "anime.csv") -> httpx.Response:
        return await self.client.post(URL, headers=self.headers, files={"file": (name, content)})

    async def queue(self, content: bytes, name: str = "anime.csv") -> dict[str, Any]:
        """Upload a file and take its job from the queue; return the payload."""
        response = await self.post(content, name)
        assert response.status_code == 201, response.text
        async with self.factory() as session:
            job = (await session.scalars(select(Job))).one()
            assert job.type == JobType.MAL_SYNC.value
            payload = job.payload if isinstance(job.payload, dict) else json.loads(job.payload)
            await session.delete(job)
            await session.commit()
        return payload

    async def load(self, content: bytes, name: str = "anime.csv") -> dict[str, Any]:
        payload = await self.queue(content, name)
        try:
            return await run_mal_sync(uuid.uuid4(), payload, session_factory=self.factory)
        finally:
            assert not Path(payload["stored_path"]).exists()

    async def stats(self) -> dict[int, tuple[Decimal | None, int, str]]:
        async with self.factory() as session:
            rows = await session.scalars(select(MalStat))
            return {row.mal_id: (row.score, row.members, row.mal_url) for row in rows}

    async def last_run(self) -> IngestionRun:
        async with self.factory() as session:
            stmt = select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(1)
            return (await session.scalars(stmt)).one()


@pytest.fixture
def uploader(
    async_client: httpx.AsyncClient, session_factory: async_sessionmaker[AsyncSession],
    admin_headers: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> Uploader:
    monkeypatch.setattr(config.get_settings(), "uploads_dir", tmp_path / "uploads")
    return Uploader(async_client, session_factory, admin_headers, tmp_path)


async def test_scores_are_loaded_and_matched(uploader: Uploader) -> None:
    async with uploader.factory() as session:
        media = Media(kind="anime", anilist_id=101, mal_id=5, title="Walls")
        session.add(media)
        await session.flush()
        session.add(AnimeEntry(media_id=media.id, anilist_id=101, mal_id=5, anilist_url="x"))
        await session.commit()
    counts = await uploader.load(SIMPLE + b"bad,1,1\n")
    assert counts == {"from_upload": True, "upserted": 2, "matched": 1, "rejected": 1}
    assert (await uploader.stats())[1] == (
        Decimal("8.75"), 2081941, "https://myanimelist.net/anime/1"
    )
    run = await uploader.last_run()
    assert (run.source, run.status, run.counts) == ("mal", "done", counts)


async def test_empty_catalogue_is_explained(uploader: Uploader) -> None:
    await uploader.load(SIMPLE)
    assert "Run AniList Sync" in ((await uploader.last_run()).log_tail or "")


@pytest.mark.parametrize(
    "content",
    [
        b"anime_id,Name,Score,Rank,Members,Anime URL\n"
        b'1,"Cowboy, Bebop",8.75,41.0,1771505,https://myanimelist.net/anime/1/Cowboy_Bebop\n',
        b"\xef\xbb\xbfMAL_ID;Score;Members;url\n"
        b"1;8,75;1771505;https://myanimelist.net/anime/1/Cowboy_Bebop\n",
        b"id\ttitle\tmean\tnum_list_users\tlink\n"
        b"1.0\tx\t8.75\t1771505.0\thttps://myanimelist.net/anime/1/Cowboy_Bebop\n",
    ],
)
async def test_common_layouts(uploader: Uploader, content: bytes) -> None:
    await uploader.load(content)
    url = "https://myanimelist.net/anime/1/Cowboy_Bebop"
    assert await uploader.stats() == {1: (Decimal("8.75"), 1771505, url)}


async def test_empty_cells_keep_what_is_known(uploader: Uploader) -> None:
    await uploader.load(SIMPLE)
    await uploader.load(b"mal_id,score,members\n1,UNKNOWN,\n5,8.4,\n")
    stats = await uploader.stats()
    assert stats[1][:2] == (Decimal("8.75"), 2081941)
    assert stats[5][:2] == (Decimal("8.40"), 420000)


async def test_foreign_links_are_not_stored(uploader: Uploader) -> None:
    await uploader.load(b"mal_id,score,url\n1,8,javascript:alert(1)\n")
    assert (await uploader.stats())[1][2] == "https://myanimelist.net/anime/1"


async def test_zip_with_a_larger_file_of_user_ratings(uploader: Uploader) -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("ratings.csv", b"user_id,anime_id,rating\n" + b"1,2,9\n" * 100)
        archive.writestr("anime.csv", SIMPLE)
    await uploader.load(out.getvalue(), "archive.zip")
    assert set(await uploader.stats()) == {1, 5}


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"name;year\nWalls;2013\n", "Columns in the file: name, year"),
        (b"id,idMal,title_romaji,averageScore\n101,1,x,85\n", "use Run AniList Sync"),
        (b"mal_id,score\nx,8\n", "no row with a valid MAL ID"),
        (b"\x00\x01\x02", "doesn't look like a MyAnimeList file"),
    ],
)
async def test_other_files_fail_with_a_reason(
    uploader: Uploader, content: bytes, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        await uploader.load(content)
    run = await uploader.last_run()
    assert run.status == "failed" and message in (run.log_tail or "")
    assert run.counts["from_upload"] and await uploader.stats() == {}


async def test_interrupted_job_keeps_the_file(
    uploader: Uploader, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = await uploader.queue(SIMPLE)

    async def cancelled(*_: Any, **__: Any) -> int:
        raise asyncio.CancelledError

    with monkeypatch.context() as patch, pytest.raises(asyncio.CancelledError):
        patch.setattr(mal_upload, "upsert_mal_stats_batch", cancelled)
        await run_mal_sync(uuid.uuid4(), payload, session_factory=uploader.factory)
    await run_mal_sync(uuid.uuid4(), payload, session_factory=uploader.factory)
    assert set(await uploader.stats()) == {1, 5}


async def test_refused_uploads(uploader: Uploader, user_headers: dict[str, str]) -> None:
    assert (await uploader.post(b"<x/>", "animelist.xml")).status_code == 400
    assert (await uploader.post(b"no zip", "anime.zip")).status_code == 400
    response = await uploader.client.post(
        URL, headers=user_headers, files={"file": ("anime.csv", SIMPLE)}
    )
    assert response.status_code == 403
    assert (await uploader.post(SIMPLE)).status_code == 201
    assert (await uploader.post(SIMPLE)).status_code == 409
    async with uploader.factory() as session:  # the daily clean-up leaves a waiting file alone
        assert await sweep_abandoned_uploads(session, max_age_hours=-1) == 0
