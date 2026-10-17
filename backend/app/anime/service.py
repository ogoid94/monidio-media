"""Anime catalog, seasonal trending, and detail query service."""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.models import AnimeRelation, AnimeTag
from app.anime.schemas import (
    AnimeCardItem,
    AnimeCatalogResponse,
    AnimeDetailResponse,
    AnimeSortField,
    AnimeTagItem,
    RelatedAnimeItem,
    SortDirection,
)

logger = logging.getLogger(__name__)

# Lightweight sa.table constructs to query user tracking tables without importing app.tracking
_library_entries_table = sa.table(
    "library_entries",
    sa.column("id", UUID(as_uuid=True)),
    sa.column("user_id", UUID(as_uuid=True)),
    sa.column("media_id", UUID(as_uuid=True)),
    sa.column("status", sa.String),
)


async def _enrich_anime_cards_with_library_status(
    session: AsyncSession,
    user_id: uuid.UUID | None,
    items: list[AnimeCardItem],
) -> None:
    if not user_id or not items:
        return
    media_ids = [it.media_id for it in items]
    stmt = (
        select(_library_entries_table.c.media_id, _library_entries_table.c.status)
        .where(
            _library_entries_table.c.user_id == user_id,
            _library_entries_table.c.media_id.in_(media_ids),
        )
    )
    try:
        res = await session.execute(stmt)
        status_map = {row[0]: str(row[1]) for row in res.all()}
        for it in items:
            if it.media_id in status_map:
                it.in_library = True
                it.library_status = status_map[it.media_id]
    except Exception as exc:
        logger.debug("Failed to enrich anime cards with library status: %s", exc)


_watch_events_table = sa.table(
    "watch_events",
    sa.column("id", UUID(as_uuid=True)),
    sa.column("user_id", UUID(as_uuid=True)),
    sa.column("media_id", UUID(as_uuid=True)),
)
_ratings_table = sa.table(
    "ratings",
    sa.column("id", UUID(as_uuid=True)),
    sa.column("user_id", UUID(as_uuid=True)),
    sa.column("media_id", UUID(as_uuid=True)),
)
_lists_table = sa.table(
    "lists",
    sa.column("id", UUID(as_uuid=True)),
    sa.column("user_id", UUID(as_uuid=True)),
)
_list_items_table = sa.table(
    "list_items",
    sa.column("list_id", UUID(as_uuid=True)),
    sa.column("media_id", UUID(as_uuid=True)),
)

anime_view = sa.table(
    "anime_view",
    sa.column("media_id", UUID(as_uuid=True)),
    sa.column("anilist_id", sa.Integer),
    sa.column("mal_id", sa.Integer),
    sa.column("anilist_url", sa.String),
    sa.column("title_english", sa.String),
    sa.column("title_romaji", sa.String),
    sa.column("title_native", sa.String),
    sa.column("display_title", sa.String),
    sa.column("synonyms", ARRAY(sa.String)),
    sa.column("format", sa.String),
    sa.column("status", sa.String),
    sa.column("source", sa.String),
    sa.column("country_of_origin", sa.String),
    sa.column("season", sa.String),
    sa.column("season_year", sa.Integer),
    sa.column("start_date", sa.String),
    sa.column("end_date", sa.String),
    sa.column("episodes", sa.Integer),
    sa.column("duration_min", sa.Integer),
    sa.column("genres", ARRAY(sa.String)),
    sa.column("studios", ARRAY(sa.String)),
    sa.column("synopsis", sa.Text),
    sa.column("cover_image", sa.String),
    sa.column("banner_image", sa.String),
    sa.column("cover_color", sa.String),
    sa.column("is_adult", sa.Boolean),
    sa.column("anilist_average_score", sa.Integer),
    sa.column("anilist_popularity", sa.Integer),
    sa.column("next_airing_episode", sa.Integer),
    sa.column("next_airing_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
    sa.column("mal_score", sa.Numeric(4, 2)),
    sa.column("mal_members", sa.Integer),
    sa.column("mal_url", sa.String),
)
anime_view_table = anime_view


def current_anime_season(now: datetime | None = None) -> tuple[str, int]:
    """Return (SEASON, year) for the given timestamp (defaulting to current UTC)."""
    dt = now or datetime.now(UTC)
    month = dt.month
    if month in (1, 2, 3):
        return ("WINTER", dt.year)
    if month in (4, 5, 6):
        return ("SPRING", dt.year)
    if month in (7, 8, 9):
        return ("SUMMER", dt.year)
    return ("FALL", dt.year)


def _encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str) -> dict[str, Any]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or "id" not in data:
            raise ValueError("Missing cursor id")
        return data
    except Exception as exc:
        raise ValueError(f"Invalid pagination cursor: {cursor}") from exc


