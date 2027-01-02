"""Cases found in the review of version 1.14.1: secrets, file paths, exports and cursors."""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import worker
from app.anime.models import AnimeEntry
from app.catalog.anibridge import AniBridgeMapping
from app.catalog.models import Media
from app.core.cache import for_you_recs_cache
from app.core.config import get_settings
from app.core.jobs import JobType
from app.core.pagination import encode_cursor
from app.core.uploads import InvalidUploadArchiveError, validate_archive_on_disk
from app.imports.reconcile_common import reconcile_watch_event
from app.imports.schemas import ImportCounts, ImportReport
from app.ingestion.anilist.cleaner import clean_graphql_media
from app.screen import mdblist
from app.screen.client import TmdbApiClient, TmdbApiError
from app.screen.mdblist import MdblistClient
from app.screen.models import ImdbTmdbMap, Movie, Show, TmdbOverride
from app.screen.person import get_person_detail
from app.screen.posters import resolve_imdb_posters
from app.screen.recommendations import get_screen_recommendations
from app.tracking.lists import get_or_create_favourites_list
from app.tracking.models import LibraryEntry, WatchEvent
from app.users.models import List, User

pytestmark = pytest.mark.docker

SECRET = "s3cret-key"
NOON = datetime(2026, 11, 20, 12, tzinfo=UTC)


def _failing_transport(request: httpx.Request) -> httpx.Response:
    raise httpx.TooManyRedirects(f"Exceeded redirects for {request.url}", request=request)


async def test_errors_never_contain_the_api_key(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mdblist.logger, "disabled", False)  # migrations in this process do that
    transport = httpx.MockTransport(_failing_transport)
    async with httpx.AsyncClient(transport=transport, base_url="https://tmdb.test") as http:
        client = TmdbApiClient(SECRET, http_client=http, max_retries=0)
        with pytest.raises(TmdbApiError) as caught:
            await client.fetch_details("movie", 1)
    assert "TooManyRedirects" in str(caught.value)
    with caplog.at_level(logging.DEBUG, logger="app"):
        logging.getLogger("app.test").error("failed", exc_info=caught.value)
        assert await MdblistClient(SECRET, transport=transport).fetch_ratings("movie", 424242) == []
    assert "MDBList request failed" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize("name", ["../outside.csv", "link.csv"])
async def test_worker_refuses_files_outside_the_uploads_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    outside = tmp_path / "outside.csv"
    outside.write_text("keep me")
    (uploads / "link.csv").symlink_to(outside)
    (uploads / "fine.csv").write_text("x")
    monkeypatch.setattr(get_settings(), "uploads_dir", uploads)
    handler = AsyncMock()
    monkeypatch.setitem(worker.JOB_HANDLERS, JobType.MAL_SYNC.value, handler)

    async def run(path: Path) -> None:
        await worker.execute_job(
            uuid.uuid4(), JobType.MAL_SYNC.value, {"stored_path": str(path)}, worker.asyncio.Event()
        )

    with pytest.raises(RuntimeError, match="not an upload"):
        await run(uploads / name)
    handler.assert_not_called()
    assert outside.read_text() == "keep me"
    await run(uploads / "fine.csv")
    handler.assert_awaited_once()


