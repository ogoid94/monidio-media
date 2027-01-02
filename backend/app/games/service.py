"""Video games: Discover, Trending, search, detail page and storage (PRD S-11 to S-13)."""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.schemas import TitleCardItem, TitlePageResponse
from app.catalog.service import Media, get_or_create_title, parse_external_id
from app.core.db import async_session_maker
from app.core.errors import DomainError
from app.core.pagination import decode_position, encode_cursor
from app.core.upstream import KeyStatus
from app.games.client import (
    IMAGE_URL,
    SEARCH_GAME_TYPES,
    STANDALONE_GAME_TYPES,
    GameData,
    GameDetails,
    IgdbClient,
    IgdbNotConfiguredError,
    all_ids,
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
    GameScreenshot,
    GameSort,
    GameTimeToBeatResponse,
    SortDirection,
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
REFRESH_ON_VIEW_TIMEOUT_SECONDS = 4.0
MAX_CARD_PLATFORMS = 3
MAX_OFFSET = 10_000
#: How many games of the library a query leaves out by ID
MAX_EXCLUDED_IDS = 500

#: Sort -> IGDB field and default direction. Games without a value are left out
_SORTS: dict[str, tuple[str, SortDirection]] = {
    "popularity": ("total_rating_count", "desc"),
    "rating": ("total_rating", "desc"),
    "release_date": ("first_release_date", "desc"),
    "title": ("name", "asc"),
    "anticipated": ("hypes", "desc"),
}
_SHORT_NAME = re.compile(r"\(([A-Z]+)\)$")


def _timestamp(day: date) -> int:
    return int((day - date(1970, 1, 1)).total_seconds())


def _today() -> date:
    return datetime.now(UTC).date()


def is_unreleased(release_date: date | None) -> bool:
    """Games without a date count as released: IGDB doesn't know every date."""
    return release_date is not None and release_date > _today()


@dataclass(frozen=True, slots=True)
class GameFilter:
    """Filters of Discover and search. Several genres, themes or modes must all apply."""

    genres: Sequence[int] = ()
    excluded_genres: Sequence[int] = ()
    themes: Sequence[int] = ()
    excluded_themes: Sequence[int] = ()
    game_modes: Sequence[int] = ()
    #: Any of these
    platforms: Sequence[int] = ()
    year_from: int | None = None
    year_to: int | None = None
    #: 0-10
    min_rating: float | None = None
    min_votes: int | None = None
    hide_unreleased: bool = False

    def conditions(self) -> list[str]:
        """Return the filters as conditions for IGDB."""
        found: list[str] = []
        for field, ids, excluded in (
            ("genres", self.genres, self.excluded_genres),
            ("themes", self.themes, self.excluded_themes),
            ("game_modes", self.game_modes, ()),
        ):
            if ids:
                found.append(f"{field} = {all_ids(ids)}")
            if excluded:
                found.append(f"({field} = null | {field} != {id_list(excluded)})")
        if self.platforms:
            found.append(f"platforms = {id_list(self.platforms)}")
        if self.year_from is not None:
            start = _timestamp(date(self.year_from, 1, 1))
            found.append(f"first_release_date >= {start}")
        if self.year_to is not None:
            end = _timestamp(date(self.year_to + 1, 1, 1))
            found.append(f"first_release_date < {end}")
        if self.min_rating is not None:
            found.append(f"total_rating >= {round(self.min_rating * 10)}")
        if self.min_votes is not None:
            found.append(f"total_rating_count >= {self.min_votes}")
        if self.hide_unreleased:
            found.append(f"first_release_date < {_tomorrow()}")
        return found


def _tomorrow() -> int:
    return _timestamp(_today() + timedelta(days=1))


def _list_query(
    text: str,
    filters: GameFilter,
    *,
    show_adult: bool,
    sort_by: GameSort | None,
    sort_dir: SortDirection | None,
) -> tuple[list[str], str | None, str | None]:
    """Return conditions, search text and sort of a Discover or search query."""
    types = SEARCH_GAME_TYPES if text else STANDALONE_GAME_TYPES
    conditions = [*base_conditions(types, show_adult), *filters.conditions()]
    if sort_by is None or sort_by == "relevance":
        if text:
            return conditions, text, None
        sort_by = "popularity"

    # IGDB can't sort the results of its search, so the title has to contain every word instead
    conditions += [f'name ~ *"{word}"*' for word in text.split()]
    field, direction = _SORTS[sort_by]
    conditions.append(f"{field} != null")
    if not text and filters.min_votes is None:
        if sort_by == "rating":
            conditions.append(f"total_rating_count >= {MIN_RATINGS_FOR_SCORE_SORT}")
        elif sort_by == "title":
            # Otherwise the list starts with hundreds of entries nobody knows
            conditions.append("total_rating_count != null")
    if sort_by == "anticipated":
        conditions.append(f"first_release_date >= {_tomorrow()}")
    return conditions, None, f"{field} {sort_dir or direction}"


def _short_name(name: str) -> str:
    """Return "RPG" for "Role-playing (RPG)"."""
    match = _SHORT_NAME.search(name)
    return match[1] if match else name


def _card(game: GameData, library_status: str | None) -> TitleCardItem:
    labels = game.platform_labels
    more = f" +{len(labels) - MAX_CARD_PLATFORMS}" if len(labels) > MAX_CARD_PLATFORMS else ""
    return TitleCardItem(
        kind="game",
        external_id=str(game.igdb_id),
        title=game.title,
        subtitle=", ".join(game.developers[:2]) or None,
        tags=[_short_name(genre) for genre in game.genres],
        details=", ".join(labels[:MAX_CARD_PLATFORMS]) + more or None,
        release_year=game.first_release_date.year if game.first_release_date else None,
        release_date=game.first_release_date,
        poster_path=cover_url(game.cover_image_id),
        score=round(game.rating / 10, 1) if game.rating else None,
        votes=game.rating_count,
        is_unreleased=is_unreleased(game.first_release_date),
        library_status=library_status,
    )


async def list_games(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    mode: Literal["discover", "trending", "search"] = "discover",
    q: str | None = None,
    show_adult: bool = False,
    filters: GameFilter | None = None,
    exclude_statuses: Sequence[str] = (),
    sort_by: GameSort | None = None,
    sort_dir: SortDirection | None = None,
    cursor: str | None = None,
    client: IgdbClient | None = None,
) -> TitlePageResponse:
    """Return one page of Discover, Trending or search results."""
    api = client or get_igdb_client()
    filters = filters or GameFilter()
    offset = min(decode_position(cursor, "offset"), MAX_OFFSET)
    hidden = await fetch_library_game_ids(session, user_id, exclude_statuses)

    if mode == "trending":
        hidden_ids = set(hidden)
        visible = [
            game
            for game in await api.fetch_trending()
            if (show_adult or not game.is_adult)
            and game.igdb_id not in hidden_ids
            and not (filters.hide_unreleased and is_unreleased(game.first_release_date))
        ]
        games = visible[offset : offset + PAGE_SIZE]
        has_more = len(visible) > offset + PAGE_SIZE
    else:
        text = clean_search(q or "") if mode == "search" else ""
        if mode == "search" and not text:
            return TitlePageResponse()
        conditions, search, sort = _list_query(
            text, filters, show_adult=show_adult, sort_by=sort_by, sort_dir=sort_dir
        )
        if hidden:
            # IGDB leaves them out, so pages stay full. It gets the newest, as queries can't grow
            # without end; older ones are removed here.
            conditions.append(f"id != {id_list(hidden[-MAX_EXCLUDED_IDS:])}")
        page = await api.fetch_games(
            conditions, search=search, sort=sort, limit=PAGE_SIZE, offset=offset
        )
        hidden_ids = set(hidden)
        games = [
            game
            for game in page
            if (show_adult or not game.is_adult) and game.igdb_id not in hidden_ids
        ]
        has_more = len(page) == PAGE_SIZE and offset + PAGE_SIZE <= MAX_OFFSET

    statuses = await fetch_statuses_by_external_id(
        session, user_id, "game", [str(g.igdb_id) for g in games]
    )
    return TitlePageResponse(
        items=[_card(game, statuses.get(str(game.igdb_id))) for game in games],
        next_cursor=encode_cursor({"offset": offset + PAGE_SIZE}) if has_more else None,
    )


async def check_igdb_keys() -> KeyStatus:
    """Ask IGDB if the keys work (Admin page)."""
    return await get_igdb_client().check_key()


async def get_game_filters(client: IgdbClient | None = None) -> GameFiltersResponse:
    """Return the values offered in the Discover filter."""

    def options(pairs: Sequence[tuple[int, str]]) -> list[GameFilterOption]:
        return [GameFilterOption(id=i, name=name) for i, name in pairs]

    filters = await (client or get_igdb_client()).fetch_filters()
    return GameFiltersResponse(
        genres=options(filters.genres),
        themes=options(filters.themes),
        game_modes=options(filters.game_modes),
        platforms=options(filters.platforms),
    )


def _values(data: GameData) -> dict[str, Any]:
    # Lists come without details; storing such a game must not remove the ones it has
    details = {} if data.details is None else {"details": data.details.model_dump(mode="json")}
    return {
        **details,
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
    elif game.details is None or game.fetched_at < datetime.now(UTC) - REFRESH_AFTER:
        await _refresh_stored(session, game, client or get_igdb_client())
    details = GameDetails.model_validate(game.details or {})
    backdrop = details.screenshots[0] if details.screenshots else None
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
        backdrop_path=IMAGE_URL.format(size="1080p", image_id=backdrop) if backdrop else None,
        score=round(float(game.rating) / 10, 1) if game.rating else None,
        rating_count=game.rating_count,
        source_url=game.url,
        screenshots=[
            GameScreenshot(
                thumbnail_url=IMAGE_URL.format(size="screenshot_med", image_id=image_id),
                url=IMAGE_URL.format(size="1080p", image_id=image_id),
            )
            for image_id in details.screenshots
        ],
        **details.model_dump(exclude={"screenshots"}),
    )


async def _refresh_stored(session: AsyncSession, game: Game, client: IgdbClient) -> None:
    """Fetch an outdated game again; without IGDB the stored data is good enough (S-17)."""
    try:
        async with asyncio.timeout(REFRESH_ON_VIEW_TIMEOUT_SECONDS):
            data = await client.fetch_game(game.igdb_id)
    except (DomainError, TimeoutError) as exc:
        logger.info("Showing the stored details of game %s: %s", game.igdb_id, exc)
        return
    await _store(session, await session.get_one(Media, game.media_id), data)
    await session.refresh(game)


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
                        and_(Game.media_id.is_not(None), Game.details.is_(None)),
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