def encode_cursor(sort_val: Any, anilist_id: int) -> str:
    """Encode keyset pagination cursor `(sort_value, anilist_id)`."""
    return _encode_cursor({
        "v": str(sort_val) if sort_val is not None else None,
        "id": anilist_id,
    })


def decode_cursor(
    cursor: str, *, is_decimal: bool = False
) -> tuple[Decimal | int | str | None, int]:
    """Decode keyset pagination cursor `(sort_value, anilist_id)`."""
    data = _decode_cursor(cursor)
    val = data.get("v")
    anilist_id = int(data["id"])
    if val is None:
        return None, anilist_id
    if is_decimal:
        return Decimal(str(val)), anilist_id
    try:
        return int(Decimal(str(val))), anilist_id
    except Exception:
        return str(val), anilist_id


def _row_to_card(row: Any) -> AnimeCardItem:
    m = row._mapping if hasattr(row, "_mapping") else row
    mal_score_raw = m["mal_score"]
    return AnimeCardItem(
        media_id=m["media_id"],
        anilist_id=int(m["anilist_id"]),
        mal_id=m["mal_id"],
        display_title=m["display_title"]
        or m["title_english"]
        or m["title_romaji"]
        or m["title_native"]
        or f"Anime #{m['anilist_id']}",
        title_english=m["title_english"],
        title_romaji=m["title_romaji"],
        format=m["format"],
        status=m["status"],
        season=m["season"],
        season_year=m["season_year"],
        episodes=m["episodes"],
        genres=list(m["genres"] or []),
        studios=list(m["studios"] or []),
        cover_image=m["cover_image"],
        cover_color=m["cover_color"],
        is_adult=bool(m["is_adult"]),
        anilist_average_score=m["anilist_average_score"],
        anilist_popularity=m["anilist_popularity"],
        anilist_url=m["anilist_url"],
        mal_score=float(mal_score_raw) if mal_score_raw is not None else None,
        mal_members=int(m["mal_members"]) if m["mal_members"] is not None else None,
        mal_url=m["mal_url"],
    )


def _apply_keyset_condition(
    stmt: Any,
    sort_col: Any,
    tie_col: Any,
    cursor_val: Any,
    cursor_id: int,
    *,
    sort_dir: SortDirection = "desc",
) -> Any:
    """Apply NULLS LAST keyset condition for (sort_col, anilist_id ASC)."""
    if cursor_val is None:
        return stmt.where(and_(sort_col.is_(None), tie_col > cursor_id))

    if sort_dir == "desc":
        return stmt.where(
            or_(
                sort_col < cursor_val,
                and_(sort_col == cursor_val, tie_col > cursor_id),
                sort_col.is_(None),
            )
        )
    return stmt.where(
        or_(
            sort_col > cursor_val,
            and_(sort_col == cursor_val, tie_col > cursor_id),
            sort_col.is_(None),
        )
    )


