"""Anime catalog, seasonal trending, and detail query service."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.models import AnimeRecommendation, AnimeRelation, AnimeTag
from app.anime.schemas import (
    AnimeCardItem,
    AnimeCatalogResponse,
    AnimeDetailResponse,
    AnimeScoreSource,
    AnimeSortField,
    AnimeTagItem,
    RelatedAnimeItem,
    SortDirection,
)
from app.anime.show_lookup import (
    AnimeMatch,
    AnimeShowLookup,
    NoAnimeMatchError,
    find_tmdb_titles,
    find_tvdb_shows,
    load_anime_movie_lookup,
    load_anime_show_lookup,
)
from app.catalog.anibridge import edges_with_anilist
from app.core.datetime_utils import current_anime_season
from app.core.pagination import (
    decode_cursor as decode_shared_cursor,
)
from app.core.pagination import decode_number, shuffle_key, shuffle_order, shuffle_seed
from app.core.pagination import (
    encode_cursor as encode_shared_cursor,
)
from app.tracking.queries import (
    build_excluded_library_media_subquery,
    fetch_user_library_status_maps,
    is_media_tracked_by_user,
)

logger = logging.getLogger(__name__)

#: How many of the most popular matches the mixed order picks from (D-12)
MIX_POOL_SIZE = 400

__all__ = [
    "AnimeMatch",
    "AnimeShowLookup",
    "NoAnimeMatchError",
    "find_tmdb_titles",
    "find_tvdb_shows",
    "get_anime_detail",
    "get_anime_summaries_by_media_ids",
    "list_anime",
    "list_trending_anime",
    "load_anime_movie_lookup",
    "load_anime_show_lookup",
    "resolve_anime_by_mal_ids",
]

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

def get_current_anime_season(now: datetime | None = None) -> tuple[str, int]:
    """Return (season_name, year) for a UTC timestamp."""
    return current_anime_season(now)


def encode_cursor(
    sort_val: Any, anilist_id: int, extra: Any = None, *, seed: int | None = None
) -> str:
    if isinstance(sort_val, Decimal):
        sort_val = str(sort_val)
    payload: dict[str, Any] = {"v": sort_val, "id": anilist_id}
    if seed is not None:
        payload["seed"] = seed
    if extra is not None:
        payload["e"] = str(extra) if isinstance(extra, Decimal) else extra
    return encode_shared_cursor(payload)


class DecodedCursor:
    """Decoded keyset pagination cursor with explicit typed attributes."""

    __slots__ = ("anilist_id", "extra", "value")

    def __init__(self, value: Any, anilist_id: int, extra: Any = None) -> None:
        self.value = value
        self.anilist_id = anilist_id
        self.extra = extra

    def __iter__(self) -> Any:
        if self.extra is not None:
            return iter((self.value, self.anilist_id, self.extra))
        return iter((self.value, self.anilist_id))

    def __getitem__(self, index: int) -> Any:
        return (self.value, self.anilist_id, self.extra)[index]

    def __len__(self) -> int:
        return 3 if self.extra is not None else 2


def decode_cursor(cursor: str, *, is_decimal: bool = False) -> DecodedCursor:
    try:
        data = decode_shared_cursor(cursor, required_keys=("id",))
        v = data.get("v")
        if is_decimal and v is not None:
            v = Decimal(str(v))
        return DecodedCursor(v, decode_number(data["id"], int), data.get("e"))
    except Exception as exc:
        raise ValueError(f"Invalid pagination cursor: {cursor}") from exc


def _coerce_anime_cursor_value(sort_field: str, raw_val: Any) -> Any:
    if raw_val is None:
        return None
    if sort_field == "mal_score":
        return decode_number(raw_val, Decimal)
    if sort_field in ("popularity", "anilist_score", "mal_members", "season_year"):
        return decode_number(raw_val, int)
    return str(raw_val)


def _apply_anime_keyset(
    stmt: Any,
    sort_col: Any,
    id_col: Any,
    cursor_val: Any,
    cursor_id: int,
    *,
    sort_dir: Literal["asc", "desc"],
) -> Any:
    if cursor_val is None:
        return stmt.where(sa.and_(sort_col.is_(None), id_col > cursor_id))
    if sort_dir == "desc":
        return stmt.where(
            sa.or_(
                sort_col < cursor_val,
                sa.and_(sort_col == cursor_val, id_col > cursor_id),
                sort_col.is_(None),
            )
        )
    return stmt.where(
        sa.or_(
            sort_col > cursor_val,
            sa.and_(sort_col == cursor_val, id_col > cursor_id),
            sort_col.is_(None),
        )
    )


def _resolve_hide_unmapped(
    hide_unmapped: bool | None,
    user_preferences: dict[str, Any] | None,
) -> bool:
    if hide_unmapped is not None:
        return bool(hide_unmapped)
    if not user_preferences:
        return False
    return bool(
        user_preferences.get("hide_unmapped_anime")
        or (user_preferences.get("anime") or {}).get("hide_unmapped_anime")
    )


def _anibridge_mapped_exists_clause() -> sa.ColumnElement[bool]:
    return exists(
        select(1).where(edges_with_anilist("tmdb_show", [anime_view.c.anilist_id]))
    )


async def _get_user_anime_library_map(
    session: AsyncSession,
    user_id: uuid.UUID | None,
    media_ids: Sequence[uuid.UUID],
) -> dict[uuid.UUID, str]:
    maps = await fetch_user_library_status_maps(session, user_id, media_ids=media_ids)
    return dict(maps["by_media_id"])


def _row_to_card(row: Any, lib_map: dict[uuid.UUID, str] | None = None) -> AnimeCardItem:
    m = row._mapping
    mid: uuid.UUID = m["media_id"]
    lib_status = (lib_map or {}).get(mid)
    return AnimeCardItem(
        media_id=mid,
        anilist_id=m["anilist_id"],
        mal_id=m["mal_id"],
        display_title=m["display_title"] or f"Anime #{m['anilist_id']}",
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
        in_library=lib_status is not None,
        library_status=lib_status,
    )


async def list_anime(
    session: AsyncSession,
    *,
    q: str | None = None,
    season: str | None = None,
    season_year: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    format: str | None = None,
    format_filter: str | None = None,
    status: str | None = None,
    status_filter: str | None = None,
    genre: str | Sequence[str] | None = None,
    excluded_genre: str | Sequence[str] | None = None,
    studio: str | Sequence[str] | None = None,
    min_score: float | None = None,
    score_source: AnimeScoreSource = "anilist",
    runtime_min: int | None = None,
    runtime_max: int | None = None,
    exclude_status: Sequence[str] | None = None,
    show_adult: bool = False,
    sort: AnimeSortField = "popularity",
    sort_dir: SortDirection = "desc",
    limit: int = 24,
    cursor: str | None = None,
    user_id: uuid.UUID | None = None,
    hide_unmapped: bool | None = None,
    hide_unreleased: bool = False,
    user_preferences: dict[str, Any] | None = None,
) -> AnimeCatalogResponse:
    """Query local anime_view with filters and keyset pagination."""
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
    if season:
        stmt = stmt.where(anime_view.c.season == season.strip().upper())
    if season_year is not None:
        stmt = stmt.where(anime_view.c.season_year == season_year)
    if year_from is not None:
        stmt = stmt.where(anime_view.c.season_year >= year_from)
    if year_to is not None:
        stmt = stmt.where(anime_view.c.season_year <= year_to)

    eff_format = format or format_filter
    if eff_format:
        stmt = stmt.where(anime_view.c.format == eff_format.strip().upper())

    eff_status = status or status_filter
    if eff_status:
        stmt = stmt.where(anime_view.c.status == eff_status.strip().upper())

    if hide_unreleased:
        stmt = stmt.where(anime_view.c.status.is_distinct_from("NOT_YET_RELEASED"))

    if _resolve_hide_unmapped(hide_unmapped, user_preferences):
        stmt = stmt.where(_anibridge_mapped_exists_clause())

    if genre:
        genres_list = [genre] if isinstance(genre, str) else list(genre)
        for g in genres_list:
            if g and g.strip():
                stmt = stmt.where(sa.any_(anime_view.c.genres) == g.strip())

    if excluded_genre:
        ex_genres_list = (
            [excluded_genre] if isinstance(excluded_genre, str) else list(excluded_genre)
        )
        for g in ex_genres_list:
            if g and g.strip():
                stmt = stmt.where(~(sa.any_(anime_view.c.genres) == g.strip()))

    if studio:
        studios_list = [studio] if isinstance(studio, str) else list(studio)
        for s in studios_list:
            if s and s.strip():
                stmt = stmt.where(sa.any_(anime_view.c.studios) == s.strip())

    if min_score is not None:
        if score_source == "mal":
            stmt = stmt.where(anime_view.c.mal_score >= min_score)
        else:
            min_anilist = round(min_score * 10) if min_score <= 10 else round(min_score)
            stmt = stmt.where(anime_view.c.anilist_average_score >= min_anilist)

    if runtime_min is not None:
        stmt = stmt.where(anime_view.c.duration_min >= runtime_min)
    if runtime_max is not None:
        stmt = stmt.where(anime_view.c.duration_min <= runtime_max)

    if user_id and exclude_status:
        stmt = stmt.where(
            anime_view.c.media_id.not_in(
                build_excluded_library_media_subquery(user_id, exclude_status)
            )
        )

    popularity_sort: AnimeSortField = "mal_members" if score_source == "mal" else "popularity"
    if sort == "mix" and q and q.strip():
        # A search for a title is no place for a random order
        sort, sort_dir = popularity_sort, "desc"

    sort_col_map: dict[AnimeSortField, Any] = {
        "popularity": anime_view.c.anilist_popularity,
        "anilist_score": anime_view.c.anilist_average_score,
        "mal_score": anime_view.c.mal_score,
        "mal_members": anime_view.c.mal_members,
        "season_year": anime_view.c.season_year,
        "title": anime_view.c.display_title,
    }
    seed: int | None = None
    if sort == "mix":
        seed = shuffle_seed(cursor)
        pool = (
            stmt.with_only_columns(anime_view.c.anilist_id)
            .order_by(
                sort_col_map[popularity_sort].desc().nulls_last(), anime_view.c.anilist_id.asc()
            )
            .limit(MIX_POOL_SIZE)
            .subquery()
        )
        stmt = select(anime_view).where(anime_view.c.anilist_id.in_(select(pool.c.anilist_id)))
        sort_col, sort_dir = shuffle_order(seed, anime_view.c.anilist_id), "asc"
    else:
        sort_col = sort_col_map[sort]

    if cursor:
        decoded = decode_cursor(cursor)
        c_val = _coerce_anime_cursor_value(sort, decoded.value)
        stmt = _apply_anime_keyset(
            stmt,
            sort_col,
            anime_view.c.anilist_id,
            c_val,
            decoded.anilist_id,
            sort_dir=sort_dir,
        )

    order_expr = (
        sort_col.desc().nulls_last()
        if sort_dir == "desc"
        else sort_col.asc().nulls_last()
    )
    stmt = stmt.order_by(order_expr, anime_view.c.anilist_id.asc()).limit(limit + 1)

    rows = (await session.execute(stmt)).all()
    has_more = len(rows) > limit
    kept = rows[:limit]

    lib_map = await _get_user_anime_library_map(
        session, user_id, [r._mapping["media_id"] for r in kept]
    )
    items = [_row_to_card(r, lib_map) for r in kept]

    next_cursor: str | None = None
    if has_more and kept:
        last_m = kept[-1]._mapping
        last_id = last_m["anilist_id"]
        if seed is not None:
            next_cursor = encode_cursor(shuffle_key(seed, last_id), last_id, seed=seed)
        else:
            next_cursor = encode_cursor(last_m[sort_col_map[sort].name], last_id)

    return AnimeCatalogResponse(items=items, next_cursor=next_cursor)


async def list_trending_anime(
    session: AsyncSession,
    *,
    season: str | None = None,
    season_year: int | None = None,
    show_adult: bool = False,
    exclude_status: Sequence[str] | None = None,
    limit: int = 24,
    cursor: str | None = None,
    user_id: uuid.UUID | None = None,
    now: datetime | None = None,
    hide_unmapped: bool | None = None,
    user_preferences: dict[str, Any] | None = None,
    hide_unreleased: bool = False,
) -> AnimeCatalogResponse:
    """Return current season anime ranked by MAL members with AniList popularity fallback (D-5)."""
    cur_season, cur_year = get_current_anime_season(now)
    eff_season = (season or cur_season).strip().upper()
    eff_year = season_year if season_year is not None else cur_year
    today_iso = (now or datetime.now(UTC)).date().isoformat()

    mal_sort = sa.func.coalesce(anime_view.c.mal_members, -1)
    pop_sort = sa.func.coalesce(anime_view.c.anilist_popularity, -1)

    stmt = select(anime_view).where(
        anime_view.c.season == eff_season,
        anime_view.c.season_year == eff_year,
        anime_view.c.status.is_distinct_from("NOT_YET_RELEASED"),
    )
    if hide_unreleased:
        stmt = stmt.where(
            anime_view.c.start_date.is_not(None),
            anime_view.c.start_date <= today_iso,
        )
    else:
        stmt = stmt.where(
            or_(
                anime_view.c.start_date.is_(None),
                anime_view.c.start_date <= today_iso,
            ),
        )

    if not show_adult:
        stmt = stmt.where(anime_view.c.is_adult.is_(False))

    if _resolve_hide_unmapped(hide_unmapped, user_preferences):
        stmt = stmt.where(_anibridge_mapped_exists_clause())

    if user_id and exclude_status:
        stmt = stmt.where(
            anime_view.c.media_id.not_in(
                build_excluded_library_media_subquery(user_id, exclude_status)
            )
        )

    if cursor:
        raw_mal, c_id, raw_pop = decode_cursor(cursor)
        c_mal = decode_number(raw_mal, int) if raw_mal is not None else -1
        c_pop = decode_number(raw_pop, int) if raw_pop is not None else -1
        stmt = stmt.where(
            or_(
                mal_sort < c_mal,
                and_(mal_sort == c_mal, pop_sort < c_pop),
                and_(
                    mal_sort == c_mal,
                    pop_sort == c_pop,
                    anime_view.c.anilist_id > c_id,
                ),
            )
        )

    stmt = stmt.order_by(
        mal_sort.desc(),
        pop_sort.desc(),
        anime_view.c.anilist_id.asc(),
    ).limit(limit + 1)

    rows = (await session.execute(stmt)).all()
    has_more = len(rows) > limit
    kept = rows[:limit]

    lib_map = await _get_user_anime_library_map(
        session, user_id, [r._mapping["media_id"] for r in kept]
    )
    items = [_row_to_card(r, lib_map) for r in kept]

    next_cursor: str | None = None
    if has_more and kept:
        last_m = kept[-1]._mapping
        last_mal = last_m["mal_members"] if last_m["mal_members"] is not None else -1
        last_pop = (
            last_m["anilist_popularity"]
            if last_m["anilist_popularity"] is not None
            else -1
        )
        next_cursor = encode_cursor(last_mal, last_m["anilist_id"], extra=last_pop)

    return AnimeCatalogResponse(
        items=items,
        next_cursor=next_cursor,
        season=eff_season,
        season_year=eff_year,
    )


async def is_adult_hidden(session: AsyncSession, anime: Any, user_id: uuid.UUID | None) -> bool:
    """Whether an entry is adult and not tracked, for a user who doesn't show adult titles."""
    return bool(anime["is_adult"]) and (
        user_id is None or not await is_media_tracked_by_user(session, user_id, anime["media_id"])
    )


