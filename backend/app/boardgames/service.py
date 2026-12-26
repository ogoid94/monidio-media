"""Board games: browse, detail page and adding a game by hand (PRD S-9, S-10)."""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, Integer, Select, and_, cast, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.boardgames.job import run_boardgame_import
from app.boardgames.models import BoardGame
from app.boardgames.schemas import (
    BoardGameCreate,
    BoardGameCreateResponse,
    BoardGameDetailResponse,
    BoardGameSort,
    SubdomainRank,
    parse_bgg_link,
)
from app.boardgames.subdomains import NAMES as SUBDOMAIN_NAMES
from app.boardgames.subdomains import Subdomain
from app.catalog.schemas import TitleCardItem, TitlePageResponse
from app.catalog.service import get_or_create_title, parse_external_id
from app.core.errors import ValidationError
from app.core.pagination import decode_cursor, decode_position, encode_cursor
from app.core.upstream import UpstreamNotFoundError
from app.tracking.queries import fetch_statuses_by_external_id

__all__ = [
    "add_board_game",
    "browse_board_games",
    "get_board_game_detail",
    "get_summaries_by_media_ids",
    "run_boardgame_import",
]

PAGE_SIZE = 24
#: Higher than any rank
_AFTER_ALL_RANKS = 1_000_000_000


