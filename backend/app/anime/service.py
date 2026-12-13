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
from app.catalog.anibridge import AniBridgeMapping
from app.core.datetime_utils import current_anime_season
from app.core.pagination import (
    decode_cursor as decode_shared_cursor,
)
from app.core.pagination import (
    encode_cursor as encode_shared_cursor,
)
from app.tracking.queries import (
    build_excluded_library_media_subquery,
    fetch_user_library_status_maps,
    is_media_tracked_by_user,
)

logger = logging.getLogger(__name__)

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


def encode_cursor(sort_val: Any, anilist_id: int, extra: Any = None) -> str:
    if isinstance(sort_val, Decimal):
        sort_val = str(sort_val)
    payload: dict[str, Any] = {"v": sort_val, "id": anilist_id}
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
        return DecodedCursor(v, int(data["id"]), data.get("e"))
    except Exception as exc:
        raise ValueError(f"Invalid pagination cursor: {cursor}") from exc


def _coerce_anime_cursor_value(sort_field: str, raw_val: Any) -> Any:
    if raw_val is None:
        return None
    if sort_field == "mal_score":
        return Decimal(str(raw_val))
    if sort_field in ("popularity", "anilist_score", "mal_members", "season_year"):
        return int(raw_val)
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
        select(1).where(
            or_(
                and_(
                    AniBridgeMapping.source_provider == "anilist",
                    AniBridgeMapping.source_id == anime_view.c.anilist_id,
                ),
                and_(
                    AniBridgeMapping.target_provider == "anilist",
                    AniBridgeMapping.target_id == anime_view.c.anilist_id,
                ),
            )
        )
    )


async def _get_user_anime_library_map(
    session: AsyncSession,
    user_id: uuid.UUID | None,
    media_ids: Sequence[uuid.UUID],
) -> dict[uuid.UUID, str]:
    maps = await fetch_user_library_status_maps(session, user_id, media_ids=media_ids)
    return dict(maps["by_media_id"])


async def _is_media_tracked_by_user(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
) -> bool:
    """Return True if the user tracks this media in library (AD-4)."""
    return await is_media_tracked_by_user(session, user_id, media_id)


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
                stmt = stmt.where(anime_view.c.genres.any(g.strip()))

    if excluded_genre:
        ex_genres_list = (
            [excluded_genre] if isinstance(excluded_genre, str) else list(excluded_genre)
        )
        for g in ex_genres_list:
            if g and g.strip():
                stmt = stmt.where(~anime_view.c.genres.any(g.strip()))

    if studio:
        studios_list = [studio] if isinstance(studio, str) else list(studio)
        for s in studios_list:
            if s and s.strip():
                stmt = stmt.where(anime_view.c.studios.any(s.strip()))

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

    sort_col_map: dict[AnimeSortField, Any] = {
        "popularity": anime_view.c.anilist_popularity,
        "anilist_score": anime_view.c.anilist_average_score,
        "mal_score": anime_view.c.mal_score,
        "mal_members": anime_view.c.mal_members,
        "season_year": anime_view.c.season_year,
        "title": anime_view.c.display_title,
    }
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
        col_key = {
            "popularity": "anilist_popularity",
            "anilist_score": "anilist_average_score",
            "mal_score": "mal_score",
            "mal_members": "mal_members",
            "season_year": "season_year",
            "title": "display_title",
        }[sort]
        next_cursor = encode_cursor(last_m[col_key], last_m["anilist_id"])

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
        c_mal = int(raw_mal) if raw_mal is not None else -1
        c_pop = int(raw_pop) if raw_pop is not None else -1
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