async def is_anime_visible(session: AsyncSession, anilist_id: int, user_id: uuid.UUID) -> bool:
    """False for an entry that `get_anime_detail` hides from a user without adult titles."""
    stmt = select(anime_view.c.is_adult, anime_view.c.media_id).where(
        anime_view.c.anilist_id == anilist_id
    )
    row = (await session.execute(stmt)).mappings().first()
    return row is None or not await is_adult_hidden(session, row, user_id)


async def get_anime_detail(
    session: AsyncSession,
    anilist_id: int,
    *,
    user_id: uuid.UUID | None = None,
    show_adult: bool = False,
) -> AnimeDetailResponse | None:
    """Return full standalone anime entry detail with tags and related anime links."""
    stmt = select(anime_view).where(anime_view.c.anilist_id == anilist_id)
    row = (await session.execute(stmt)).first()
    if row is None:
        return None

    m = row._mapping
    if not show_adult and await is_adult_hidden(session, m, user_id):
        return None

    lib_map = await _get_user_anime_library_map(session, user_id, [m["media_id"]])
    card = _row_to_card(row, lib_map)

    tags_stmt = (
        select(AnimeTag)
        .where(AnimeTag.anilist_id == anilist_id)
        .order_by(AnimeTag.rank.desc().nulls_last(), AnimeTag.tag.asc())
    )
    tag_rows = (await session.execute(tags_stmt)).scalars().all()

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
        .order_by(AnimeRelation.relation_type.asc(), AnimeRelation.related_anilist_id.asc())
    )
    rel_rows = (await session.execute(rel_stmt)).mappings().all()
    relations = [
        RelatedAnimeItem(
            anilist_id=r["related_anilist_id"],
            relation_type=r["relation_type"],
            media_id=r["media_id"],
            display_title=r["display_title"] or f"Anime #{r['related_anilist_id']}",
            title_english=r["title_english"],
            title_romaji=r["title_romaji"],
            format=r["format"],
            status=r["status"],
            season_year=r["season_year"],
            cover_image=r["cover_image"],
            is_adult=bool(r["is_adult"]),
        )
        for r in rel_rows
        if show_adult or not r["is_adult"]
    ]

    similar = await _get_similar_anime_cards(
        session,
        anilist_id=anilist_id,
        genres=card.genres,
        excluded_anilist_ids={anilist_id} | {rel.anilist_id for rel in relations},
        show_adult=show_adult,
        user_id=user_id,
    )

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
        tags=[AnimeTagItem.model_validate(t) for t in tag_rows],
        relations=relations,
        similar=similar,
    )