async def list_anime(
    session: AsyncSession,
    *,
    show_adult: bool = False,
    q: str | None = None,
    season: str | None = None,
    season_year: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    format_filter: str | None = None,
    status_filter: str | None = None,
    genre: str | None = None,
    studio: str | None = None,
    min_score: float | None = None,
    sort: AnimeSortField = "popularity",
    sort_dir: SortDirection = "desc",
    limit: int = 24,
    cursor: str | None = None,
    user_id: uuid.UUID | None = None,
) -> AnimeCatalogResponse:
    """Query anime_view with filters, sort, 18+ gating, and keyset pagination."""
    stmt = select(anime_view)

    if not show_adult:
        stmt = stmt.where(anime_view.c.is_adult.is_(False))

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                anime_view.c.title_english.ilike(pattern),
                anime_view.c.title_romaji.ilike(pattern),
                anime_view.c.title_native.ilike(pattern),
            )
        )

    if season and season.strip():
        stmt = stmt.where(anime_view.c.season == season.strip().upper())

    if season_year is not None:
        stmt = stmt.where(anime_view.c.season_year == season_year)

    if year_from is not None:
        stmt = stmt.where(anime_view.c.season_year >= year_from)

    if year_to is not None:
        stmt = stmt.where(anime_view.c.season_year <= year_to)

    if format_filter and format_filter.strip():
        stmt = stmt.where(anime_view.c.format == format_filter.strip().upper())

    if status_filter and status_filter.strip():
        stmt = stmt.where(anime_view.c.status == status_filter.strip().upper())

    if genre and genre.strip():
        stmt = stmt.where(anime_view.c.genres.any(genre.strip()))

    if studio and studio.strip():
        stmt = stmt.where(anime_view.c.studios.any(studio.strip()))

    if min_score is not None:
        scaled = round(min_score * 10)
        stmt = stmt.where(
            or_(
                anime_view.c.anilist_average_score >= scaled,
                anime_view.c.mal_score >= Decimal(str(min_score)),
            )
        )

    sort_col_map: dict[AnimeSortField, Any] = {
        "popularity": anime_view.c.anilist_popularity,
        "anilist_score": anime_view.c.anilist_average_score,
        "mal_score": anime_view.c.mal_score,
        "mal_members": anime_view.c.mal_members,
        "season_year": anime_view.c.season_year,
        "title": anime_view.c.display_title,
    }
    sort_col = sort_col_map.get(sort, anime_view.c.anilist_popularity)

    if cursor:
        c_data = _decode_cursor(cursor)
        c_id = int(c_data["id"])
        c_val = c_data.get("v")
        if c_val is not None:
            if sort == "mal_score":
                c_val = Decimal(str(c_val))
            elif sort in ("popularity", "anilist_score", "mal_members", "season_year"):
                with contextlib.suppress(Exception):
                    c_val = int(Decimal(str(c_val)))
            elif sort == "title":
                c_val = str(c_val)
        stmt = _apply_keyset_condition(
            stmt,
            sort_col,
            anime_view.c.anilist_id,
            c_val,
            c_id,
            sort_dir=sort_dir,
        )

    order_expr = (
        sort_col.desc().nulls_last()
        if sort_dir == "desc"
        else sort_col.asc().nulls_last()
    )
    stmt = stmt.order_by(order_expr, anime_view.c.anilist_id.asc()).limit(limit + 1)

    rows = (await session.execute(stmt)).fetchall()
    has_more = len(rows) > limit
    kept = rows[:limit]
    items = [_row_to_card(r) for r in kept]

    next_cursor: str | None = None
    if has_more and kept:
        last_m = kept[-1]._mapping
        raw_val = last_m[sort_col.name]
        if isinstance(raw_val, Decimal):
            raw_val = str(raw_val)
        next_cursor = _encode_cursor({"v": raw_val, "id": int(last_m["anilist_id"])})

    await _enrich_anime_cards_with_library_status(session, user_id, items)

    return AnimeCatalogResponse(items=items, next_cursor=next_cursor)


