"""Video games: Discover, Trending, search, detail page and storage (PRD S-11 to S-13)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.schemas import TitleCardItem, TitlePageResponse
from app.catalog.service import Media, get_or_create_title, parse_external_id
from app.core.db import async_session_maker
from app.core.pagination import decode_position, encode_cursor
from app.core.upstream import KeyStatus
from app.games.client import (
    SEARCH_GAME_TYPES,
    STANDALONE_GAME_TYPES,
    GameData,
    IgdbClient,
    IgdbNotConfiguredError,
    base_conditions,
    clean_search,
    close_igdb_client,
    cover_url,
    get_igdb_client,
    id_list,
)
from app.games.matching import NoGameMatchError, find_platform, match_game
from app.games.models import Game
from app.games.schemas import (
    GameDetailResponse,
    GameFilterOption,
    GameFiltersResponse,
    GameSort,
    GameTimeToBeatResponse,
)
from app.tracking.queries import (
    fetch_followed_media_ids,
    fetch_library_game_ids,
    fetch_statuses_by_external_id,
    is_tracked,
)

logger = logging.getLogger(__name__)

__all__ = [
    "GameData",
    "IgdbClient",
    "NoGameMatchError",
    "check_igdb_keys",
    "close_igdb_client",
    "cover_url",
    "ensure_stored",
    "find_game_by_title",
    "find_platform",
    "get_game_detail",
    "get_game_filters",
    "get_summaries_by_media_ids",
    "get_time_to_beat",
    "is_game_unreleased",
    "list_games",
    "run_game_refresh",
    "store_game",
]

PAGE_SIZE = 24
MIN_RATINGS_FOR_SCORE_SORT = 20
REFRESH_AFTER = timedelta(days=7)
REFRESH_BATCH_SIZE = 200
MAX_OFFSET = 10_000

_SORTS: dict[GameSort, tuple[str, str]] = {
    "popularity": ("total_rating_count desc", "total_rating_count != null"),
    "rating": ("total_rating desc", f"total_rating_count >= {MIN_RATINGS_FOR_SCORE_SORT}"),
    "newest": ("first_release_date desc", "first_release_date != null"),
    "anticipated": ("hypes desc", "hypes != null"),
}


def _timestamp(day: date) -> int:
    return int((day - date(1970, 1, 1)).total_seconds())


def _today() -> date:
    return datetime.now(UTC).date()


def is_unreleased(release_date: date | None) -> bool:
    """Games without a date count as released: IGDB doesn't know every date."""
    return release_date is not None and release_date > _today()


def _discover_conditions(
    *,
    show_adult: bool,
    genres: Sequence[int],
    platforms: Sequence[int],
    year_from: int | None,
    year_to: int | None,
    min_rating: float | None,
    hide_unreleased: bool,
    sort_by: GameSort,
) -> list[str]:
    tomorrow = _timestamp(_today() + timedelta(days=1))
    conditions = [*base_conditions(STANDALONE_GAME_TYPES, show_adult), _SORTS[sort_by][1]]
    if genres:
        conditions.append(f"genres = {id_list(genres)}")
    if platforms:
        conditions.append(f"platforms = {id_list(platforms)}")
    if year_from is not None:
        conditions.append(f"first_release_date >= {_timestamp(date(year_from, 1, 1))}")
    if year_to is not None:
        conditions.append(f"first_release_date < {_timestamp(date(year_to + 1, 1, 1))}")
    if min_rating is not None:
        conditions.append(f"total_rating >= {round(min_rating * 10)}")
    if hide_unreleased:
        conditions.append(f"first_release_date < {tomorrow}")
    if sort_by == "anticipated":
        conditions.append(f"first_release_date >= {tomorrow}")
    return conditions


