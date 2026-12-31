"""Anime in Trakt exports is saved on AniList entries (I-10, AN-SEG-4)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.anime.models import AnimeEntry
from app.catalog.anibridge import AniBridgeMapping, parse_range_spec, parse_single_range
from app.catalog.exceptions import AnimeSegregationError
from app.catalog.models import Media
from app.imports.mal import ParsedMalAnimeItem, ParsedMalExport
from app.imports.mal_reconciler import reconcile_mal_export
from app.imports.schemas import ImportCounts, ImportReport
from app.imports.trakt import parse_trakt_file
from app.imports.trakt_reconciler import reconcile_trakt_export
from app.screen.models import Show, TmdbOverride
from app.screen.service import TmdbNotFoundError
from app.tracking.models import LibraryEntry, ListItem, Rating, WatchEvent
from app.users.models import List, User

pytestmark = pytest.mark.docker

WALLS, RUNNING, DOUBLE, HALF, CLASH = 5001, 5002, 5003, 5004, 5005
FILM, TWO_FILMS = 6001, 6002
#: AniList ID -> (episodes, status)
ENTRIES: dict[int, tuple[int | None, str]] = {
    101: (25, "FINISHED"),
    102: (12, "FINISHED"),
    103: (12, "FINISHED"),
    104: (10, "FINISHED"),
    105: (3, "FINISHED"),
    110: (None, "RELEASING"),
    120: (12, "FINISHED"),
    130: (2, "FINISHED"),
    140: (3, "FINISHED"),
    141: (3, "FINISHED"),
    150: (1, "FINISHED"),
}
MAPPINGS = [
    (f"tmdb_show:{WALLS}:s1", "1-25", "anilist:101", "1-25"),
    (f"tmdb_show:{WALLS}:s2", "1-12", "anilist:102", "1-12"),
    (f"tmdb_show:{WALLS}:s3", "1-12", "anilist:103", "1-12"),
    (f"tmdb_show:{WALLS}:s3", "13-22", "anilist:104", "1-10"),
    ("anilist:104", "1-10", f"tmdb_show:{WALLS}:s3", "13-22"),
    ("anilist:105", "1-3", f"tmdb_show:{WALLS}:s0", "1-3"),
    ("anilist:110", "1-", f"tmdb_show:{RUNNING}:s1", "1-"),
    (f"tmdb_show:{DOUBLE}:s1", "1-6", "anilist:120", "1-12|2"),
    (f"tmdb_show:{HALF}:s1", "1-4", "anilist:130", "1-2|2"),
    (f"tmdb_show:{CLASH}:s1", "1-3", "anilist:140", "1-3"),
    (f"tmdb_show:{CLASH}:s1", "1-3", "anilist:141", "1-3"),
    ("anilist:150", "1", f"tmdb_movie:{FILM}", "1"),
    (f"tmdb_movie:{FILM}", "1", "anilist:150", "1"),
    (f"tmdb_movie:{TWO_FILMS}", "1", "anilist:140", "1"),
    (f"tmdb_movie:{TWO_FILMS}", "1", "anilist:141", "1"),
    # Other providers of the same entry must not be mistaken for TMDB shows
    ("anilist:101", "1-25", f"tvdb_show:{CLASH}:s1", "1-25"),
]


class NoTmdb:
    """TMDB knows every title as anime; mapped shows must not even be looked up."""

    def __init__(self) -> None:
        self.asked: list[int] = []

    async def fetch_details(self, kind: str, tmdb_id: int, **_: Any) -> dict[str, Any]:
        self.asked.append(tmdb_id)
        raise AnimeSegregationError("anime")


def _mapping(source: str, source_range: str, target: str, target_range: str) -> AniBridgeMapping:
    def split(descriptor: str) -> tuple[str, int, str | None]:
        provider, number, *scope = descriptor.split(":")
        return provider, int(number), scope[0] if scope else None

    single, spec = parse_single_range(source_range), parse_range_spec(target_range)
    assert single and spec
    (s_provider, s_id, s_scope), (t_provider, t_id, t_scope) = split(source), split(target)
    return AniBridgeMapping(
        source_provider=s_provider, source_id=s_id, source_scope=s_scope, source_descriptor=source,
        target_provider=t_provider, target_id=t_id, target_scope=t_scope, target_descriptor=target,
        source_range_raw=source_range, target_range_raw=target_range,
        source_start=single.start, source_end=single.end,
        target_segments=[segment.to_dict() for segment in spec[0]], ratio=spec[1],
    )


@pytest.fixture
async def anime(db_session: AsyncSession) -> dict[int, uuid.UUID]:
    """Store the anime entries and their mappings; return {anilist_id: media_id}."""
    media = {
        number: Media(
            id=uuid.uuid4(), kind="anime", title=f"Anime {number}", anilist_id=number,
            mal_id=number + 10000,
        )
        for number in ENTRIES
    }
    db_session.add_all(media.values())
    await db_session.flush()
    for number, (episodes, status) in ENTRIES.items():
        db_session.add(
            AnimeEntry(
                media_id=media[number].id, anilist_id=number, mal_id=number + 10000,
                anilist_url=f"https://anilist.co/anime/{number}", title_english=f"Anime {number}",
                format="TV", status=status, episodes=episodes, start_date="2015-01-01",
                is_adult=False,
            )
        )
    db_session.add_all(_mapping(*row) for row in MAPPINGS)
    await db_session.commit()
    return {number: row.id for number, row in media.items()}


def _show(tmdb_id: int) -> dict[str, Any]:
    return {"title": f"Show {tmdb_id}", "ids": {"tmdb": tmdb_id}}


def _play(tmdb_id: int, season: int, episode: int, day: int = 1) -> dict[str, Any]:
    return {
        "watched_at": f"2024-03-{day:02}T20:00:00Z",
        "show": _show(tmdb_id),
        "episode": {"season": season, "number": episode},
    }


class Importer:
    """Imports Trakt and MAL data for one user."""

    def __init__(
        self, factory: async_sessionmaker[AsyncSession], user_id: uuid.UUID, folder: Path
    ) -> None:
        self.factory = factory
        self.user_id = user_id
        self.file = folder / "export.json"
        self.tmdb = NoTmdb()

    async def trakt(self, **data: Any) -> tuple[ImportCounts, ImportReport]:
        self.file.write_text(json.dumps(data))
        parsed = parse_trakt_file(self.file, original_filename="export.json")
        async with self.factory() as session:
            result = await reconcile_trakt_export(
                session, self.user_id, parsed, tmdb_client=self.tmdb  # type: ignore[arg-type]
            )
            await session.commit()
        return result

    async def mal(self, anilist_id: int, watched: int, **extra: Any) -> ImportCounts:
        item = ParsedMalAnimeItem(
            **{
                "mal_id": anilist_id + 10000,
                "title": "x",
                "watched_episodes": watched,
                "start_date": None,
                "finish_date": None,
                "score": None,
                "status": "watching",
                "times_watched": 0,
                "notes": None,
                **extra,
            }
        )
        async with self.factory() as session:
            counts, _ = await reconcile_mal_export(
                session, self.user_id, ParsedMalExport(items=[item])
            )
            await session.commit()
        return counts

    async def watches(self) -> list[tuple[int, int | None, str | None, str]]:
        """Return (AniList ID, episode, date, source) of every stored watch."""
        async with self.factory() as session:
            rows = await session.execute(
                select(
                    Media.anilist_id, WatchEvent.season_number, WatchEvent.episode_number,
                    WatchEvent.watched_at, WatchEvent.source,
                )
                .join(Media, Media.id == WatchEvent.media_id)
                .order_by(Media.anilist_id, WatchEvent.episode_number, WatchEvent.watched_at)
            )
            result = []
            for anilist_id, season, episode, watched_at, source in rows:
                assert season is None
                date = watched_at and watched_at.astimezone(UTC).strftime("%m-%d %H:%M")
                result.append((anilist_id, episode, date, source))
            return result

    async def statuses(self) -> dict[int, str]:
        async with self.factory() as session:
            rows = await session.execute(
                select(Media.anilist_id, LibraryEntry.status).join(
                    Media, Media.id == LibraryEntry.media_id
                )
            )
            return {anilist_id: status for anilist_id, status in rows}


@pytest.fixture
def importer(
    session_factory: async_sessionmaker[AsyncSession], sample_user: User, tmp_path: Path,
) -> Importer:
    return Importer(session_factory, sample_user.id, tmp_path)


async def test_episodes_land_on_their_anilist_entry(
    importer: Importer, anime: dict[int, uuid.UUID]
) -> None:
    export = {
        "history": [
            _play(WALLS, 1, 1), _play(WALLS, 2, 2), _play(WALLS, 3, 12), _play(WALLS, 0, 1),
            *(_play(WALLS, 3, number) for number in range(13, 23)),
            _play(RUNNING, 1, 812),
        ]
    }
    counts, report = await importer.trakt(**export)
    assert counts.anime_skipped == 0 and not report.warnings and not report.anime_skipped
    expected = [
        (101, 1), (102, 2), (103, 12), *((104, number) for number in range(1, 11)), (105, 1),
        (110, 812),
    ]
    watches = await importer.watches()
    assert [row[:2] for row in watches] == expected
    assert await importer.statuses() == {
        101: "watching", 102: "watching", 103: "watching", 104: "completed", 105: "watching",
        110: "watching",
    }
    assert importer.tmdb.asked == []
    async with importer.factory() as session:
        assert await session.scalar(select(func.count()).select_from(Show)) == 0

    again, _ = await importer.trakt(**export)
    assert (again.imported, again.updated) == (0, 0)
    assert await importer.watches() == watches


async def test_split_and_combined_episodes(
    importer: Importer, anime: dict[int, uuid.UUID]
) -> None:
    export = {
        "history": [
            _play(DOUBLE, 1, 2),
            # Only the first part of episode 1, both parts of episode 2 on different days
            _play(HALF, 1, 1), _play(HALF, 1, 3, day=1), _play(HALF, 1, 4, day=2),
        ]
    }
    counts, _ = await importer.trakt(**export)
    assert counts.anime_skipped == 0
    assert await importer.watches() == [
        (120, 3, "03-01 20:00", "trakt"),
        (120, 4, "03-01 20:00", "trakt"),
        (130, 2, "03-02 20:00", "trakt"),
    ]


async def test_what_has_no_exact_match_is_reported(
    importer: Importer, anime: dict[int, uuid.UUID], sample_catalog_media: dict[str, Media]
) -> None:
    tv = sample_catalog_media["tv"]
    assert tv.tmdb_id
    counts, report = await importer.trakt(
        history=[
            _play(WALLS, 1, 26), _play(WALLS, 1, 27), _play(WALLS, 1, 26, day=2),
            _play(CLASH, 1, 1), _play(777, 1, 1), _play(tv.tmdb_id, 1, 1),
            {"watched_at": "2024-03-01T20:00:00Z", "movie": {"title": "Film", "ids": {"tmdb": 9}}},
        ],
        ratings=[
            {"rating": 9, "rated_at": "2024-03-01T20:00:00Z", "show": _show(WALLS)},
            {
                "rating": 8, "rated_at": "2024-03-01T20:00:00Z",
                "show": _show(WALLS), "season": {"number": 3},
            },
        ],
    )
    assert {(e.title, e.field, e.reason) for e in report.anime_skipped} == {
        ("Show 5001", "S1E26, S1E27", "No matching AniList episode"),
        ("Show 5001", "rating", "Split into 4 entries on AniList"),
        ("Show 5001", "season 3 rating", "Split into 2 entries on AniList"),
        ("Show 5005", "S1E1", "Matches several AniList episodes"),
        ("Show 777", "S1E1", "No matching AniList episode"),
        ("Film", "watched", "No matching AniList entry"),
    }
    assert counts.anime_skipped == report.anime_skipped_count == 7
    assert len(report.warnings) == 1 and "7 anime item(s)" in report.warnings[0]
    async with importer.factory() as session:
        assert (await session.scalars(select(WatchEvent.media_id))).all() == [tv.id]
        assert (await session.scalars(select(Rating.id))).all() == []


async def test_anime_movies_are_saved_on_their_entry(
    importer: Importer, anime: dict[int, uuid.UUID]
) -> None:
    def film(tmdb_id: int, **extra: Any) -> dict[str, Any]:
        return {"movie": {"title": f"Film {tmdb_id}", "ids": {"tmdb": tmdb_id}}, **extra}

    counts, report = await importer.trakt(
        history=[
            film(FILM, watched_at="2024-03-01T20:00:00Z"),
            film(TWO_FILMS, watched_at="2024-03-02T20:00:00Z"),
        ],
        ratings=[film(FILM, rating=9, rated_at="2024-03-01T20:00:00Z")],
    )
    assert await importer.watches() == [(150, 1, "03-01 20:00", "trakt")]
    assert await importer.statuses() == {150: "completed"}
    async with importer.factory() as session:
        rating = (await session.scalars(select(Rating))).one()
        assert (rating.media_id, rating.episode_number, rating.rating) == (anime[150], None, 9)
    assert [(e.title, e.reason) for e in report.anime_skipped] == [
        ("Film 6002", "No matching AniList entry")
    ]
    assert counts.anime_skipped == 1


async def test_ratings_of_single_entries(
    importer: Importer, anime: dict[int, uuid.UUID]
) -> None:
    def rating(value: int, tmdb_id: int, **position: Any) -> dict[str, Any]:
        rated_at = "2024-03-01T20:00:00Z"
        return {"rating": value, "rated_at": rated_at, "show": _show(tmdb_id), **position}

    await importer.trakt(
        ratings=[
            rating(9, RUNNING),
            rating(8, WALLS, season={"number": 2}),
            rating(7, WALLS, episode={"season": 3, "number": 14}),
        ]
    )
    async with importer.factory() as session:
        rows = await session.execute(
            select(Media.anilist_id, Rating.season_number, Rating.episode_number, Rating.rating)
            .join(Media, Media.id == Rating.media_id)
            .order_by(Media.anilist_id)
        )
        assert [tuple(row) for row in rows] == [(102, None, None, 8), (104, None, 2, 7),
                                                (110, None, None, 9)]


@pytest.mark.parametrize("first", ["mal", "trakt"])
async def test_trakt_and_mal_describe_the_same_watches(
    importer: Importer, anime: dict[int, uuid.UUID], first: str
) -> None:
    """MAL knows a day at most: whatever comes first, each episode is watched once."""
    history = [_play(HALF, 1, 2, day=3), *(_play(WALLS, 2, n, day=n) for n in range(1, 13))]

    async def mal() -> ImportCounts:
        # The list was updated the morning after the last episode
        return await importer.mal(
            102, 12, status="completed",
            start_date=datetime(2024, 3, 1, 11, tzinfo=UTC),
            finish_date=datetime(2024, 3, 13, 11, tzinfo=UTC),
        )

    if first == "mal":
        await mal()
    await importer.trakt(history=history)
    if first == "trakt":
        await mal()

    expected = [(102, n, f"03-{n:02} 20:00", "trakt") for n in range(1, 13)]
    expected.append((130, 1, "03-03 20:00", "trakt"))
    assert await importer.watches() == expected
    assert (await importer.statuses())[102] == "completed"

    counts = await mal()
    again, _ = await importer.trakt(history=history)
    assert counts.imported == counts.updated == again.imported == again.updated == 0
    assert await importer.watches() == expected


async def test_rewatches_from_mal_and_trakt(
    importer: Importer, anime: dict[int, uuid.UUID]
) -> None:
    await importer.mal(130, 2, status="completed", times_watched=2)
    plays = [_play(HALF, 1, 2, day=9), _play(HALF, 1, 2, day=5)]
    await importer.trakt(history=plays)
    expected = [
        (130, 1, "03-05 20:00", "trakt"), (130, 1, "03-09 20:00", "trakt"), (130, 1, None, "mal"),
        *[(130, 2, None, "mal")] * 3,
    ]
    assert await importer.watches() == expected
    await importer.mal(130, 2, status="completed", times_watched=2)
    await importer.trakt(history=plays)
    assert await importer.watches() == expected


async def test_watched_summary_fills_dates(
    importer: Importer, anime: dict[int, uuid.UUID]
) -> None:
    await importer.mal(102, 2)
    episodes = [{"number": n, "last_watched_at": f"2024-03-0{n}T20:00:00Z"} for n in (1, 2, 3)]
    summary = {"show": _show(WALLS), "seasons": [{"number": 2, "episodes": episodes}]}
    await importer.trakt(watched=[summary])
    assert await importer.watches() == [
        (102, n, f"03-0{n} 20:00", "trakt") for n in (1, 2, 3)
    ]


async def test_watchlist_and_lists_use_the_first_entry(
    importer: Importer, anime: dict[int, uuid.UUID]
) -> None:
    listed = {"listed_at": "2024-02-01T20:00:00Z", "show": _show(WALLS)}
    lists = [{"name": "Best", "items": [listed, {"show": _show(CLASH)}]}]
    _, report = await importer.trakt(watchlist=[listed], lists=lists)
    assert await importer.statuses() == {101: "plan_to_watch"}
    async with importer.factory() as session:
        items = select(ListItem.media_id).join(List, List.id == ListItem.list_id)
        assert (await session.scalars(items.where(List.name == "Best"))).all() == [anime[101]]
    assert [(e.title, e.field) for e in report.anime_skipped] == [("Show 5005", 'list "Best"')]

    # Listed again after watching the first season: that season stays Completed
    await importer.trakt(history=[_play(WALLS, 1, n) for n in range(1, 26)])
    later = {**listed, "listed_at": "2099-01-01T00:00:00Z"}
    await importer.trakt(watchlist=[later])
    assert (await importer.statuses())[101] == "completed"


async def test_show_forced_to_tv_stays_tv(
    importer: Importer, anime: dict[int, uuid.UUID], sample_catalog_media: dict[str, Media]
) -> None:
    tv = sample_catalog_media["tv"]
    assert tv.tmdb_id
    async with importer.factory() as session:
        session.add(_mapping(f"tmdb_show:{tv.tmdb_id}:s1", "1-2", "anilist:101", "1-2"))
        session.add(TmdbOverride(kind="tv", tmdb_id=tv.tmdb_id, action="force_show"))
        await session.commit()
    await importer.trakt(history=[_play(tv.tmdb_id, 1, 1)])
    async with importer.factory() as session:
        event = (await session.scalars(select(WatchEvent))).one()
    assert (event.media_id, event.season_number, event.episode_number) == (tv.id, 1, 1)


async def test_without_mappings_nothing_is_guessed(importer: Importer) -> None:
    counts, report = await importer.trakt(history=[_play(WALLS, 1, 1)])
    assert (counts.imported, counts.anime_skipped) == (0, 1)
    # Not "add them by hand": the sync brings most of them
    assert len(report.warnings) == 1
    assert "AniBridge sync" in report.warnings[0] and "by hand" not in report.warnings[0]


async def test_title_missing_on_tmdb_is_reported(
    importer: Importer, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def not_found(*_: object, **__: object) -> None:
        raise TmdbNotFoundError("TMDB resource not found: /movie/42")

    monkeypatch.setattr("app.imports.titles.ensure_stored", not_found)
    movie = {"title": "Lost Film", "ids": {"tmdb": 42}}
    counts, report = await importer.trakt(
        history=[{"watched_at": "2024-05-01T19:00:00.000Z", "type": "movie", "movie": movie}]
    )
    assert (counts.imported, counts.unmatched) == (0, 1)
    assert [(e.title, e.reason) for e in report.unmatched] == [("Lost Film", "Not found on TMDB")]


async def test_lists_with_the_same_name(
    session_factory: async_sessionmaker[AsyncSession],
    sample_user: User,
    anime: dict[int, uuid.UUID],
    tmp_path: Path,
) -> None:
    """The oldest one gets the titles; the import doesn't fail."""
    async with session_factory() as session:
        lists = [
            List(
                user_id=sample_user.id, name="Horror", kind="custom",
                created_at=datetime(2026, month, 1, tzinfo=UTC),
            )
            for month in (2, 1)
        ]
        session.add_all(lists)
        await session.commit()
    film = {"title": "Film", "year": 2020, "ids": {"tmdb": FILM}}
    await Importer(session_factory, sample_user.id, tmp_path).trakt(
        lists=[{"name": "Horror", "items": [{"type": "movie", "movie": film}]}]
    )
    async with session_factory() as session:
        rows = (await session.execute(select(ListItem.list_id, ListItem.media_id))).all()
    assert [tuple(row) for row in rows] == [(lists[1].id, anime[150])]
