"""Anime catalog query service reading from anime_view with keyset pagination."""

from __future__ import annotations

import base64
import json
import uuid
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
)

# Lightweight sa.table constructs to query user tracking tables without importing app.tracking
_library_entries_table = sa.table(
    "library_entries",
    sa.column("user_id", UUID(as_uuid=True)),
    sa.column("media_id", UUID(as_uuid=True)),
)
_watch_events_table = sa.table(
    "watch_events",
    sa.column("user_id", UUID(as_uuid=True)),
    sa.column("media_id", UUID(as_uuid=True)),
)
_ratings_table = sa.table(
    "ratings",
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

# SQLAlchemy table representation of the anime_view SQL view
anime_view_table = sa.table(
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


def encode_cursor(sort_val: Any, anilist_id: int) -> str:
    """Encode keyset pagination cursor `(sort_value, anilist_id)`."""
    payload = {
        "v": str(sort_val) if sort_val is not None else None,
        "id": anilist_id,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_cursor(
    cursor: str, *, is_decimal: bool = False
) -> tuple[Decimal | int | None, int]:
    """Decode keyset pagination cursor `(sort_value, anilist_id)`."""
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        val = data.get("v")
        anilist_id = int(data["id"])
        if val is None:
            return None, anilist_id
        return (Decimal(str(val)) if is_decimal else int(Decimal(str(val)))), anilist_id
    except Exception as exc:
        raise ValueError(f"Invalid pagination cursor: {cursor}") from exc


def _row_to_card(row: Any) -> AnimeCardItem:
    m = row._mapping
    return AnimeCardItem(
        media_id=m["media_id"],
        anilist_id=m["anilist_id"],
        mal_id=m["mal_id"],
        display_title=m["display_title"] or m["title_english"] or m["title_romaji"] or "Unknown",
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
        mal_score=float(m["mal_score"]) if m["mal_score"] is not None else None,
        mal_members=m["mal_members"],
        mal_url=m["mal_url"],
    )


async def list_anime(
    session: AsyncSession,
    *,
    show_adult: bool = False,
    q: str | None = None,
    season: str | None = None,
    season_year: int | None = None,
    format_filter: str | None = None,
    status_filter: str | None = None,
    genre: str | None = None,
    studio: str | None = None,
    sort: AnimeSortField = "popularity",
    limit: int = 24,
    cursor: str | None = None,
) -> AnimeCatalogResponse:
    """Query anime_view with filters, adult policy enforcement, and keyset pagination."""
    v = anime_view_table.c
    stmt = select(anime_view_table)

    # Adult content policy (ARCHITECTURE §6 / PRD §4.2): hidden unless user enabled show_adult
    if not show_adult:
        stmt = stmt.where(v.is_adult.is_(False))

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                v.title_english.ilike(pattern),
                v.title_romaji.ilike(pattern),
                v.title_native.ilike(pattern),
            )
        )

    if season:
        stmt = stmt.where(v.season == season.strip().upper())
    if season_year is not None:
        stmt = stmt.where(v.season_year == season_year)
    if format_filter:
        stmt = stmt.where(v.format == format_filter.strip().upper())
    if status_filter:
        stmt = stmt.where(v.status == status_filter.strip().upper())
    if genre:
        stmt = stmt.where(v.genres.contains([genre.strip()]))
    if studio:
        stmt = stmt.where(v.studios.contains([studio.strip()]))

    sort_col_map = {
        "popularity": v.anilist_popularity,
        "anilist_score": v.anilist_average_score,
        "mal_score": v.mal_score,
        "mal_members": v.mal_members,
        "season_year": v.season_year,
    }
    sort_col = sort_col_map.get(sort, v.anilist_popularity)

    if cursor:
        cursor_val, cursor_id = decode_cursor(cursor, is_decimal=(sort == "mal_score"))
        if cursor_val is None:
            stmt = stmt.where(and_(sort_col.is_(None), v.anilist_id > cursor_id))
        else:
            stmt = stmt.where(
                or_(
                    sort_col < cursor_val,
                    and_(sort_col == cursor_val, v.anilist_id > cursor_id),
                    sort_col.is_(None),
                )
            )

    stmt = stmt.order_by(sort_col.desc().nulls_last(), v.anilist_id.asc()).limit(limit + 1)
    res = await session.execute(stmt)
    rows = res.fetchall()

    has_more = len(rows) > limit
    page_rows = rows[:limit]
    items = [_row_to_card(r) for r in page_rows]

    next_cursor: str | None = None
    if has_more and page_rows:
        last_mapping = page_rows[-1]._mapping
        last_sort_val = last_mapping[sort_col.name]
        next_cursor = encode_cursor(last_sort_val, int(last_mapping["anilist_id"]))

    return AnimeCatalogResponse(items=items, next_cursor=next_cursor)


async def get_anime_detail(
    session: AsyncSession,
    anilist_id: int,
    *,
    show_adult: bool = False,
    user_id: uuid.UUID | None = None,
) -> AnimeDetailResponse | None:
    """Retrieve full standalone anime entry from anime_view with tags and related entries."""
    v = anime_view_table.c
    stmt = select(anime_view_table).where(v.anilist_id == anilist_id)
    row = (await session.execute(stmt)).fetchone()
    if row is None:
        return None

    m = row._mapping
    is_adult = bool(m["is_adult"]) if m["is_adult"] is not None else False
    if is_adult and not show_adult:
        if user_id is None:
            return None
        media_id = m["media_id"]
        # Check if the user has a row for media_id in library_entries, watch_events, ratings,
        # or list_items (joined with lists on user_id)
        tracked_query = (
            select(sa.literal(1))
            .where(
                (_library_entries_table.c.user_id == user_id)
                & (_library_entries_table.c.media_id == media_id)
            )
            .union(
                select(sa.literal(1)).where(
                    (_watch_events_table.c.user_id == user_id)
                    & (_watch_events_table.c.media_id == media_id)
                ),
                select(sa.literal(1)).where(
                    (_ratings_table.c.user_id == user_id)
                    & (_ratings_table.c.media_id == media_id)
                ),
                select(sa.literal(1))
                .select_from(
                    _list_items_table.join(
                        _lists_table,
                        _list_items_table.c.list_id == _lists_table.c.id,
                    )
                )
                .where(
                    (_lists_table.c.user_id == user_id)
                    & (_list_items_table.c.media_id == media_id)
                ),
            )
            .limit(1)
        )
        is_tracked = (await session.execute(tracked_query)).scalar() is not None
        if not is_tracked:
            return None

    tags_stmt = (
        select(AnimeTag)
        .where(AnimeTag.anilist_id == anilist_id)
        .order_by(AnimeTag.rank.desc().nulls_last(), AnimeTag.tag.asc())
    )
    tags_rows = (await session.execute(tags_stmt)).scalars().all()

    rel_stmt = (
        select(
            AnimeRelation.related_anilist_id,
            AnimeRelation.relation_type,
            v.media_id,
            v.display_title,
            v.title_english,
            v.title_romaji,
            v.format,
            v.status,
            v.season_year,
            v.cover_image,
            v.is_adult,
        )
        .outerjoin(
            anime_view_table,
            v.anilist_id == AnimeRelation.related_anilist_id,
        )
        .where(AnimeRelation.anilist_id == anilist_id)
        .order_by(AnimeRelation.relation_type.asc(), AnimeRelation.related_anilist_id.asc())
    )
    rel_rows = (await session.execute(rel_stmt)).fetchall()

    relations: list[RelatedAnimeItem] = []
    for rel in rel_rows:
        rm = rel._mapping
        rel_is_adult = bool(rm["is_adult"]) if rm["is_adult"] is not None else False
        if rel_is_adult and not show_adult:
            continue
        relations.append(
            RelatedAnimeItem(
                anilist_id=rm["related_anilist_id"],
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
        tags=[AnimeTagItem.model_validate(t) for t in tags_rows],
        relations=relations,
    )


async def get_anime_summaries_by_media_ids(
    session: AsyncSession,
    media_ids: list[Any],
) -> dict[Any, dict[str, Any]]:
    """Return summary metadata keyed by media_id for tracking hydration (no model imports)."""
    if not media_ids:
        return {}
    v = anime_view_table.c
    stmt = select(
        v.media_id,
        v.anilist_id,
        v.display_title,
        v.season_year,
        v.cover_image,
        v.episodes,
        v.duration_min,
        v.is_adult,
    ).where(v.media_id.in_(media_ids))
    rows = (await session.execute(stmt)).fetchall()
    out: dict[Any, dict[str, Any]] = {}
    for r in rows:
        m = r._mapping
        out[m["media_id"]] = {
            "anilist_id": m["anilist_id"],
            "title": m["display_title"],
            "release_year": m["season_year"],
            "poster_path": m["cover_image"],
            "episodes": m["episodes"],
            "duration_min": m["duration_min"],
            "is_adult": bool(m["is_adult"]),
        }
    return out


async def resolve_anime_by_mal_id(
    session: AsyncSession,
    mal_id: int,
) -> list[dict[str, Any]]:
    """Return all anime catalog entries matching `mal_id` (ignores show_adult per AD-3)."""
    if mal_id <= 0:
        return []
    v = anime_view_table.c
    stmt = (
        select(
            v.media_id,
            v.anilist_id,
            v.mal_id,
            v.display_title,
            v.episodes,
            v.is_adult,
        )
        .where(v.mal_id == mal_id)
        .order_by(v.anilist_id.asc())
    )
    rows = (await session.execute(stmt)).fetchall()
    return [
        {
            "media_id": r._mapping["media_id"],
            "anilist_id": int(r._mapping["anilist_id"]),
            "mal_id": int(r._mapping["mal_id"]),
            "title": r._mapping["display_title"] or f"Anime #{r._mapping['anilist_id']}",
            "episodes": r._mapping["episodes"],
            "is_adult": bool(r._mapping["is_adult"]),
        }
        for r in rows
    ]