async def list_games(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    mode: Literal["discover", "trending", "search"] = "discover",
    q: str | None = None,
    show_adult: bool = False,
    genres: Sequence[int] = (),
    platforms: Sequence[int] = (),
    year_from: int | None = None,
    year_to: int | None = None,
    min_rating: float | None = None,
    hide_unreleased: bool = False,
    exclude_statuses: Sequence[str] = (),
    sort_by: GameSort = "popularity",
    cursor: str | None = None,
    client: IgdbClient | None = None,
) -> TitlePageResponse:
    """Return one page of Discover, Trending or search results."""
    api = client or get_igdb_client()
    offset = min(decode_position(cursor, "offset"), MAX_OFFSET)
    hidden = await fetch_library_game_ids(session, user_id, exclude_statuses)

    if mode == "trending":
        hidden_ids = set(hidden)
        visible = [
            game
            for game in await api.fetch_trending()
            if (show_adult or not game.is_adult)
            and game.igdb_id not in hidden_ids
            and not (hide_unreleased and is_unreleased(game.first_release_date))
        ]
        games = visible[offset : offset + PAGE_SIZE]
        has_more = len(visible) > offset + PAGE_SIZE
    else:
        text = clean_search(q or "")
        if mode == "search" and not text:
            return TitlePageResponse()
        if mode == "search":
            conditions = base_conditions(SEARCH_GAME_TYPES, show_adult)
        else:
            conditions = _discover_conditions(
                show_adult=show_adult,
                genres=genres,
                platforms=platforms,
                year_from=year_from,
                year_to=year_to,
                min_rating=min_rating,
                hide_unreleased=hide_unreleased,
                sort_by=sort_by,
            )
        if hidden:
            conditions.append(f"id != {id_list(hidden)}")
        page = await api.fetch_games(
            conditions,
            search=text if mode == "search" else None,
            sort=None if mode == "search" else _SORTS[sort_by][0],
            limit=PAGE_SIZE,
            offset=offset,
        )
        games = [game for game in page if show_adult or not game.is_adult]
        has_more = len(page) == PAGE_SIZE and offset + PAGE_SIZE <= MAX_OFFSET

    statuses = await fetch_statuses_by_external_id(
        session, user_id, "game", [str(g.igdb_id) for g in games]
    )
    return TitlePageResponse(
        items=[
            TitleCardItem(
                kind="game",
                external_id=str(g.igdb_id),
                title=g.title,
                subtitle=", ".join(g.developers[:2]) or None,
                release_year=g.first_release_date.year if g.first_release_date else None,
                poster_path=cover_url(g.cover_image_id),
                score=round(g.rating / 10, 1) if g.rating else None,
                is_unreleased=is_unreleased(g.first_release_date),
                library_status=statuses.get(str(g.igdb_id)),
            )
            for g in games
        ],
        next_cursor=encode_cursor({"offset": offset + PAGE_SIZE}) if has_more else None,
    )


async def check_igdb_keys() -> KeyStatus:
    """Ask IGDB if the keys work (Admin page)."""
    return await get_igdb_client().check_key()


async def get_game_filters(client: IgdbClient | None = None) -> GameFiltersResponse:
    """Return the genres and platforms offered in Discover."""
    genres, platforms = await (client or get_igdb_client()).fetch_filters()
    return GameFiltersResponse(
        genres=[GameFilterOption(id=i, name=name) for i, name in genres],
        platforms=[GameFilterOption(id=i, name=name) for i, name in platforms],
    )


def _values(data: GameData) -> dict[str, Any]:
    return {
        "title": data.title,
        "summary": data.summary,
        "first_release_date": data.first_release_date,
        "genres": list(data.genres),
        "platforms": list(data.platforms),
        "developers": list(data.developers),
        "cover_image_id": data.cover_image_id,
        "rating": data.rating,
        "rating_count": data.rating_count,
        "is_adult": data.is_adult,
        "url": data.url,
        "fetched_at": datetime.now(UTC),
    }


async def is_game_unreleased(session: AsyncSession, media_id: uuid.UUID) -> bool:
    """Return True if a stored game has a release date in the future."""
    release_date = await session.scalar(
        select(Game.first_release_date).where(Game.media_id == media_id)
    )
    return is_unreleased(release_date)


async def _store(session: AsyncSession, media: Media, data: GameData) -> None:
    values = _values(data)
    await session.execute(
        pg_insert(Game)
        .values(media_id=media.id, igdb_id=data.igdb_id, **values)
        .on_conflict_do_update(index_elements=[Game.media_id], set_=values)
    )
    media.title = data.title
    media.release_year = data.first_release_date.year if data.first_release_date else None
    await session.flush()


async def ensure_stored(
    session: AsyncSession, media: Media, *, client: IgdbClient | None = None
) -> None:
    """Store the details of a game that enters a library, list, rating or history."""
    if await session.get(Game, media.id) is not None or media.igdb_id is None:
        return
    await _store(session, media, await (client or get_igdb_client()).fetch_game(media.igdb_id))


async def find_game_by_title(
    title: str, platform: str | None, *, client: IgdbClient | None = None
) -> tuple[GameData, str | None]:
    """Find a game for an import, with a note for the report if several had this title.

    Raises NoGameMatchError if none fits or the choice is unclear.
    """
    return await match_game(client or get_igdb_client(), title, platform)