async def test_csv_export_has_no_formulas(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_user: User,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        formula = Media(kind="movie", title="=1+1", tmdb_id=1)
        plain = Media(kind="movie", title="9 to 5", tmdb_id=2)
        session.add_all([formula, plain])
        await session.flush()
        for media, notes in ((formula, "@SUM(A1)"), (plain, "a = b")):
            session.add(
                LibraryEntry(user_id=sample_user.id, media_id=media.id, status="watching",
                             notes=notes)
            )
        await session.commit()
    res = await async_client.get("/api/v1/me/export?format=csv", headers=user_headers)
    rows = {row["tmdb_id"]: row for row in csv.DictReader(io.StringIO(res.text))}
    assert (rows["1"]["title"], rows["1"]["notes"]) == ("'=1+1", "'@SUM(A1)")
    assert (rows["2"]["title"], rows["2"]["notes"]) == ("9 to 5", "a = b")


async def test_trakt_takes_over_a_watch_of_the_same_hour(
    db_session: AsyncSession, sample_user: User, sample_catalog_media: dict[str, Media]
) -> None:
    """Otherwise the next play of that day would take it over, and the first one is lost."""
    movie = sample_catalog_media["movie"]

    async def add(source: str, at: datetime, play_index: int = 1) -> bool:
        return await reconcile_watch_event(
            db_session, user_id=sample_user.id, media_id=movie.id, title=movie.title,
            season_number=None, episode_number=None, watched_at=at, play_index=play_index,
            source=source, counts=ImportCounts(), report=ImportReport(), now=NOON,
        )

    async def stored() -> list[tuple[str, datetime | None]]:
        rows = await db_session.execute(
            select(WatchEvent.source, WatchEvent.watched_at).order_by(WatchEvent.watched_at)
        )
        return [(source, at) for source, at in rows.all()]

    first, second = NOON + timedelta(minutes=30), NOON + timedelta(hours=8)
    assert await add("mal", NOON)
    assert await add("trakt", first)
    assert await stored() == [("trakt", first)]
    assert await add("trakt", second, 2)
    assert await stored() == [("trakt", first), ("trakt", second)]
    for source in ("trakt", "mal", "stremio"):  # again, and the other way round
        assert not await add(source, first + timedelta(minutes=5))
    assert len(await stored()) == 2


async def test_trakt_leaves_a_watch_logged_in_the_app(
    db_session: AsyncSession, sample_user: User, sample_catalog_media: dict[str, Media]
) -> None:
    movie = sample_catalog_media["movie"]
    for source, minutes in (("app", 0), ("stremio", 20)):
        db_session.add(
            WatchEvent(user_id=sample_user.id, media_id=movie.id, source=source, play_index=1,
                       watched_at=NOON + timedelta(minutes=minutes), created_at=NOON)
        )
    await db_session.flush()
    assert not await reconcile_watch_event(
        db_session, user_id=sample_user.id, media_id=movie.id, title=movie.title,
        season_number=None, episode_number=None, watched_at=NOON + timedelta(minutes=10),
        play_index=1, source="trakt", counts=ImportCounts(), report=ImportReport(), now=NOON,
    )


@pytest.mark.parametrize(
    ("is_adult", "genres", "expected"),
    [(False, ["Hentai"], True), (None, ["Drama", "Hentai"], True), (False, ["Drama"], False)],
)
def test_anilist_sync_marks_adult_titles_by_genre(
    is_adult: bool | None, genres: list[str], expected: bool
) -> None:
    row = clean_graphql_media(
        {"id": 1, "title": {"romaji": "X"}, "isAdult": is_adult, "genres": genres}
    )
    assert row is not None
    assert row.is_adult is expected


_IMDB = "/api/v1/movies?sort_by=imdb_{}.desc"


@pytest.mark.parametrize(
    ("path", "cursor"),
    [
        (_IMDB.format("wr"), {"s": "wr", "d": "desc", "v": "abc", "id": "tt1"}),
        (_IMDB.format("wr"), {"s": "wr", "d": "desc", "v": "NaN", "id": "tt1"}),
        (_IMDB.format("votes"), {"s": "votes", "d": "desc", "v": 10**30, "id": "tt1"}),
        (_IMDB.format("votes"), {"s": "votes", "d": "desc", "v": [1], "id": "tt1"}),
        ("/api/v1/anime?sort=mal_score", {"v": "abc", "id": 1}),
        ("/api/v1/anime?sort=popularity", {"v": {}, "id": 1}),
        ("/api/v1/anime?sort=popularity", {"v": 5, "id": 10**30}),
        ("/api/v1/anime/trending?limit=5", {"v": 10**30, "id": 1, "e": 1}),
    ],
)
async def test_bad_cursor_values_are_refused(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], path: str, cursor: dict[str, Any]
) -> None:
    res = await async_client.get(f"{path}&cursor={encode_cursor(cursor)}", headers=user_headers)
    assert res.status_code == 400, res.text


async def test_for_you_shows_only_titles_checked_for_anime(
    db_session: AsyncSession, sample_user: User
) -> None:
    """AN-SEG-1: a title TMDB didn't answer for is left out, and checked at the next visit."""
    for_you_recs_cache.clear()
    for number in range(1, 5):
        media = Media(kind="movie", title=f"Seen {number}", tmdb_id=number)
        db_session.add(media)
        await db_session.flush()
        db_session.add(
            LibraryEntry(user_id=sample_user.id, media_id=media.id, status="completed")
        )
    await db_session.commit()
    down = {901}

    async def details(_kind: str, tmdb_id: int, **_: Any) -> dict[str, Any]:
        if tmdb_id in down:
            raise TmdbApiError("down")
        keywords = [{"id": 210024, "name": "anime"}] if tmdb_id == 902 else []
        return {"id": tmdb_id, "external_ids": {}, "keywords": {"keywords": keywords}}

    # More candidates than are looked up: limit + 10
    results = [{"id": i, "title": f"New {i}", "genre_ids": [18]} for i in range(901, 931)]
    client = MagicMock()
    client.fetch_recommendations = AsyncMock(return_value={"results": results})
    client.fetch_upstream_list_page = AsyncMock(return_value={"results": []})
    client.fetch_details = AsyncMock(side_effect=details)

    async def ids() -> set[int]:
        response = await get_screen_recommendations(
            db_session, "movie", user_id=sample_user.id, limit=15, tmdb_client=client
        )
        return {item.tmdb_id for item in response.items}

    checked = set(range(903, 926))
    first = await ids()
    assert len(first) == 15
    assert first <= checked
    down.clear()
    assert 901 in await ids()
    client.fetch_recommendations.reset_mock()
    await ids()
    client.fetch_recommendations.assert_not_awaited()  # now it is complete, and kept