MAX_SIMILAR_ANIME = 12


async def _get_similar_anime_cards(
    session: AsyncSession,
    *,
    anilist_id: int,
    genres: list[str],
    excluded_anilist_ids: set[int],
    show_adult: bool,
    user_id: uuid.UUID | None,
) -> list[AnimeCardItem]:
    """Return up to 12 similar anime entries from anime_recommendations + genre fallback."""
    rec_stmt = (
        select(anime_view)
        .join(
            AnimeRecommendation,
            AnimeRecommendation.rec_anilist_id == anime_view.c.anilist_id,
        )
        .where(
            AnimeRecommendation.anilist_id == anilist_id,
            anime_view.c.anilist_id.not_in(excluded_anilist_ids),
        )
        .order_by(AnimeRecommendation.rating.desc(), AnimeRecommendation.rec_anilist_id.asc())
        .limit(MAX_SIMILAR_ANIME)
    )
    if not show_adult:
        rec_stmt = rec_stmt.where(anime_view.c.is_adult.is_(False))
    kept_rows = list((await session.execute(rec_stmt)).all())

    if len(kept_rows) < MAX_SIMILAR_ANIME and genres:
        genre_set = set(genres)
        seen = excluded_anilist_ids | {r._mapping["anilist_id"] for r in kept_rows}
        genre_stmt = select(anime_view).where(
            or_(*[sa.any_(anime_view.c.genres) == g for g in list(genre_set)[:4]])
        )
        if not show_adult:
            genre_stmt = genre_stmt.where(anime_view.c.is_adult.is_(False))
        genre_stmt = genre_stmt.order_by(
            anime_view.c.anilist_popularity.desc().nulls_last(),
            anime_view.c.anilist_id.asc(),
        ).limit(40)
        candidates = [
            r
            for r in (await session.execute(genre_stmt)).all()
            if r._mapping["anilist_id"] not in seen
        ]
        # Most shared genres first; the query already sorts by popularity
        candidates.sort(
            key=lambda r: len(genre_set & set(r._mapping["genres"] or [])), reverse=True
        )
        kept_rows += candidates[: MAX_SIMILAR_ANIME - len(kept_rows)]

    if not kept_rows:
        return []
    lib_map = await _get_user_anime_library_map(
        session, user_id, [r._mapping["media_id"] for r in kept_rows]
    )
    return [_row_to_card(r, lib_map) for r in kept_rows]