async def store_game(session: AsyncSession, data: GameData) -> Media:
    """Store a game that an import adds to a library and return its identity row."""
    media = await get_or_create_title(session, "game", str(data.igdb_id), title=data.title)
    await _store(session, media, data)
    return media


async def get_game_detail(
    session: AsyncSession, external_id: str, *, client: IgdbClient | None = None
) -> GameDetailResponse:
    """Return a stored game from the database, any other one from IGDB."""
    igdb_id = int(parse_external_id("game", external_id))
    game = (
        await session.execute(select(Game).where(Game.igdb_id == igdb_id))
    ).scalar_one_or_none()
    if game is None:
        data = await (client or get_igdb_client()).fetch_game(igdb_id)
        release = data.first_release_date
        media = await get_or_create_title(
            session,
            "game",
            external_id,
            title=data.title,
            release_year=release.year if release else None,
        )
        # Only for this response: a game is stored when someone tracks it
        game = Game(media_id=media.id, igdb_id=igdb_id, **_values(data))
    return GameDetailResponse(
        media_id=game.media_id,
        external_id=str(game.igdb_id),
        title=game.title,
        summary=game.summary,
        release_date=game.first_release_date,
        release_year=game.first_release_date.year if game.first_release_date else None,
        is_unreleased=is_unreleased(game.first_release_date),
        genres=game.genres,
        platforms=game.platforms,
        developers=game.developers,
        poster_path=cover_url(game.cover_image_id),
        score=round(float(game.rating) / 10, 1) if game.rating else None,
        rating_count=game.rating_count,
        source_url=game.url,
    )


async def get_time_to_beat(
    external_id: str, *, client: IgdbClient | None = None
) -> GameTimeToBeatResponse:
    """Return how long a game takes on average (never stored)."""
    igdb_id = int(parse_external_id("game", external_id))
    times = await (client or get_igdb_client()).fetch_time_to_beat(igdb_id)
    return GameTimeToBeatResponse(
        hastily=times.hastily,
        normally=times.normally,
        completely=times.completely,
        count=times.count,
    )


async def get_summaries_by_media_ids(
    session: AsyncSession, media_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
    """Return title, year, cover and 18+ flag of stored games."""
    if not media_ids:
        return {}
    rows = (await session.execute(select(Game).where(Game.media_id.in_(media_ids)))).scalars()
    return {
        g.media_id: {
            "title": g.title,
            "release_year": g.first_release_date.year if g.first_release_date else None,
            "poster_path": cover_url(g.cover_image_id),
            "is_adult": g.is_adult,
        }
        for g in rows
    }


async def run_game_refresh(
    job_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    client: IgdbClient | None = None,
) -> dict[str, int]:
    """Refresh stored games: followed and unreleased ones daily, others weekly.

    Tracked games without stored details (after a backup restore) are fetched again.
    """
    maker = session_factory or async_session_maker
    api = client or get_igdb_client()
    async with maker() as session:
        followed = await fetch_followed_media_ids(session)
        due = list(
            await session.scalars(
                select(Media.igdb_id)
                .outerjoin(Game, Game.media_id == Media.id)
                .where(
                    Media.kind == "game",
                    or_(
                        and_(Game.media_id.is_(None), is_tracked(Media.id)),
                        Game.fetched_at < datetime.now(UTC) - REFRESH_AFTER,
                        Game.first_release_date > _today(),
                        Media.id.in_(followed),
                    ),
                )
                .order_by(Media.igdb_id)
            )
        )

    refreshed = failed = 0
    for start in range(0, len(due), REFRESH_BATCH_SIZE):
        batch = [igdb_id for igdb_id in due[start : start + REFRESH_BATCH_SIZE] if igdb_id]
        try:
            found = await api.fetch_games_by_id(batch)
        except IgdbNotConfiguredError as exc:
            logger.info("Skipping the video game refresh: %s", exc)
            return {"refreshed": refreshed, "failed": len(due) - refreshed}
        except Exception as exc:
            logger.warning("Video game refresh batch failed: %s", exc)
            failed += len(batch)
            continue
        async with maker() as session:
            for media in await session.scalars(select(Media).where(Media.igdb_id.in_(found))):
                await _store(session, media, found[media.igdb_id or 0])
                refreshed += 1
            await session.commit()
    return {"refreshed": refreshed, "failed": failed}