async def test_comparison_hides_adult_entries_like_the_detail_page(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_user: User,
    session_factory: async_sessionmaker[AsyncSession],
    sample_catalog_media: dict[str, Media],
) -> None:
    anime = sample_catalog_media["anime"]
    async with session_factory() as session:
        await session.execute(update(AnimeEntry).values(is_adult=True))
        await session.commit()

    async def statuses() -> set[int]:
        base = f"/api/v1/anime/{anime.anilist_id}"
        return {
            (await async_client.get(path, headers=user_headers)).status_code
            for path in (base, f"{base}/tmdb-comparison")
        }

    assert await statuses() == {404}
    async with session_factory() as session:  # what the user tracks stays visible
        session.add(LibraryEntry(user_id=sample_user.id, media_id=anime.id, status="completed"))
        await session.commit()
    assert await statuses() == {200}


async def test_actor_page_leaves_out_shows_mapped_to_anime(db_session: AsyncSession) -> None:
    for tmdb_id in (11, 12):
        db_session.add(
            AniBridgeMapping(
                source_provider="anilist",
                source_id=tmdb_id,
                source_descriptor=f"anilist:{tmdb_id}",
                source_range_raw="1-12",
                source_start=1,
                target_provider="tmdb_show",
                target_id=tmdb_id,
                target_scope="s1",
                target_descriptor=f"tmdb_show:{tmdb_id}:s1",
                target_range_raw="1-12",
                target_segments=[],
            )
        )
    db_session.add(TmdbOverride(tmdb_id=12, kind="tv", action="force_show"))
    await db_session.flush()
    cast = [
        {"media_type": kind, "id": tmdb_id, "name": "X", "title": "X", "character": "Y"}
        for kind, tmdb_id in (("tv", 10), ("tv", 11), ("tv", 12), ("movie", 11))
    ]
    client = MagicMock()
    client.fetch_person_details = AsyncMock(
        return_value={"id": 1, "name": "Actor", "combined_credits": {"cast": cast}}
    )
    person = await get_person_detail(db_session, 1, tmdb_client=client)
    assert person is not None
    assert {(c.kind, c.tmdb_id) for c in person.credits} == {("tv", 10), ("tv", 12), ("movie", 11)}


async def test_poster_score_is_of_the_right_kind(db_session: AsyncSession) -> None:
    """A movie and a show can have the same TMDB number."""
    for kind, score in (("movie", 5.0), ("tv", 9.0)):
        media = Media(kind=kind, title=kind, tmdb_id=7)
        db_session.add(media)
        await db_session.flush()
        db_session.add(
            Movie(media_id=media.id, tmdb_id=7, title="M", vote_average=score)
            if kind == "movie"
            else Show(media_id=media.id, tmdb_id=7, name="S", vote_average=score)
        )
    await db_session.flush()
    client = MagicMock()
    client.find_by_external_id = AsyncMock(
        return_value={"movie_results": [{"id": 7, "genre_ids": []}]}
    )
    client.fetch_details = AsyncMock(return_value={"keywords": {"keywords": []}})
    db_session.add(
        ImdbTmdbMap(tconst="tt0000009", tmdb_id=7, tmdb_kind="movie", checked_at=NOON)
    )
    await db_session.flush()
    posters = await resolve_imdb_posters(
        db_session, ["tt0000009"], section="movie", tmdb_client=client
    )
    assert posters["tt0000009"].tmdb_vote_average == 5.0


async def test_two_requests_at_once_make_one_favourites_list(
    session_factory: async_sessionmaker[AsyncSession], sample_user: User
) -> None:
    async with session_factory() as session:
        await session.execute(delete(List))
        await session.commit()

    async def open_lists() -> uuid.UUID:
        async with session_factory() as session:
            favourites = await get_or_create_favourites_list(session, sample_user.id)
            await asyncio.sleep(0.05)
            await session.commit()
            return favourites.id

    assert len(set(await asyncio.gather(*(open_lists() for _ in range(4))))) == 1


def test_zip_with_many_folders_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "many.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for number in range(1001):
            archive.writestr(f"{number}/", "")
    with pytest.raises(InvalidUploadArchiveError, match="1001"):
        validate_archive_on_disk(path, source="trakt", original_filename="many.zip")


async def test_blank_development_email_is_no_user(async_client: httpx.AsyncClient) -> None:
    res = await async_client.get("/api/v1/me", headers={"X-Dev-Auth-Email": "  "})
    assert res.status_code == 401


def test_restore_test_covers_every_excluded_table() -> None:
    backup = Path(__file__).resolve().parents[3] / "backup"
    pattern = r'--exclude-table-data="?(\w+)"? '
    excluded = set(re.findall(pattern, (backup / "backup.sh").read_text()))
    loop = (backup / "restore_test.sh").read_text().split("for cat_tbl in ")[1].split("; do")[0]
    assert len(excluded) == 16
    assert excluded <= set(loop.split())