async def get_anime_summaries_by_media_ids(
    session: AsyncSession,
    media_ids: Sequence[uuid.UUID],
) -> dict[uuid.UUID, dict[str, Any]]:
    """Return lightweight metadata summaries for tracking hydration."""
    if not media_ids:
        return {}
    stmt = select(
        anime_view.c.media_id,
        anime_view.c.anilist_id,
        anime_view.c.display_title,
        anime_view.c.season_year,
        anime_view.c.cover_image,
        anime_view.c.banner_image,
        anime_view.c.is_adult,
        anime_view.c.episodes,
        anime_view.c.duration_min,
    ).where(anime_view.c.media_id.in_(list(media_ids)))

    rows = (await session.execute(stmt)).mappings().all()
    return {
        m["media_id"]: {
            "anilist_id": m["anilist_id"],
            "title": m["display_title"],
            "release_year": m["season_year"],
            "poster_path": m["cover_image"],
            "backdrop_path": m["banner_image"],
            "is_adult": m["is_adult"],
            "episodes": m["episodes"],
            "total_episodes": m["episodes"],
            "duration_min": m["duration_min"],
        }
        for m in rows
    }


async def resolve_anime_by_mal_ids(
    session: AsyncSession,
    mal_ids: Sequence[int],
) -> dict[int, list[dict[str, Any]]]:
    """Batch-resolve multiple mal_ids in a single query for MAL XML import."""
    clean_ids = sorted({int(mid) for mid in mal_ids if int(mid) > 0})
    if not clean_ids:
        return {}
    stmt = (
        select(
            anime_view.c.media_id,
            anime_view.c.anilist_id,
            anime_view.c.mal_id,
            anime_view.c.display_title,
            anime_view.c.episodes,
            anime_view.c.is_adult,
        )
        .where(anime_view.c.mal_id.in_(clean_ids))
        .order_by(anime_view.c.anilist_id.asc())
    )
    rows = (await session.execute(stmt)).mappings().all()
    grouped: dict[int, list[dict[str, Any]]] = {}
    for m in rows:
        grouped.setdefault(m["mal_id"], []).append(
            {
                "media_id": m["media_id"],
                "anilist_id": m["anilist_id"],
                "mal_id": m["mal_id"],
                "title": m["display_title"] or f"Anime #{m['anilist_id']}",
                "episodes": m["episodes"],
                "is_adult": m["is_adult"],
            }
        )
    return grouped