async def list_trending_anime(
    session: AsyncSession,
    *,
    show_adult: bool = False,
    season: str | None = None,
    season_year: int | None = None,
    limit: int = 24,
    cursor: str | None = None,
    now: datetime | None = None,
    user_id: uuid.UUID | None = None,
) -> AnimeCatalogResponse:
    """Return current season anime ranked by MAL members (fallback AniList popularity) (D-5)."""
    cur_season, cur_year = current_anime_season(now)
    target_season = (season or cur_season).strip().upper()
    target_year = season_year if season_year is not None else cur_year
    is_fallback = False

    # Check if the target season has entries; if none exist in DB (e.g. older dataset snapshot),
    # fall back to the most recent populated (season_year, season) in anime_view.
    if season is None and season_year is None:
        check_stmt = (
            select(anime_view.c.anilist_id)
            .where(
                anime_view.c.season == target_season,
                anime_view.c.season_year == target_year,
            )
            .limit(1)
        )
        has_exact = (await session.execute(check_stmt)).first() is not None
        if not has_exact:
            season_order = sa.case(
                (anime_view.c.season == "FALL", 4),
                (anime_view.c.season == "SUMMER", 3),
                (anime_view.c.season == "SPRING", 2),
                (anime_view.c.season == "WINTER", 1),
                else_=0,
            )
            latest_stmt = (
                select(anime_view.c.season, anime_view.c.season_year)
                .where(
                    anime_view.c.season.is_not(None),
                    anime_view.c.season_year.is_not(None),
                )
                .order_by(anime_view.c.season_year.desc(), season_order.desc())
                .limit(1)
            )
            latest_row = (await session.execute(latest_stmt)).first()
            if latest_row is not None:
                target_season = str(latest_row[0])
                target_year = int(latest_row[1])
                is_fallback = True

    stmt = select(anime_view).where(
        anime_view.c.season == target_season,
        anime_view.c.season_year == target_year,
    )
    if not show_adult:
        stmt = stmt.where(anime_view.c.is_adult.is_(False))

    # Composite sort: mal_members DESC NULLS LAST,
    # anilist_popularity DESC NULLS LAST, anilist_id ASC
    eff_mal = sa.func.coalesce(anime_view.c.mal_members, -1)
    eff_pop = sa.func.coalesce(anime_view.c.anilist_popularity, -1)

    if cursor:
        c_data = _decode_cursor(cursor)
        c_mal = int(c_data.get("m", -1))
        c_pop = int(c_data.get("p", -1))
        c_id = int(c_data["id"])
        stmt = stmt.where(
            or_(
                eff_mal < c_mal,
                and_(eff_mal == c_mal, eff_pop < c_pop),
                and_(
                    eff_mal == c_mal,
                    eff_pop == c_pop,
                    anime_view.c.anilist_id > c_id,
                ),
            )
        )

    stmt = stmt.order_by(
        anime_view.c.mal_members.desc().nulls_last(),
        anime_view.c.anilist_popularity.desc().nulls_last(),
        anime_view.c.anilist_id.asc(),
    ).limit(limit + 1)

    rows = (await session.execute(stmt)).fetchall()
    has_more = len(rows) > limit
    kept = rows[:limit]
    items = [_row_to_card(r) for r in kept]

    next_cursor: str | None = None
    if has_more and kept:
        last_m = kept[-1]._mapping
        next_cursor = _encode_cursor(
            {
                "m": int(last_m["mal_members"]) if last_m["mal_members"] is not None else -1,
                "p": (
                    int(last_m["anilist_popularity"])
                    if last_m["anilist_popularity"] is not None
                    else -1
                ),
                "id": int(last_m["anilist_id"]),
            }
        )

    await _enrich_anime_cards_with_library_status(session, user_id, items)

    return AnimeCatalogResponse(
        items=items,
        next_cursor=next_cursor,
        season=target_season,
        season_year=target_year,
        is_fallback=is_fallback,
        actual_season=cur_season if is_fallback else None,
        actual_year=cur_year if is_fallback else None,
    )