async def get_anime_detail(
    session: AsyncSession,
    anilist_id: int,
    *,
    user_id: uuid.UUID | None = None,
    show_adult: bool = False,
) -> AnimeDetailResponse | None:
    """Return full standalone anime entry detail with tags and related anime links."""
    stmt = select(anime_view).where(anime_view.c.anilist_id == anilist_id)
    exec_res = await session.execute(stmt)
    first_fn = getattr(exec_res, "first", None) or getattr(exec_res, "fetchone", None)
    row = first_fn() if first_fn else None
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
    rel_rows = (await session.execute(rel_stmt)).all()
    relations: list[RelatedAnimeItem] = []
    for r in rel_rows:
        if hasattr(r, "_mapping"):
            rm = r._mapping
            rel_aid = rm["related_anilist_id"]
            rel_type = rm["relation_type"]
            rel_mid = rm.get("media_id")
            rel_title = rm.get("display_title") or f"Anime #{rel_aid}"
            rel_eng = rm.get("title_english")
            rel_rom = rm.get("title_romaji")
            rel_fmt = rm.get("format")
            rel_status = rm.get("status")
            rel_year = rm.get("season_year")
            rel_img = rm.get("cover_image")
            rel_adult = bool(rm.get("is_adult", False))
        elif isinstance(r, (tuple, list)):
            rel_adult = bool(r[10]) if len(r) > 10 and r[10] is not None else False
            rel_aid = r[0]
            rel_type = r[1]
            rel_mid = r[2] if len(r) > 2 else None
            rel_title = (r[3] if len(r) > 3 else None) or f"Anime #{r[0]}"
            rel_eng = r[4] if len(r) > 4 else None
            rel_rom = r[5] if len(r) > 5 else None
            rel_fmt = r[6] if len(r) > 6 else None
            rel_status = r[7] if len(r) > 7 else None
            rel_year = r[8] if len(r) > 8 else None
            rel_img = r[9] if len(r) > 9 else None
        else:
            continue
        if rel_adult and not show_adult:
            continue
        relations.append(
            RelatedAnimeItem(
                anilist_id=rel_aid,
                relation_type=rel_type,
                media_id=rel_mid,
                display_title=rel_title,
                title_english=rel_eng,
                title_romaji=rel_rom,
                format=rel_fmt,
                status=rel_status,
                season_year=rel_year,
                cover_image=rel_img,
                is_adult=rel_adult,
            )
        )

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
    kept_rows: list[Any] = []
    seen_aids: set[int] = set(excluded_anilist_ids)

    try:
        rec_stmt = (
            select(AnimeRecommendation)
            .where(AnimeRecommendation.anilist_id == anilist_id)
            .order_by(
                AnimeRecommendation.rating.desc(),
                AnimeRecommendation.rec_anilist_id.asc(),
            )
            .limit(MAX_SIMILAR_ANIME * 2)
        )
        rec_objs = (await session.execute(rec_stmt)).scalars().all()
        rec_ids: list[int] = []
        for robj in rec_objs:
            rec_aid = getattr(robj, "rec_anilist_id", None)
            if isinstance(rec_aid, int) and rec_aid not in seen_aids:
                rec_ids.append(rec_aid)

        if rec_ids:
            v_stmt = select(anime_view).where(anime_view.c.anilist_id.in_(rec_ids))
            if not show_adult:
                v_stmt = v_stmt.where(anime_view.c.is_adult.is_(False))
            v_rows = (await session.execute(v_stmt)).all()
            by_aid: dict[int, Any] = {}
            for vr in v_rows:
                if hasattr(vr, "_mapping") and "anilist_id" in vr._mapping:
                    by_aid[int(vr._mapping["anilist_id"])] = vr
            for rid in rec_ids:
                if rid in by_aid and rid not in seen_aids:
                    vr = by_aid[rid]
                    if not show_adult and bool(vr._mapping.get("is_adult")):
                        continue
                    seen_aids.add(rid)
                    kept_rows.append(vr)
                    if len(kept_rows) >= MAX_SIMILAR_ANIME:
                        break
    except Exception as exc:
        logger.debug("Failed to query anime_recommendations for %s: %s", anilist_id, exc)

    if len(kept_rows) < MAX_SIMILAR_ANIME and genres:
        try:
            genre_set = {g for g in genres if g}
            g_stmt = select(anime_view).where(
                or_(*[anime_view.c.genres.any(g) for g in list(genre_set)[:4]])
            )
            if not show_adult:
                g_stmt = g_stmt.where(anime_view.c.is_adult.is_(False))
            g_stmt = g_stmt.order_by(
                anime_view.c.anilist_popularity.desc().nulls_last(),
                anime_view.c.anilist_id.asc(),
            ).limit(40)
            g_rows = (await session.execute(g_stmt)).all()
            scored_candidates: list[tuple[int, int, Any]] = []
            for gr in g_rows:
                if not hasattr(gr, "_mapping"):
                    continue
                gm = gr._mapping
                gaid = gm.get("anilist_id")
                if not isinstance(gaid, int) or gaid in seen_aids:
                    continue
                if not show_adult and bool(gm.get("is_adult")):
                    continue
                row_genres = set(gm.get("genres") or [])
                overlap = len(genre_set & row_genres)
                if overlap <= 0:
                    continue
                pop = int(gm.get("anilist_popularity") or 0)
                scored_candidates.append((overlap, pop, gr))

            scored_candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
            for _, _, gr in scored_candidates:
                gaid = int(gr._mapping["anilist_id"])
                if gaid not in seen_aids:
                    seen_aids.add(gaid)
                    kept_rows.append(gr)
                    if len(kept_rows) >= MAX_SIMILAR_ANIME:
                        break
        except Exception as exc:
            logger.debug("Failed to query genre fallback for anime %s: %s", anilist_id, exc)

    if not kept_rows:
        return []

    lib_map = await _get_user_anime_library_map(
        session,
        user_id,
        [r._mapping["media_id"] for r in kept_rows if hasattr(r, "_mapping")],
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
        anime_view.c.is_adult,
        anime_view.c.episodes,
        anime_view.c.duration_min,
    ).where(anime_view.c.media_id.in_(list(media_ids)))

    rows = (await session.execute(stmt)).all()
    out: dict[uuid.UUID, dict[str, Any]] = {}
    for r in rows:
        if hasattr(r, "_mapping"):
            m = r._mapping
            mid = m["media_id"]
            out[mid] = {
                "anilist_id": int(m["anilist_id"]),
                "title": m.get("display_title"),
                "release_year": m.get("season_year"),
                "poster_path": m.get("cover_image"),
                "is_adult": bool(m.get("is_adult", False)),
                "episodes": m.get("episodes"),
                "total_episodes": m.get("episodes"),
                "duration_min": m.get("duration_min"),
            }
        elif isinstance(r, (tuple, list)) and len(r) >= 8:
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