def _float(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _range(low: int | None, high: int | None) -> str | None:
    if low is None or high is None or low == high:
        return None if low is None and high is None else str(low if low is not None else high)
    return f"{low}–{high}"  # noqa: RUF001


def _facts_label(game: BoardGame) -> str | None:
    """Return a short line such as "2–4 players · 60–90 min"."""  # noqa: RUF002
    players = _range(game.min_players, game.max_players)
    minutes = _range(game.min_playtime, game.max_playtime)
    facts = [
        f"{players} player{'' if players == '1' else 's'}" if players else None,
        f"{minutes} min" if minutes else None,
    ]
    return " · ".join(fact for fact in facts if fact) or None


def _subdomains(game: BoardGame) -> list[SubdomainRank]:
    ranks = game.subdomain_ranks or {}
    return [
        SubdomainRank(id=key, name=name, rank=ranks.get(key))
        for key, name in SUBDOMAIN_NAMES.items()
        if key in game.subdomains
    ]


def _ranks_label(game: BoardGame, subdomain: Subdomain | None) -> str | None:
    """Return the overall rank and the one in the chosen, or else the best, subdomain.

    For example "#4 overall · #2 Strategy"; the chosen subdomain comes first.
    """
    ranked = [s for s in _subdomains(game) if s.rank]
    best = min(ranked, key=lambda s: (s.id != subdomain, s.rank), default=None)
    labels = [
        f"#{game.overall_rank} overall" if game.overall_rank else None,
        f"#{best.rank} {best.name}" if best else None,
    ]
    if subdomain:
        labels.reverse()
    return " · ".join(label for label in labels if label) or None


def _contains(column: Any, text: str) -> ColumnElement[bool]:
    result: ColumnElement[bool] = column.icontains(text, autoescape=True)
    return result


def _sort_column(sort_by: BoardGameSort, subdomain: Subdomain | None) -> tuple[Any, bool]:
    """Return what to sort by and whether the highest value comes first."""
    if sort_by == "rank":
        # Within a subdomain its own ranking counts. Games without a rank follow, best rating first
        rank: Any = BoardGame.overall_rank
        if subdomain:
            rank = cast(BoardGame.subdomain_ranks[subdomain].astext, Integer)
        unranked = _AFTER_ALL_RANKS - func.coalesce(BoardGame.geek_rating, 0) * 1000
        return func.coalesce(rank, unranked), False
    columns: dict[str, tuple[Any, bool]] = {
        "geek_rating": (BoardGame.geek_rating, True),
        "votes": (BoardGame.users_rated, True),
        "year": (BoardGame.release_year, True),
        "title": (BoardGame.title, False),
    }
    return columns[sort_by]


def _cursor_value(column: Any, value: Any) -> str | Decimal | None:
    """Return the sort value of a cursor in the type of its column."""
    if value is None or (column is BoardGame.title and isinstance(value, str)):
        return value
    if column is not BoardGame.title:
        with contextlib.suppress(ArithmeticError):
            return Decimal(str(value))
    raise ValidationError("Malformed pagination cursor.", status_code=400)


def _after(stmt: Select[Any], column: Any, descending: bool, cursor: str) -> Select[Any]:
    """Continue after the cursor row; NULLs are last in both directions."""
    last_id = decode_position(cursor, "id")
    value = _cursor_value(column, decode_cursor(cursor, required_keys=("v",))["v"])
    if value is None:
        return stmt.where(column.is_(None), BoardGame.bgg_id > last_id)
    return stmt.where(
        or_(
            column < value if descending else column > value,
            and_(column == value, BoardGame.bgg_id > last_id),
            column.is_(None),
        )
    )


async def browse_board_games(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    q: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    players: int | None = None,
    max_playtime: int | None = None,
    min_weight: float | None = None,
    below_weight: float | None = None,
    subdomain: Subdomain | None = None,
    sort_by: BoardGameSort = "geek_rating",
    cursor: str | None = None,
) -> TitlePageResponse:
    """Return a page of the uploaded catalogue; `weight` is what BGG calls the complexity."""
    column, descending = _sort_column(sort_by, subdomain)
    stmt = select(BoardGame, column.label("sort_value"))
    if q and (text := q.strip()):
        stmt = stmt.where(
            or_(_contains(BoardGame.title, text), _contains(BoardGame.alternate_names, text))
        )
    if year_from is not None:
        stmt = stmt.where(BoardGame.release_year >= year_from)
    if year_to is not None:
        stmt = stmt.where(BoardGame.release_year <= year_to)
    if players is not None:
        stmt = stmt.where(
            func.coalesce(BoardGame.min_players, BoardGame.max_players) <= players,
            func.coalesce(BoardGame.max_players, BoardGame.min_players) >= players,
        )
    if max_playtime is not None:
        stmt = stmt.where(
            func.coalesce(BoardGame.max_playtime, BoardGame.min_playtime) <= max_playtime
        )
    if min_weight is not None:
        stmt = stmt.where(BoardGame.weight >= min_weight)
    if below_weight is not None:
        stmt = stmt.where(BoardGame.weight < below_weight)
    if subdomain is not None:
        stmt = stmt.where(BoardGame.subdomains.contains([subdomain]))

    if cursor:
        stmt = _after(stmt, column, descending, cursor)
    order = column.desc() if descending else column.asc()
    stmt = stmt.order_by(order.nulls_last(), BoardGame.bgg_id).limit(PAGE_SIZE + 1)

    rows = (await session.execute(stmt)).all()
    games = [game for game, _ in rows[:PAGE_SIZE]]
    statuses = await fetch_statuses_by_external_id(
        session, user_id, "boardgame", [str(g.bgg_id) for g in games]
    )
    next_cursor = None
    if len(rows) > PAGE_SIZE:
        last, sort_value = rows[PAGE_SIZE - 1]
        next_cursor = encode_cursor({"v": sort_value, "id": last.bgg_id})
    return TitlePageResponse(
        items=[
            TitleCardItem(
                kind="boardgame",
                external_id=str(g.bgg_id),
                title=g.title,
                subtitle=_facts_label(g),
                tags=[s.name for s in _subdomains(g)],
                details=_ranks_label(g, subdomain),
                release_year=g.release_year,
                poster_path=g.image_url,
                score=_float(g.geek_rating),
                votes=g.users_rated,
                library_status=statuses.get(str(g.bgg_id)),
            )
            for g in games
        ],
        next_cursor=next_cursor,
    )


async def get_board_game_detail(session: AsyncSession, external_id: str) -> BoardGameDetailResponse:
    """Return one game of the catalogue."""
    bgg_id = parse_external_id("boardgame", external_id)
    game = (
        await session.execute(select(BoardGame).where(BoardGame.bgg_id == bgg_id))
    ).scalar_one_or_none()
    if game is None:
        raise UpstreamNotFoundError("This board game isn't in the catalogue. You can add it.")

    year_rank = None
    if game.release_year is not None and game.geek_rating is not None:
        better = await session.scalar(
            select(func.count()).where(
                BoardGame.release_year == game.release_year,
                BoardGame.geek_rating > game.geek_rating,
            )
        )
        year_rank = (better or 0) + 1
    return BoardGameDetailResponse(
        media_id=game.media_id,
        external_id=str(game.bgg_id),
        title=game.title,
        release_year=game.release_year,
        year_rank=year_rank,
        overall_rank=game.overall_rank,
        subdomains=_subdomains(game),
        geek_rating=_float(game.geek_rating),
        average_rating=_float(game.average_rating),
        users_rated=game.users_rated,
        min_players=game.min_players,
        max_players=game.max_players,
        best_players=game.best_players,
        min_playtime=game.min_playtime,
        max_playtime=game.max_playtime,
        min_age=game.min_age,
        weight=_float(game.weight),
        designers=game.designers,
        categories=game.categories,
        mechanics=game.mechanics,
        short_description=game.short_description,
        description=game.description,
        poster_path=game.image_url,
        source_url=f"https://boardgamegeek.com/boardgame/{game.bgg_id}",
        updated_at=game.updated_at,
    )


async def add_board_game(session: AsyncSession, req: BoardGameCreate) -> BoardGameCreateResponse:
    """Add a missing game. An existing one only gets its empty fields filled in."""
    bgg_id = parse_bgg_link(req.bgg_link)
    media = await get_or_create_title(
        session, "boardgame", str(bgg_id), title=req.title, release_year=req.release_year
    )
    values = req.model_dump(mode="json", exclude={"bgg_link"}, exclude_none=True)
    inserted = await session.execute(
        pg_insert(BoardGame)
        .values(media_id=media.id, bgg_id=bgg_id, **values)
        .on_conflict_do_nothing()
        .returning(BoardGame.bgg_id)
    )
    created = inserted.first() is not None
    if not created:
        game = await session.get_one(BoardGame, media.id)
        filled = {k: v for k, v in values.items() if getattr(game, k) is None}
        if filled:
            for column, value in filled.items():
                setattr(game, column, value)
            game.updated_at = datetime.now(UTC)
    return BoardGameCreateResponse(external_id=str(bgg_id), created=created)


async def get_summaries_by_media_ids(
    session: AsyncSession, media_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
    """Return title, year and cover of board games."""
    if not media_ids:
        return {}
    rows = await session.execute(
        select(
            BoardGame.media_id, BoardGame.title, BoardGame.release_year, BoardGame.image_url
        ).where(BoardGame.media_id.in_(media_ids))
    )
    return {
        media_id: {"title": title, "release_year": year, "poster_path": image_url}
        for media_id, title, year, image_url in rows
    }