async def _is_media_tracked_by_user(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
) -> bool:
    """Return True if the user already tracks this media in library, lists, ratings, or history."""
    lib_q = select(_library_entries_table.c.id).where(
        _library_entries_table.c.user_id == user_id,
        _library_entries_table.c.media_id == media_id,
    )
    if (await session.execute(lib_q.limit(1))).scalar_one_or_none() is not None:
        return True
    rat_q = select(_ratings_table.c.id).where(
        _ratings_table.c.user_id == user_id,
        _ratings_table.c.media_id == media_id,
    )
    if (await session.execute(rat_q.limit(1))).scalar_one_or_none() is not None:
        return True
    ev_q = select(_watch_events_table.c.id).where(
        _watch_events_table.c.user_id == user_id,
        _watch_events_table.c.media_id == media_id,
    )
    if (await session.execute(ev_q.limit(1))).scalar_one_or_none() is not None:
        return True
    lst_q = (
        select(_list_items_table.c.media_id)
        .join(_lists_table, _lists_table.c.id == _list_items_table.c.list_id)
        .where(
            _lists_table.c.user_id == user_id,
            _list_items_table.c.media_id == media_id,
        )
    )
    return (await session.execute(lst_q.limit(1))).scalar_one_or_none() is not None


async def get_anime_detail(
    session: AsyncSession,
    anilist_id: int,
    *,
    show_adult: bool = False,
    user_id: uuid.UUID | None = None,
) -> AnimeDetailResponse | None:
    """Retrieve full anime entry detail, respecting AD-4 (tracked adult titles remain visible)."""
    stmt = select(anime_view).where(anime_view.c.anilist_id == anilist_id)
    exec_res = await session.execute(stmt)
    if hasattr(exec_res, "first"):
        row = exec_res.first()
    else:
        all_rows = exec_res.fetchall()
        row = all_rows[0] if all_rows else None
    if row is None:
        return None

    m = row._mapping
    if (
        bool(m["is_adult"])
        and not show_adult
        and (
            user_id is None
            or not await _is_media_tracked_by_user(session, user_id, m["media_id"])
        )
    ):
        return None

    tags_stmt = (
        select(AnimeTag)
        .where(AnimeTag.anilist_id == anilist_id)
        .order_by(AnimeTag.rank.desc().nulls_last(), AnimeTag.tag.asc())
    )
    tags = [
        AnimeTagItem.model_validate(t)
        for t in (await session.execute(tags_stmt)).scalars().all()
    ]

    rel_stmt = (
        select(
            AnimeRelation.related_anilist_id,
            AnimeRelation.relation_type,
            anime_view.c.media_id,
            anime_view.c.display_title,
            anime_view.c.title_english,
            anime_view.c.title_romaji,
            anime_view.c.format,
            anime_view.c.status,
            anime_view.c.season_year,
            anime_view.c.cover_image,
            anime_view.c.is_adult,
        )
        .outerjoin(
            anime_view,
            anime_view.c.anilist_id == AnimeRelation.related_anilist_id,
        )
        .where(AnimeRelation.anilist_id == anilist_id)
        .order_by(AnimeRelation.related_anilist_id.asc())
    )
    rel_rows = (await session.execute(rel_stmt)).all()
    relations: list[RelatedAnimeItem] = []
    for r in rel_rows:
        rm = r._mapping
        rel_is_adult = bool(rm["is_adult"]) if rm["is_adult"] is not None else False
        if rel_is_adult and not show_adult:
            continue
        relations.append(
            RelatedAnimeItem(
                anilist_id=int(rm["related_anilist_id"]),
                relation_type=rm["relation_type"],
                media_id=rm["media_id"],
                display_title=rm["display_title"],
                title_english=rm["title_english"],
                title_romaji=rm["title_romaji"],
                format=rm["format"],
                status=rm["status"],
                season_year=rm["season_year"],
                cover_image=rm["cover_image"],
                is_adult=rel_is_adult,
            )
        )

    card = _row_to_card(row)
    return AnimeDetailResponse(
        **card.model_dump(),
        title_native=m["title_native"],
        synonyms=list(m["synonyms"] or []),
        source=m["source"],
        country_of_origin=m["country_of_origin"],
        start_date=m["start_date"],
        end_date=m["end_date"],
        duration_min=m["duration_min"],
        synopsis=m["synopsis"],
        banner_image=m["banner_image"],
        next_airing_episode=m["next_airing_episode"],
        next_airing_at=m["next_airing_at"],
        tags=tags,
        relations=relations,
    )