async def resolve_anime_by_mal_id(
    session: AsyncSession,
    mal_id: int,
) -> list[dict[str, Any]]:
    """Return all anime_view rows matching `mal_id` (used for MAL XML import)."""
    if mal_id <= 0:
        return []
    stmt = (
        select(
            anime_view.c.media_id,
            anime_view.c.anilist_id,
            anime_view.c.display_title,
            anime_view.c.episodes,
            anime_view.c.is_adult,
        )
        .where(anime_view.c.mal_id == mal_id)
        .order_by(anime_view.c.anilist_id.asc())
    )
    rows = (await session.execute(stmt)).all()
    results: list[dict[str, Any]] = []
    for r in rows:
        row_any: Any = r
        if hasattr(row_any, "_mapping"):
            m = row_any._mapping
            results.append(
                {
                    "media_id": m["media_id"],
                    "anilist_id": int(m["anilist_id"]),
                    "mal_id": int(m.get("mal_id", mal_id)),
                    "title": str(m.get("display_title") or f"Anime #{m['anilist_id']}"),
                    "episodes": m.get("episodes"),
                    "is_adult": bool(m.get("is_adult", False)),
                }
            )
        elif isinstance(row_any, (tuple, list)):
            if len(row_any) >= 6:
                results.append(
                    {
                        "media_id": row_any[0],
                        "anilist_id": int(row_any[1]),
                        "mal_id": int(row_any[2]),
                        "title": str(row_any[3] or f"Anime #{row_any[1]}"),
                        "episodes": row_any[4],
                        "is_adult": bool(row_any[5]),
                    }
                )
            else:
                results.append(
                    {
                        "media_id": row_any[0],
                        "anilist_id": int(row_any[1]),
                        "mal_id": mal_id,
                        "title": str(row_any[2] or f"Anime #{row_any[1]}"),
                        "episodes": row_any[3] if len(row_any) > 3 else None,
                        "is_adult": bool(row_any[4]) if len(row_any) > 4 else False,
                    }
                )
    return results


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
    rows = (await session.execute(stmt)).all()
    grouped: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        row_any: Any = r
        if hasattr(row_any, "_mapping"):
            m = row_any._mapping
            mid_val = int(m["mal_id"])
            grouped.setdefault(mid_val, []).append(
                {
                    "media_id": m["media_id"],
                    "anilist_id": int(m["anilist_id"]),
                    "mal_id": mid_val,
                    "title": str(m.get("display_title") or f"Anime #{m['anilist_id']}"),
                    "episodes": m.get("episodes"),
                    "is_adult": bool(m.get("is_adult", False)),
                }
            )
        elif isinstance(row_any, (tuple, list)) and len(row_any) >= 6:
            mid_val = int(row_any[2])
            grouped.setdefault(mid_val, []).append(
                {
                    "media_id": row_any[0],
                    "anilist_id": int(row_any[1]),
                    "mal_id": mid_val,
                    "title": str(row_any[3] or f"Anime #{row_any[1]}"),
                    "episodes": row_any[4],
                    "is_adult": bool(row_any[5]),
                }
            )
    return grouped