async def resolve_anime_by_mal_id(
    session: AsyncSession,
    mal_id: int,
) -> list[dict[str, Any]]:
    """Return matching anime entries for a given MAL ID (used by MAL imports)."""
    if mal_id <= 0:
        return []
    stmt = (
        select(
            anime_view.c.media_id,
            anime_view.c.anilist_id,
            anime_view.c.mal_id,
            anime_view.c.display_title,
            anime_view.c.episodes,
            anime_view.c.is_adult,
        )
        .where(anime_view.c.mal_id == mal_id)
        .order_by(anime_view.c.anilist_id.asc())
    )
    rows = (await session.execute(stmt)).all()
    out = []
    for r in rows:
        if hasattr(r, "_mapping"):
            m = r._mapping
            out.append(
                {
                    "media_id": m["media_id"],
                    "anilist_id": int(m["anilist_id"]),
                    "mal_id": int(m["mal_id"]) if m.get("mal_id") is not None else mal_id,
                    "title": str(m.get("display_title") or f"Anime #{m['anilist_id']}"),
                    "episodes": m.get("episodes"),
                    "is_adult": bool(m.get("is_adult")),
                }
            )
        else:
            out.append(
                {
                    "media_id": r[0],
                    "anilist_id": int(r[1]),
                    "mal_id": int(r[2]),
                    "title": str(r[3] or f"Anime #{r[1]}"),
                    "episodes": r[4],
                    "is_adult": bool(r[5]),
                }
            )
    return out


async def get_anime_summaries_by_media_ids(
    session: AsyncSession,
    media_ids: Sequence[uuid.UUID],
) -> dict[uuid.UUID, dict[str, Any]]:
    """Fetch lightweight summary metadata for multiple anime media_ids."""
    if not media_ids:
        return {}
    stmt = select(
        anime_view.c.media_id,
        anime_view.c.anilist_id,
        anime_view.c.display_title,
        anime_view.c.season_year,
        anime_view.c.cover_image,
        anime_view.c.is_adult,
        anime_view.c.episodes,
        anime_view.c.duration_min,
    ).where(anime_view.c.media_id.in_(media_ids))
    rows = (await session.execute(stmt)).all()
    out: dict[uuid.UUID, dict[str, Any]] = {}
    for r in rows:
        if hasattr(r, "_mapping"):
            m = r._mapping
            out[m["media_id"]] = {
                "anilist_id": int(m["anilist_id"]),
                "title": m.get("display_title"),
                "release_year": m.get("season_year"),
                "poster_path": m.get("cover_image"),
                "is_adult": bool(m.get("is_adult")),
                "episodes": m.get("episodes"),
                "total_episodes": m.get("episodes"),
                "duration_min": m.get("duration_min"),
            }
        else:
            out[r[0]] = {
                "anilist_id": int(r[1]),
                "title": r[2],
                "release_year": r[3],
                "poster_path": r[4],
                "is_adult": bool(r[5]),
                "episodes": r[6],
                "total_episodes": r[6],
                "duration_min": r[7],
            }
    return out
