"""Screen domain service: anime segregation, live page assembly, ensure_stored, and IMDb joins."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, cast

import sqlalchemy as sa
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.exceptions import AnimeSegregationError
from app.catalog.service import (
    get_or_create as catalog_get_or_create,
)
from app.screen.client import (
    AFTER_CREDITS_KEYWORD_ID,
    ANIMATION_GENRE_ID,
    ANIME_KEYWORD_ID,
    DURING_CREDITS_KEYWORD_ID,
    TMDB_MOVIE_GENRES,
    TMDB_TV_GENRES,
    TmdbNotFoundError,
    get_tmdb_client,
)
from app.screen.client import (
    TmdbApiClient as TmdbApiClient,
)
from app.screen.models import (
    Episode,
    ImdbEpisode,
    ImdbRating,
    ImdbTitle,
    ImdbTmdbMap,
    Movie,
    Season,
    Show,
    TmdbExternal,
    TmdbOverride,
)
from app.screen.schemas import (
    ActorCreditItem,
    CastMemberItem,
    CollectionMovieItem,
    CrewMemberItem,
    EpisodeItem,
    MovieCollectionItem,
    MovieDetailResponse,
    PersonDetailResponse,
    ProductionCompanyItem,
    ScreenCardItem,
    ScreenPageResponse,
    SeasonDetailResponse,
    SeasonSummaryItem,
    ShowDetailResponse,
)

logger = logging.getLogger(__name__)

LIVE_PAGE_SIZE = 20
MAX_UPSTREAM_PAGES_PER_REQUEST = 5
LIVE_PAGE_DEADLINE_SECONDS = 3.0
MAX_EXTERNAL_CONCURRENCY = 8
TMDB_EXTERNAL_TTL_DAYS = 30
TALK_SHOW_GENRE_ID = 10767


def extract_youtube_trailer_url(raw_details: dict[str, Any]) -> str | None:
    """Return a YouTube watch URL from TMDB videos payload if available."""
    videos = (raw_details.get("videos") or {}).get("results") or []
    if not isinstance(videos, list):
        return None
    for preferred_type in ("Trailer", "Teaser"):
        for v in videos:
            if (
                isinstance(v, dict)
                and str(v.get("site") or "").lower() == "youtube"
                and str(v.get("type") or "") == preferred_type
                and v.get("key")
            ):
                return f"https://www.youtube.com/watch?v={v['key']}"
    return None


def is_talk_show(raw_item: dict[str, Any], details: dict[str, Any] | None = None) -> bool:
    """Return True if a TMDB TV item is a Talk Show (type='Talk Show' or genre 10767)."""
    genre_ids = raw_item.get("genre_ids") or []
    if isinstance(genre_ids, list) and TALK_SHOW_GENRE_ID in genre_ids:
        return True
    for src in (raw_item, details or {}):
        show_type = str(src.get("type") or "").strip().lower()
        if show_type == "talk show":
            return True
        genres = src.get("genres") or []
        for g in genres:
            if isinstance(g, dict) and (
                g.get("id") == TALK_SHOW_GENRE_ID
                or str(g.get("name") or "").strip().lower() == "talk"
            ):
                return True
            if isinstance(g, str) and g.strip().lower() in ("talk", "talk show"):
                return True
    return False


# ===========================================================================
# 1. Cursor Encoding / Decoding for Server-Side Live List Assembly
# ===========================================================================


def encode_live_cursor(upstream_page: int, index_in_page: int) -> str:
    """Encode (upstream_page, index_in_page) into an URL-safe base64 cursor."""
    payload = json.dumps({"p": int(upstream_page), "i": int(index_in_page)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")


def decode_live_cursor(cursor: str | None) -> tuple[int, int]:
    """Decode opaque cursor into (upstream_page, index_in_page)."""
    if not cursor:
        return (1, 0)
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        data = json.loads(raw)
        page = int(data["p"])
        idx = int(data["i"])
        if page < 1 or idx < 0:
            raise ValueError("Invalid cursor coordinates")
        return (page, idx)
    except Exception as exc:
        raise ValueError("Invalid pagination cursor") from exc


def encode_imdb_cursor(
    sort_field: str,
    sort_dir: str,
    sort_val: Any,
    tconst: str,
) -> str:
    """Encode keyset cursor on (sort_value, tconst)."""
    if isinstance(sort_val, Decimal):
        serialized_val: Any = str(sort_val)
    else:
        serialized_val = sort_val
    payload = {
        "s": sort_field,
        "d": sort_dir,
        "v": serialized_val,
        "id": tconst,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_imdb_cursor(cursor: str) -> tuple[str, str, Any, str]:
    """Decode keyset cursor into (sort_field, sort_dir, sort_val, tconst)."""
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or "id" not in data:
            raise ValueError("Missing cursor id")
        return (
            str(data.get("s", "wr")),
            str(data.get("d", "desc")),
            data.get("v"),
            str(data["id"]),
        )
    except Exception as exc:
        raise ValueError(f"Invalid IMDb pagination cursor: {cursor}") from exc


def _coerce_imdb_cursor_value(sort_field: str, raw_val: Any) -> Any:
    if raw_val is None:
        return None
    if sort_field in ("wr", "rating"):
        return Decimal(str(raw_val))
    if sort_field in ("votes", "year", "runtime"):
        return int(raw_val)
    return str(raw_val)


def _apply_imdb_keyset(
    stmt: Any,
    sort_col: Any,
    cursor_val: Any,
    cursor_tconst: str,
    *,
    sort_dir: Literal["asc", "desc"],
) -> Any:
    """Apply NULL-safe keyset predicate matching ORDER BY sort_col <DIR> NULLS LAST, tconst ASC."""
    if cursor_val is None:
        return stmt.where(
            sa.and_(
                sort_col.is_(None),
                ImdbTitle.tconst > cursor_tconst,
            )
        )

    if sort_dir == "desc":
        return stmt.where(
            sa.or_(
                sort_col < cursor_val,
                sa.and_(sort_col == cursor_val, ImdbTitle.tconst > cursor_tconst),
                sort_col.is_(None),
            )
        )

    return stmt.where(
        sa.or_(
            sort_col > cursor_val,
            sa.and_(sort_col == cursor_val, ImdbTitle.tconst > cursor_tconst),
            sort_col.is_(None),
        )
    )


# ===========================================================================
# 2. Anime Segregation (AN-SEG-1, AN-SEG-2, AN-SEG-3)
# ===========================================================================


def extract_keywords_from_details(details: dict[str, Any]) -> tuple[list[str], bool]:
    """Extract keyword names and determine if the TMDB 'anime' keyword is present."""
    kw_block = details.get("keywords") or {}
    raw_list: list[dict[str, Any]] = []
    if isinstance(kw_block, dict):
        raw_list = kw_block.get("keywords") or kw_block.get("results") or []
    elif isinstance(kw_block, list):
        raw_list = kw_block

    names: list[str] = []
    has_anime = False
    for item in raw_list:
        if isinstance(item, dict):
            kw_id = item.get("id")
            kw_name = str(item.get("name") or "").strip()
            if kw_name:
                names.append(kw_name)
            if kw_id == ANIME_KEYWORD_ID or kw_name.lower() == "anime":
                has_anime = True
        elif isinstance(item, str):
            names.append(item)
            if item.strip().lower() == "anime":
                has_anime = True
    return names, has_anime


def extract_credit_stingers(details: dict[str, Any]) -> tuple[bool, bool]:
    """Return (has_during_credits, has_after_credits) from TMDB keywords."""
    kw_block = details.get("keywords") or {}
    raw_list: list[dict[str, Any]] = []
    if isinstance(kw_block, dict):
        raw_list = kw_block.get("keywords") or kw_block.get("results") or []
    elif isinstance(kw_block, list):
        raw_list = kw_block

    has_during = False
    has_after = False
    for item in raw_list:
        if isinstance(item, dict):
            kw_id = item.get("id")
            kw_name = str(item.get("name") or "").strip().lower()
            if kw_id == DURING_CREDITS_KEYWORD_ID or kw_name == "duringcreditsstinger":
                has_during = True
            if kw_id == AFTER_CREDITS_KEYWORD_ID or kw_name == "aftercreditsstinger":
                has_after = True
        elif isinstance(item, str):
            kw_name = item.strip().lower()
            if kw_name == "duringcreditsstinger":
                has_during = True
            if kw_name == "aftercreditsstinger":
                has_after = True
    return has_during, has_after


def is_an_seg_2_fallback_anime(item: dict[str, Any]) -> bool:
    """AN-SEG-2 fallback: True if genre includes Animation AND Japanese language or origin."""
    genre_ids = item.get("genre_ids") or []
    genres_objs = item.get("genres") or []

    def _is_animation(g: Any) -> bool:
        if isinstance(g, dict):
            return (
                g.get("id") == ANIMATION_GENRE_ID
                or str(g.get("name", "")).lower() == "animation"
            )
        if isinstance(g, str):
            return g.lower() == "animation"
        return False

    has_animation = ANIMATION_GENRE_ID in genre_ids or any(
        _is_animation(g) for g in genres_objs
    )
    if not has_animation:
        return False

    orig_lang = str(item.get("original_language") or "").strip().lower()
    if orig_lang == "ja":
        return True

    origin_countries = item.get("origin_country") or []
    if isinstance(origin_countries, list) and any(
        str(c).upper() == "JP" for c in origin_countries
    ):
        return True

    prod_countries = item.get("production_countries") or []
    return bool(
        isinstance(prod_countries, list)
        and any(
            isinstance(c, dict) and str(c.get("iso_3166_1", "")).upper() == "JP"
            for c in prod_countries
        )
    )


anibridge_mappings_table = sa.table(
    "anibridge_mappings",
    sa.column("id", sa.UUID),
    sa.column("source_provider", sa.String),
    sa.column("source_id", sa.Integer),
    sa.column("source_scope", sa.String),
    sa.column("target_provider", sa.String),
    sa.column("target_id", sa.Integer),
    sa.column("target_scope", sa.String),
)

anime_entries_table = sa.table(
    "anime_entries",
    sa.column("anilist_id", sa.Integer),
)

TMDB_TO_IMDB_GENRE_MAP: dict[str, list[str]] = {
    "Action & Adventure": ["Action", "Adventure"],
    "Sci-Fi & Fantasy": ["Sci-Fi", "Fantasy"],
    "Science Fiction": ["Sci-Fi"],
    "War & Politics": ["War"],
    "Reality": ["Reality-TV"],
    "Talk": ["Talk-Show"],
}


def map_tmdb_genre_to_imdb(g: str) -> list[str]:
    """Map composite or differently-named TMDB genres to atomic IMDb genres."""
    clean = g.strip()
    return TMDB_TO_IMDB_GENRE_MAP.get(clean, [clean])


async def get_anibridge_mapped_show_ids(
    session: AsyncSession,
    tmdb_ids: Sequence[int],
) -> set[int]:
    """Return subset of tmdb_ids present in anibridge_mappings."""
    if not tmdb_ids:
        return set()
    try:
        tids_list = list(
            dict.fromkeys(
                int(t)
                for t in tmdb_ids
                if isinstance(t, (int, str)) and str(t).isdigit()
            )
        )
        if not tids_list:
            return set()
        stmt = (
            select(
                sa.case(
                    (
                        anibridge_mappings_table.c.source_provider == "tmdb_show",
                        anibridge_mappings_table.c.source_id,
                    ),
                    else_=anibridge_mappings_table.c.target_id,
                )
            )
            .where(
                sa.or_(
                    sa.and_(
                        anibridge_mappings_table.c.source_provider == "tmdb_show",
                        anibridge_mappings_table.c.source_id.in_(tids_list),
                    ),
                    sa.and_(
                        anibridge_mappings_table.c.target_provider == "tmdb_show",
                        anibridge_mappings_table.c.target_id.in_(tids_list),
                    ),
                )
            )
            .distinct()
        )
        res = await session.execute(stmt)
        return {int(row[0]) for row in res.all() if row[0] is not None}
    except Exception as exc:
        logger.debug("Failed querying anibridge_mappings for shows: %s", exc)
        return set()


async def get_anibridge_anilist_id_for_tmdb(
    session: AsyncSession,
    tmdb_id: int,
) -> int | None:
    """Return AniList ID for a TMDB show mapped in anibridge_mappings, preferring 's1' scope."""
    try:
        scope_col = sa.case(
            (
                anibridge_mappings_table.c.source_provider == "tmdb_show",
                anibridge_mappings_table.c.source_scope,
            ),
            else_=anibridge_mappings_table.c.target_scope,
        )
        anilist_id_col = sa.case(
            (
                anibridge_mappings_table.c.source_provider == "tmdb_show",
                anibridge_mappings_table.c.target_id,
            ),
            else_=anibridge_mappings_table.c.source_id,
        )
        stmt = (
            select(anilist_id_col.label("anilist_id"))
            .select_from(
                anibridge_mappings_table.join(
                    anime_entries_table,
                    anime_entries_table.c.anilist_id == anilist_id_col,
                )
            )
            .where(
                sa.or_(
                    sa.and_(
                        anibridge_mappings_table.c.source_provider == "tmdb_show",
                        anibridge_mappings_table.c.source_id == tmdb_id,
                    ),
                    sa.and_(
                        anibridge_mappings_table.c.target_provider == "tmdb_show",
                        anibridge_mappings_table.c.target_id == tmdb_id,
                    ),
                )
            )
            .order_by(
                sa.case(
                    (scope_col == "s1", 0),
                    else_=1,
                ),
                anibridge_mappings_table.c.id,
            )
            .limit(1)
        )
        row = (await session.execute(stmt)).first()
        return int(row[0]) if row and row[0] is not None else None
    except Exception as exc:
        logger.debug("Failed checking anibridge anilist mapping for tmdb_id=%s: %s", tmdb_id, exc)
        return None


def filter_anime(
    item: Mapping[str, Any],
    *,
    override_action: str | None = None,
    has_anime_keyword: bool | None = None,
    is_anibridge_mapped: bool = False,
) -> bool:
    """Return True if the TMDB item should be KEPT (not anime), False if it must be HIDDEN.

    Order of precedence (PRD §4.1 & ARCHITECTURE §6):
    1. AN-SEG-3: Admin override `force_hide` -> False (drop), `force_show` -> True (keep).
    2. AniBridge: present in anibridge_mappings -> False (drop).
    3. AN-SEG-2: Animation genre + Japanese original_language/origin_country -> False (drop).
    4. AN-SEG-1: TMDB 'anime' keyword (`has_anime_keyword=True`) -> False (drop).
    """
    if override_action == "force_hide":
        return False
    if override_action == "force_show":
        return True

    if is_anibridge_mapped:
        return False

    if is_an_seg_2_fallback_anime(dict(item)):
        return False

    if has_anime_keyword is True:
        return False

    _, inline_has_anime = extract_keywords_from_details(dict(item))
    return not inline_has_anime


def is_anime_title(
    item: Mapping[str, Any],
    *,
    override_action: str | None = None,
    has_anime_keyword: bool = False,
    is_anibridge_mapped: bool = False,
) -> bool:
    """Return True if a TMDB item is anime under AN-SEG-1, AN-SEG-2, or AN-SEG-4."""
    if override_action == "force_show":
        return False
    if override_action == "force_hide":
        return True
    if is_anibridge_mapped:
        return True
    if has_anime_keyword:
        return True
    return is_an_seg_2_fallback_anime(dict(item))


# ===========================================================================
# 3. Overrides & tmdb_external Resolution
# ===========================================================================


async def get_overrides_map(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
) -> dict[int, str]:
    """Return {tmdb_id: action} for the given section kind."""
    stmt = select(TmdbOverride).where(TmdbOverride.kind == kind)
    res = await session.execute(stmt)
    rows = res.scalars().all()
    return {row.tmdb_id: row.action for row in rows if row.kind == kind}


async def _upsert_tmdb_external(
    session: AsyncSession,
    *,
    kind: Literal["movie", "tv"],
    tmdb_id: int,
    imdb_id: str | None,
    has_anime_keyword: bool,
) -> TmdbExternal:
    now = datetime.now(UTC)
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        pg_stmt = (
            pg_insert(TmdbExternal)
            .values(
                kind=kind,
                tmdb_id=tmdb_id,
                imdb_id=imdb_id,
                has_anime_keyword=has_anime_keyword,
                checked_at=now,
            )
            .on_conflict_do_update(
                index_elements=["kind", "tmdb_id"],
                set_={
                    "imdb_id": imdb_id,
                    "has_anime_keyword": has_anime_keyword,
                    "checked_at": now,
                },
            )
        )
        await session.execute(pg_stmt)
        await session.commit()
        return TmdbExternal(
            kind=kind,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            has_anime_keyword=has_anime_keyword,
            checked_at=now,
        )

    select_stmt = select(TmdbExternal).where(
        TmdbExternal.kind == kind,
        TmdbExternal.tmdb_id == tmdb_id,
    )
    existing = (await session.execute(select_stmt)).scalar_one_or_none()
    if existing is not None:
        existing.imdb_id = imdb_id
        existing.has_anime_keyword = has_anime_keyword
        existing.checked_at = now
        await session.commit()
        return existing

    obj = TmdbExternal(
        kind=kind,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        has_anime_keyword=has_anime_keyword,
        checked_at=now,
    )
    session.add(obj)
    await session.commit()
    return obj


async def _batch_upsert_tmdb_externals(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    items: list[tuple[int, str | None, bool]],
) -> None:
    """Batch-upsert newly resolved external IDs and commit once per page."""
    if not items:
        return
    now = datetime.now(UTC)
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        pg_stmt = (
            pg_insert(TmdbExternal)
            .values(
                [
                    {
                        "kind": kind,
                        "tmdb_id": tmdb_id,
                        "imdb_id": imdb_id,
                        "has_anime_keyword": has_anime_kw,
                        "checked_at": now,
                    }
                    for tmdb_id, imdb_id, has_anime_kw in items
                ]
            )
            .on_conflict_do_update(
                index_elements=["kind", "tmdb_id"],
                set_={
                    "imdb_id": pg_insert(TmdbExternal).excluded.imdb_id,
                    "has_anime_keyword": pg_insert(TmdbExternal).excluded.has_anime_keyword,
                    "checked_at": now,
                },
            )
        )
        await session.execute(pg_stmt)
        await session.commit()
    else:
        for tmdb_id, imdb_id, has_anime_kw in items:
            existing = (
                await session.execute(
                    select(TmdbExternal).where(
                        TmdbExternal.kind == kind,
                        TmdbExternal.tmdb_id == tmdb_id,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                existing.imdb_id = imdb_id
                existing.has_anime_keyword = has_anime_kw
                existing.checked_at = now
            else:
                session.add(
                    TmdbExternal(
                        kind=kind,
                        tmdb_id=tmdb_id,
                        imdb_id=imdb_id,
                        has_anime_keyword=has_anime_kw,
                        checked_at=now,
                    )
                )
        await session.commit()


def _clean_imdb_id(val: Any) -> str | None:
    if isinstance(val, str):
        return val.strip() or None
    return None


async def resolve_tmdb_external(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    tmdb_id: int,
    *,
    tmdb_client: TmdbApiClient | None = None,
) -> tuple[str | None, bool]:
    """Return (imdb_id, has_anime_keyword) from tmdb_external cache or live TMDB details call.

    Rows older than 30 days are re-checked (ARCHITECTURE §6).
    """
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=TMDB_EXTERNAL_TTL_DAYS)

    stmt = select(TmdbExternal).where(
        TmdbExternal.kind == kind,
        TmdbExternal.tmdb_id == tmdb_id,
    )
    res = await session.execute(stmt)
    cached = res.scalar_one_or_none()
    if cached is not None and cached.checked_at is not None:
        checked_ts = (
            cached.checked_at
            if cached.checked_at.tzinfo
            else cached.checked_at.replace(tzinfo=UTC)
        )
        if checked_ts >= cutoff and cached.has_anime_keyword is not None:
            return cached.imdb_id, bool(cached.has_anime_keyword)

    client = tmdb_client or get_tmdb_client()
    details = await client.fetch_details(
        kind,
        tmdb_id,
        append_to_response="external_ids,keywords",
    )
    ext_ids = details.get("external_ids") or {}
    imdb_id = _clean_imdb_id(ext_ids.get("imdb_id") or details.get("imdb_id"))

    _, has_anime_kw = extract_keywords_from_details(details)
    await _upsert_tmdb_external(
        session,
        kind=kind,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        has_anime_keyword=has_anime_kw,
    )
    return imdb_id, has_anime_kw


# ===========================================================================
# 4. IMDb Lookups for Movies, Shows, and Episodes
# ===========================================================================


async def get_imdb_ratings_by_tconsts(
    session: AsyncSession,
    tconsts: list[str],
) -> dict[str, tuple[float, int]]:
    """Batch-fetch (rating, votes) from imdb_ratings for a list of tconsts."""
    clean_ids = list({tc for tc in tconsts if tc})
    if not clean_ids:
        return {}
    stmt = select(ImdbRating).where(ImdbRating.tconst.in_(clean_ids))
    res = await session.execute(stmt)
    rows = res.scalars().all()
    return {
        row.tconst: (float(row.rating), int(row.votes))
        for row in rows
        if row.tconst in clean_ids
    }


async def _match_imdb_ratings_by_title_and_year(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    items: Sequence[Mapping[str, Any]],
) -> dict[int, tuple[str, float, int]]:
    """Fast local SQL fallback matching uncached TMDB items against imdb_titles by (title, year).

    Uses ix_imdb_titles_section_start_year without making any external TMDB HTTP requests.
    Returns {tmdb_id: (tconst, rating, votes)}.
    """
    if not items:
        return {}

    candidates: list[tuple[int, set[str], int]] = []
    years: set[int] = set()
    all_titles: set[str] = set()

    for item in items:
        cid = item.get("id")
        if not isinstance(cid, int) or cid <= 0:
            continue
        date_str = item.get("release_date") if kind == "movie" else item.get("first_air_date")
        yr = _parse_year(date_str if isinstance(date_str, str) else None)
        if yr is None:
            continue

        item_titles: set[str] = set()
        for k in ("title", "name", "original_title", "original_name"):
            val = item.get(k)
            if isinstance(val, str) and val.strip():
                item_titles.add(val.strip().lower())
        if not item_titles:
            continue

        candidates.append((cid, item_titles, yr))
        years.add(yr)
        all_titles.update(item_titles)

    if not candidates or not years or not all_titles:
        return {}

    try:
        stmt = (
            select(
                ImdbTitle.tconst,
                ImdbTitle.primary_title,
                ImdbTitle.original_title,
                ImdbTitle.start_year,
                ImdbTitle.rating,
                ImdbTitle.votes,
            )
            .where(
                ImdbTitle.section == kind,
                ImdbTitle.start_year.in_(list(years)),
                sa.or_(
                    sa.func.lower(ImdbTitle.primary_title).in_(list(all_titles)),
                    sa.func.lower(ImdbTitle.original_title).in_(list(all_titles)),
                ),
            )
            .order_by(ImdbTitle.votes.desc())
        )
        rows = (await session.execute(stmt)).all()
    except Exception as exc:
        logger.debug("Local imdb_titles fallback query failed: %s", exc)
        return {}

    # Index rows by (year, lower_title) keeping highest-voted match first
    by_year_and_title: dict[tuple[int, str], tuple[str, float, int]] = {}
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) < 6:
            continue
        tconst, p_title, o_title, s_year, rating, votes = row
        if not tconst or s_year is None or rating is None or votes is None:
            continue
        entry = (str(tconst), float(rating), int(votes))
        yr_int = int(s_year)
        if isinstance(p_title, str) and p_title.strip():
            key_p = (yr_int, p_title.strip().lower())
            if key_p not in by_year_and_title:
                by_year_and_title[key_p] = entry
        if isinstance(o_title, str) and o_title.strip():
            key_o = (yr_int, o_title.strip().lower())
            if key_o not in by_year_and_title:
                by_year_and_title[key_o] = entry

    matched: dict[int, tuple[str, float, int]] = {}
    for cid, item_titles, yr in candidates:
        best: tuple[str, float, int] | None = None
        for t_lower in item_titles:
            cand = by_year_and_title.get((yr, t_lower))
            if cand is not None and (best is None or cand[2] > best[2]):
                best = cand
        if best is not None:
            matched[cid] = best

    return matched


async def get_episode_imdb_ratings(
    session: AsyncSession,
    parent_tconst: str | None,
    season_number: int,
) -> dict[int, tuple[str, float, int]]:
    """Return {episode_number: (tconst, rating, votes)} for a show's season."""
    if not parent_tconst:
        return {}

    stmt = (
        select(ImdbEpisode, ImdbRating)
        .join(ImdbRating, ImdbEpisode.tconst == ImdbRating.tconst)
        .where(
            ImdbEpisode.parent_tconst == parent_tconst,
            ImdbEpisode.season == season_number,
        )
    )
    res = await session.execute(stmt)
    rows = res.all()
    out: dict[int, tuple[str, float, int]] = {}
    for ep_row, rating_row in rows:
        out[int(ep_row.episode)] = (
            ep_row.tconst,
            float(rating_row.rating),
            int(rating_row.votes),
        )
    return out


# ===========================================================================
# 5. Live List Page Assembly (ARCHITECTURE §6)
# ===========================================================================


def _parse_year(date_str: str | None) -> int | None:
    if not date_str or len(date_str) < 4:
        return None
    try:
        return int(date_str[:4])
    except ValueError:
        return None


def _map_genre_names(kind: Literal["movie", "tv"], genre_ids: list[int]) -> list[str]:
    lookup = TMDB_MOVIE_GENRES if kind == "movie" else TMDB_TV_GENRES
    return [lookup[gid] for gid in genre_ids if gid in lookup]


def _build_tmdb_discover_params(
    kind: Literal["movie", "tv"],
    *,
    genre: str | Sequence[str] | None = None,
    excluded_genre: str | Sequence[str] | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    min_rating: float | None = None,
    min_votes: int | None = None,
    runtime_min: int | None = None,
    runtime_max: int | None = None,
    sort_by: str | None = None,
    hide_unreleased: bool = False,
) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if sort_by and not sort_by.startswith("imdb_"):
        params["sort_by"] = sort_by
    genre_map = TMDB_MOVIE_GENRES if kind == "movie" else TMDB_TV_GENRES
    if genre:
        genres_list = [genre] if isinstance(genre, str) else list(genre)
        matched_ids: list[str] = []
        for g in genres_list:
            if not g:
                continue
            g_clean = g.strip()
            if g_clean.isdigit():
                matched_ids.append(g_clean)
            else:
                m_id = next(
                    (gid for gid, gname in genre_map.items() if gname.lower() == g_clean.lower()),
                    None,
                )
                if m_id is not None:
                    matched_ids.append(str(m_id))
        if matched_ids:
            params["with_genres"] = ",".join(dict.fromkeys(matched_ids))
    if excluded_genre:
        ex_genres_list = (
            [excluded_genre]
            if isinstance(excluded_genre, str)
            else list(excluded_genre)
        )
        matched_ex_ids: list[str] = []
        for g in ex_genres_list:
            if not g:
                continue
            g_clean = g.strip()
            if g_clean.isdigit():
                matched_ex_ids.append(g_clean)
            else:
                m_id = next(
                    (gid for gid, gname in genre_map.items() if gname.lower() == g_clean.lower()),
                    None,
                )
                if m_id is not None:
                    matched_ex_ids.append(str(m_id))
        if matched_ex_ids:
            params["without_genres"] = ",".join(dict.fromkeys(matched_ex_ids))
    if year_from is not None:
        key = "primary_release_date.gte" if kind == "movie" else "first_air_date.gte"
        params[key] = f"{year_from:04d}-01-01"
    if year_to is not None:
        key = "primary_release_date.lte" if kind == "movie" else "first_air_date.lte"
        params[key] = f"{year_to:04d}-12-31"
    if hide_unreleased:
        today_iso = datetime.now(UTC).date().isoformat()
        key = "primary_release_date.lte" if kind == "movie" else "first_air_date.lte"
        if key in params:
            params[key] = min(params[key], today_iso)
        else:
            params[key] = today_iso
    if min_rating is not None:
        params["vote_average.gte"] = min_rating
    if min_votes is not None:
        params["vote_count.gte"] = min_votes
    if runtime_min is not None:
        params["with_runtime.gte"] = runtime_min
    if runtime_max is not None:
        params["with_runtime.lte"] = runtime_max
    return params


def is_raw_item_unreleased(
    kind: Literal["movie", "tv"],
    item: Mapping[str, Any],
    today_iso: str,
) -> bool:
    """Return True if the TMDB raw item has no release date or date is in the future."""
    date_val = item.get("release_date") if kind == "movie" else item.get("first_air_date")
    if not date_val or not isinstance(date_val, str) or not date_val.strip():
        return True
    return date_val.strip() > today_iso


async def _get_cached_tmdb_externals_map(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    tmdb_ids: list[int],
) -> dict[int, tuple[str | None, bool]]:
    """Batch-fetch valid (non-expired) tmdb_external rows in a single SQL query."""
    if not tmdb_ids:
        return {}
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=TMDB_EXTERNAL_TTL_DAYS)

    stmt = select(TmdbExternal).where(
        TmdbExternal.kind == kind,
        TmdbExternal.tmdb_id.in_(tmdb_ids),
    )
    res = await session.execute(stmt)
    rows = res.scalars().all()
    valid_map: dict[int, tuple[str | None, bool]] = {}
    for row in rows:
        if row.kind != kind or row.tmdb_id not in tmdb_ids:
            continue
        if row.checked_at is None or row.has_anime_keyword is None:
            continue
        checked_ts = (
            row.checked_at
            if row.checked_at.tzinfo
            else row.checked_at.replace(tzinfo=UTC)
        )
        if checked_ts >= cutoff:
            valid_map[row.tmdb_id] = (row.imdb_id, bool(row.has_anime_keyword))

    # Backfill missing IMDb IDs from stored movies/shows and imdb_tmdb_map
    missing_imdb_tids = [tid for tid in tmdb_ids if tid not in valid_map or not valid_map[tid][0]]
    if missing_imdb_tids:
        try:
            if kind == "movie":
                m_stmt = select(Movie.tmdb_id, Movie.imdb_id).where(
                    Movie.tmdb_id.in_(missing_imdb_tids), Movie.imdb_id.is_not(None)
                )
            else:
                m_stmt = select(Show.tmdb_id, Show.imdb_id).where(
                    Show.tmdb_id.in_(missing_imdb_tids), Show.imdb_id.is_not(None)
                )
            m_rows = (await session.execute(m_stmt)).all()
            for row_tid, row_imdb in m_rows:
                if row_imdb and row_tid in valid_map and not valid_map[row_tid][0]:
                    valid_map[row_tid] = (row_imdb, valid_map[row_tid][1])

            still_missing = [
                tid for tid in tmdb_ids if tid in valid_map and not valid_map[tid][0]
            ]
            if still_missing:
                map_stmt = select(
                    ImdbTmdbMap.tmdb_id,
                    ImdbTmdbMap.tconst,
                    ImdbTmdbMap.is_anime,
                ).where(
                    ImdbTmdbMap.tmdb_kind == kind,
                    ImdbTmdbMap.tmdb_id.in_(still_missing),
                    ImdbTmdbMap.tconst.is_not(None),
                )
                map_rows = (await session.execute(map_stmt)).all()
                for r_tid, row_tconst, row_is_anime in map_rows:
                    if r_tid is not None and row_tconst:
                        tid_int = int(r_tid)
                        if bool(row_is_anime):
                            valid_map[tid_int] = (row_tconst, True)
                        elif tid_int in valid_map and not valid_map[tid_int][0]:
                            valid_map[tid_int] = (row_tconst, valid_map[tid_int][1])
        except Exception as exc:
            logger.debug("Failed backfilling IMDb IDs in _get_cached_tmdb_externals_map: %s", exc)

    return valid_map


async def assemble_live_page(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    *,
    query: str | None = None,
    mode: Literal["discover", "trending", "search"] = "discover",
    cursor: str | None = None,
    genre: str | Sequence[str] | None = None,
    excluded_genre: str | Sequence[str] | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    min_rating: float | None = None,
    min_votes: int | None = None,
    min_imdb_rating: float | None = None,
    min_imdb_votes: int | None = None,
    hide_unreleased: bool = False,
    runtime_min: int | None = None,
    runtime_max: int | None = None,
    sort_by: str | None = None,
    exclude_statuses: Sequence[str] | None = None,
    user_id: uuid.UUID | None = None,
    tmdb_client: TmdbApiClient | None = None,
    deadline_seconds: float = LIVE_PAGE_DEADLINE_SECONDS,
) -> ScreenPageResponse:
    """Assemble a full page of up to 20 non-anime items on the server (ARCHITECTURE §6)."""
    start_monotonic = time.monotonic()
    # If filtering or sorting by IMDb metrics in Discover mode, query local IMDb dataset
    use_imdb_discovery = (
        mode == "discover"
        and (
            (bool(sort_by and sort_by.startswith("imdb_")))
            or (min_imdb_rating is not None and min_imdb_rating > 0)
            or (min_imdb_votes is not None and min_imdb_votes > 0)
        )
    )
    if not use_imdb_discovery:
        start_page, start_idx = decode_live_cursor(cursor)
    else:
        start_page, start_idx = 1, 0

    client = tmdb_client or get_tmdb_client()
    overrides = await get_overrides_map(session, kind)
    semaphore = asyncio.Semaphore(MAX_EXTERNAL_CONCURRENCY)

    excluded_tmdb_ids: set[int] = set()
    excluded_imdb_ids: set[str] = set()
    _media_t = sa.table(
        "media",
        sa.column("id", sa.UUID),
        sa.column("kind", sa.String),
        sa.column("tmdb_id", sa.Integer),
        sa.column("imdb_id", sa.String),
    )
    _lib_t = sa.table(
        "library_entries",
        sa.column("user_id", sa.UUID),
        sa.column("media_id", sa.UUID),
        sa.column("status", sa.String),
    )
    if user_id and exclude_statuses:
        stmt_ex = (
            select(_media_t.c.tmdb_id, _media_t.c.imdb_id)
            .join(_lib_t, _lib_t.c.media_id == _media_t.c.id)
            .where(
                _lib_t.c.user_id == user_id,
                _media_t.c.kind == kind,
                _lib_t.c.status.in_(list(exclude_statuses)),
            )
        )
        try:
            res_ex = await session.execute(stmt_ex)
            for r in res_ex.all():
                if r[0] is not None:
                    excluded_tmdb_ids.add(int(r[0]))
                if r[1] is not None:
                    excluded_imdb_ids.add(str(r[1]))
        except Exception as exc:
            logger.debug("Failed to query excluded library statuses: %s", exc)

    def remaining_time() -> float:
        return deadline_seconds - (time.monotonic() - start_monotonic)

    kept_raw: list[tuple[dict[str, Any], str | None]] = []
    current_page = start_page
    current_idx = start_idx
    pages_fetched = 0
    next_cursor: str | None = None
    if use_imdb_discovery:
        try:
            stmt_imdb = select(ImdbTitle).where(
                ImdbTitle.section == kind, ImdbTitle.is_adult.is_(False)
            )
            if query and query.strip():
                pat = f"%{query.strip()}%"
                stmt_imdb = stmt_imdb.where(
                    sa.or_(
                        ImdbTitle.primary_title.ilike(pat),
                        ImdbTitle.original_title.ilike(pat),
                    )
                )
            if year_from is not None:
                stmt_imdb = stmt_imdb.where(ImdbTitle.start_year >= year_from)
            if year_to is not None:
                stmt_imdb = stmt_imdb.where(ImdbTitle.start_year <= year_to)
            if hide_unreleased:
                cur_yr = datetime.now(UTC).year
                stmt_imdb = stmt_imdb.where(
                    ImdbTitle.start_year.is_not(None), ImdbTitle.start_year <= cur_yr
                )
            if genre:
                g_list = [genre] if isinstance(genre, str) else list(genre)
                for g_item in g_list:
                    if g_item and g_item.strip():
                        mapped = map_tmdb_genre_to_imdb(g_item)
                        if len(mapped) == 1:
                            stmt_imdb = stmt_imdb.where(
                                ImdbTitle.genres.any(mapped[0])  # type: ignore[arg-type]
                            )
                        elif len(mapped) > 1:
                            stmt_imdb = stmt_imdb.where(
                                sa.or_(*(ImdbTitle.genres.any(m) for m in mapped))  # type: ignore[arg-type]
                            )
            if excluded_genre:
                ex_list = (
                    [excluded_genre]
                    if isinstance(excluded_genre, str)
                    else list(excluded_genre)
                )
                for ex_item in ex_list:
                    if ex_item and ex_item.strip():
                        mapped = map_tmdb_genre_to_imdb(ex_item)
                        for m in mapped:
                            stmt_imdb = stmt_imdb.where(
                                ~ImdbTitle.genres.any(m)  # type: ignore[arg-type]
                            )
            if min_imdb_rating is not None:
                stmt_imdb = stmt_imdb.where(ImdbTitle.rating >= Decimal(str(min_imdb_rating)))
            if min_imdb_votes is not None:
                stmt_imdb = stmt_imdb.where(ImdbTitle.votes >= min_imdb_votes)
            if runtime_min is not None:
                stmt_imdb = stmt_imdb.where(ImdbTitle.runtime_min >= runtime_min)
            if runtime_max is not None:
                stmt_imdb = stmt_imdb.where(ImdbTitle.runtime_min <= runtime_max)

            if excluded_imdb_ids:
                stmt_imdb = stmt_imdb.where(ImdbTitle.tconst.not_in(list(excluded_imdb_ids)))
            if excluded_tmdb_ids:
                ex_tmdb_subq = select(ImdbTmdbMap.tconst).where(
                    ImdbTmdbMap.tmdb_id.in_(list(excluded_tmdb_ids))
                )
                stmt_imdb = stmt_imdb.where(~ImdbTitle.tconst.in_(ex_tmdb_subq))

            ov_map = await get_overrides_map(session, kind)
            force_show_tmdb_ids = {tid for tid, act in ov_map.items() if act == "force_show"}
            force_hide_tmdb_ids = {tid for tid, act in ov_map.items() if act == "force_hide"}

            anime_tmdb_crit = [ImdbTmdbMap.is_anime.is_(True)]
            if force_show_tmdb_ids:
                anime_tmdb_crit.append(~ImdbTmdbMap.tmdb_id.in_(list(force_show_tmdb_ids)))
            stmt_imdb = stmt_imdb.where(
                ~ImdbTitle.tconst.in_(select(ImdbTmdbMap.tconst).where(sa.and_(*anime_tmdb_crit)))
            )

            anime_ext_crit = [
                TmdbExternal.has_anime_keyword.is_(True),
                TmdbExternal.kind == kind,
                TmdbExternal.imdb_id.is_not(None),
            ]
            if force_show_tmdb_ids:
                anime_ext_crit.append(~TmdbExternal.tmdb_id.in_(list(force_show_tmdb_ids)))
            stmt_imdb = stmt_imdb.where(
                ~ImdbTitle.tconst.in_(select(TmdbExternal.imdb_id).where(sa.and_(*anime_ext_crit)))
            )

            if kind == "tv":
                ab_case = sa.case(
                    (
                        anibridge_mappings_table.c.source_provider == "tmdb_show",
                        anibridge_mappings_table.c.source_id,
                    ),
                    else_=anibridge_mappings_table.c.target_id,
                )
                ab_conds = [
                    sa.or_(
                        anibridge_mappings_table.c.source_provider == "tmdb_show",
                        anibridge_mappings_table.c.target_provider == "tmdb_show",
                    )
                ]
                if force_show_tmdb_ids:
                    ab_conds.append(~ab_case.in_(list(force_show_tmdb_ids)))
                anibridge_show_ids_subq = select(ab_case).where(sa.and_(*ab_conds))
                stmt_imdb = stmt_imdb.where(
                    ~ImdbTitle.tconst.in_(
                        select(ImdbTmdbMap.tconst).where(
                            ImdbTmdbMap.tmdb_id.in_(anibridge_show_ids_subq)
                        )
                    )
                )

            if force_hide_tmdb_ids:
                stmt_imdb = stmt_imdb.where(
                    ~ImdbTitle.tconst.in_(
                        select(ImdbTmdbMap.tconst).where(
                            ImdbTmdbMap.tmdb_id.in_(list(force_hide_tmdb_ids))
                        )
                    )
                )

            sort_fld = "wr"
            sort_dir = "desc"
            if sort_by:
                clean_sort = sort_by.removeprefix("imdb_")
                if "." in clean_sort:
                    fld, d = clean_sort.split(".", 1)
                    if fld in ("vote_count", "tmdb_votes", "popularity", "trending"):
                        fld = "votes"
                    elif fld in ("vote_average", "tmdb_rating"):
                        fld = "rating"
                    elif fld in ("primary_release_date", "first_air_date", "release_date"):
                        fld = "year"
                    sort_fld = (
                        fld
                        if fld in ("wr", "votes", "rating", "year", "title", "runtime")
                        else "wr"
                    )
                    sort_dir = "asc" if d.lower() == "asc" else "desc"
                else:
                    fld = clean_sort
                    if fld in ("vote_count", "tmdb_votes", "popularity", "trending"):
                        fld = "votes"
                    elif fld in ("vote_average", "tmdb_rating"):
                        fld = "rating"
                    elif fld in ("primary_release_date", "first_air_date", "release_date"):
                        fld = "year"
                    sort_fld = (
                        fld
                        if fld in ("wr", "votes", "rating", "year", "title", "runtime")
                        else "wr"
                    )

            col_map = {
                "wr": ImdbTitle.wr,
                "votes": ImdbTitle.votes,
                "rating": ImdbTitle.rating,
                "year": ImdbTitle.start_year,
                "title": ImdbTitle.primary_title,
                "runtime": ImdbTitle.runtime_min,
            }
            sort_c = col_map.get(sort_fld, ImdbTitle.wr)

            if cursor:
                try:
                    c_sort, c_dir, raw_val, c_tconst = decode_imdb_cursor(cursor)
                    if c_sort == sort_fld and c_dir == sort_dir:
                        coerced_val = _coerce_imdb_cursor_value(sort_fld, raw_val)
                        stmt_imdb = _apply_imdb_keyset(
                            stmt_imdb,
                            sort_c,
                            coerced_val,
                            c_tconst,
                            sort_dir=cast(Literal["asc", "desc"], sort_dir),
                        )
                except Exception as exc:
                    logger.debug("Failed decoding IMDb cursor: %s", exc)

            if sort_dir == "asc":
                stmt_imdb = stmt_imdb.order_by(sort_c.asc().nulls_last(), ImdbTitle.tconst.asc())
            else:
                stmt_imdb = stmt_imdb.order_by(sort_c.desc().nulls_last(), ImdbTitle.tconst.asc())

            stmt_imdb = stmt_imdb.limit(LIVE_PAGE_SIZE + 1)
            raw_res = list((await session.execute(stmt_imdb)).scalars().all())
            has_more = len(raw_res) > LIVE_PAGE_SIZE
            res_imdb = raw_res[:LIVE_PAGE_SIZE]

            if kind == "tv" and res_imdb:
                tconsts_check = [r.tconst for r in res_imdb]
                map_res = (
                    await session.execute(
                        select(ImdbTmdbMap).where(ImdbTmdbMap.tconst.in_(tconsts_check))
                    )
                ).scalars().all()
                mapped_tids = [m.tmdb_id for m in map_res if m.tmdb_id is not None]
                if mapped_tids:
                    ab_show_ids = await get_anibridge_mapped_show_ids(session, mapped_tids)
                    if ab_show_ids:
                        tv_ovs = await get_overrides_map(session, "tv")
                        anime_tconsts = {
                            m.tconst
                            for m in map_res
                            if m.tmdb_id in ab_show_ids
                            and tv_ovs.get(m.tmdb_id) != "force_show"
                        }
                        res_imdb = [r for r in res_imdb if r.tconst not in anime_tconsts]

            if res_imdb:
                tconsts = [r.tconst for r in res_imdb]
                map_res = (
                    await session.execute(
                        select(ImdbTmdbMap).where(ImdbTmdbMap.tconst.in_(tconsts))
                    )
                ).scalars().all()
                map_by_tc = {m.tconst: m for m in map_res}

                stored_tmdb_scores: dict[str, float] = {}
                try:
                    if kind == "movie":
                        score_rows = (
                            await session.execute(
                                select(Movie.imdb_id, Movie.vote_average).where(
                                    Movie.imdb_id.in_(tconsts), Movie.vote_average.is_not(None)
                                )
                            )
                        ).all()
                    else:
                        score_rows = (
                            await session.execute(
                                select(Show.imdb_id, Show.vote_average).where(
                                    Show.imdb_id.in_(tconsts), Show.vote_average.is_not(None)
                                )
                            )
                        ).all()
                    stored_tmdb_scores = {
                        str(r[0]): float(r[1]) for r in score_rows if r[0] and r[1] is not None
                    }
                except Exception as exc:
                    logger.debug("Failed querying stored scores for imdb cards: %s", exc)

                next_cursor = None
                if has_more and res_imdb:
                    last_row = res_imdb[-1]
                    attr_name = {
                        "wr": "wr",
                        "votes": "votes",
                        "rating": "rating",
                        "year": "start_year",
                        "title": "primary_title",
                        "runtime": "runtime_min",
                    }.get(sort_fld, "wr")
                    last_val = getattr(last_row, attr_name)
                    next_cursor = encode_imdb_cursor(sort_fld, sort_dir, last_val, last_row.tconst)

                imdb_cards: list[ScreenCardItem] = []
                for row in res_imdb:
                    m_entry = map_by_tc.get(row.tconst)
                    tmdb_vote_avg = (
                        float(m_entry.tmdb_vote_average)
                        if m_entry and m_entry.tmdb_vote_average is not None
                        else stored_tmdb_scores.get(row.tconst)
                    )
                    imdb_cards.append(
                        ScreenCardItem(
                            kind=kind,
                            tmdb_id=m_entry.tmdb_id if m_entry and m_entry.tmdb_id else 0,
                            imdb_id=row.tconst,
                            title=row.primary_title,
                            release_year=row.start_year,
                            release_date=(
                                f"{row.start_year}-01-01" if row.start_year else None
                            ),
                            is_unreleased=bool(
                                row.start_year and row.start_year > datetime.now(UTC).year
                            ),
                            overview=None,
                            poster_path=m_entry.poster_path if m_entry else None,
                            backdrop_path=None,
                            genres=list(row.genres or []),
                            tmdb_vote_average=tmdb_vote_avg,
                            tmdb_vote_count=None,
                            imdb_rating=float(row.rating),
                            imdb_votes=int(row.votes),
                        )
                    )

                if user_id and imdb_cards:
                    valid_tids = [c.tmdb_id for c in imdb_cards if c.tmdb_id]
                    valid_iids = [c.imdb_id for c in imdb_cards if c.imdb_id]
                    or_clauses = []
                    if valid_tids:
                        or_clauses.append(_media_t.c.tmdb_id.in_(valid_tids))
                    if valid_iids:
                        or_clauses.append(_media_t.c.imdb_id.in_(valid_iids))
                    if or_clauses:
                        stmt_lib = (
                            select(_media_t.c.tmdb_id, _media_t.c.imdb_id, _lib_t.c.status)
                            .join(_lib_t, _lib_t.c.media_id == _media_t.c.id)
                            .where(
                                _lib_t.c.user_id == user_id,
                                _media_t.c.kind == kind,
                                sa.or_(*or_clauses),
                            )
                        )
                        try:
                            lib_res = await session.execute(stmt_lib)
                            tmdb_status_map: dict[int, str] = {}
                            imdb_status_map: dict[str, str] = {}
                            for lib_r in lib_res.all():
                                st = str(lib_r[2])
                                if lib_r[0] is not None:
                                    tmdb_status_map[int(lib_r[0])] = st
                                if lib_r[1] is not None:
                                    imdb_status_map[str(lib_r[1])] = st
                            for c in imdb_cards:
                                card_status: str | None = None
                                if c.tmdb_id and c.tmdb_id in tmdb_status_map:
                                    card_status = tmdb_status_map[c.tmdb_id]
                                elif c.imdb_id and c.imdb_id in imdb_status_map:
                                    card_status = imdb_status_map[c.imdb_id]
                                if card_status:
                                    c.in_library = True
                                    c.library_status = card_status
                        except Exception as exc:
                            logger.debug(
                                "Failed to enrich imdb screen cards with library status: %s", exc
                            )

                return ScreenPageResponse(items=imdb_cards, next_cursor=next_cursor)
        except Exception as exc:
            logger.debug(
                "Local IMDb discovery query failed, falling back to upstream TMDB: %s", exc
            )

    discover_params = (
        _build_tmdb_discover_params(
            kind,
            genre=genre,
            excluded_genre=excluded_genre,
            year_from=year_from,
            year_to=year_to,
            min_rating=min_rating,
            min_votes=min_votes,
            runtime_min=runtime_min,
            runtime_max=runtime_max,
            sort_by=sort_by,
            hide_unreleased=hide_unreleased,
        )
        if mode == "discover"
        else None
    )

    today_iso = datetime.now(UTC).date().isoformat()

    while len(kept_raw) < LIVE_PAGE_SIZE and pages_fetched < MAX_UPSTREAM_PAGES_PER_REQUEST:
        rem = remaining_time()
        if rem <= 0:
            next_cursor = encode_live_cursor(current_page, current_idx)
            break

        try:
            upstream_data = await asyncio.wait_for(
                client.fetch_upstream_list_page(
                    kind,
                    query=query,
                    mode=mode,
                    page=current_page,
                    discover_params=discover_params,
                ),
                timeout=rem,
            )
        except TimeoutError:
            next_cursor = encode_live_cursor(current_page, current_idx)
            break

        pages_fetched += 1
        results: list[dict[str, Any]] = upstream_data.get("results") or []
        total_pages = int(upstream_data.get("total_pages") or 1)

        if not results or current_idx >= len(results):
            if current_page >= total_pages:
                next_cursor = None
                break
            current_page += 1
            current_idx = 0
            continue

        slice_items = list(enumerate(results[current_idx:], start=current_idx))

        mapped_anibridge_show_ids: set[int] = set()
        if kind == "tv":
            candidate_show_ids = [
                item["id"] for _, item in slice_items if isinstance(item.get("id"), int)
            ]
            if candidate_show_ids:
                mapped_anibridge_show_ids = await get_anibridge_mapped_show_ids(
                    session, candidate_show_ids
                )

        # 1. Identify candidates that pass immediate AN-SEG-3 / AN-SEG-2 checks
        candidates_to_resolve: list[int] = []
        for _, item in slice_items:
            tmdb_id = item.get("id")
            if not isinstance(tmdb_id, int):
                continue
            if tmdb_id in excluded_tmdb_ids:
                continue
            if hide_unreleased and is_raw_item_unreleased(kind, item, today_iso):
                continue
            tmdb_v_avg = (
                float(item["vote_average"])
                if item.get("vote_average") is not None
                else None
            )
            tmdb_v_cnt = (
                int(item["vote_count"]) if item.get("vote_count") is not None else None
            )
            if min_rating is not None and (tmdb_v_avg is None or tmdb_v_avg < min_rating):
                continue
            if min_votes is not None and (tmdb_v_cnt is None or tmdb_v_cnt < min_votes):
                continue
            if kind == "tv" and mode == "trending" and is_talk_show(item):
                continue
            ov_action = overrides.get(tmdb_id)
            is_mapped = tmdb_id in mapped_anibridge_show_ids
            if filter_anime(
                item,
                override_action=ov_action,
                has_anime_keyword=False,
                is_anibridge_mapped=is_mapped,
            ):
                candidates_to_resolve.append(tmdb_id)

        # 2. Batch-fetch cached tmdb_external rows on session (single query)
        resolved_map = await _get_cached_tmdb_externals_map(
            session, kind, candidates_to_resolve
        )

        # 3. Launch concurrent TMDB HTTP calls (max 8 in flight) for cache misses
        missing_ids = [
            tid for tid in dict.fromkeys(candidates_to_resolve) if tid not in resolved_map
        ]
        details_map: dict[int, dict[str, Any]] = {}

        async def _fetch_external_http(
            tid: int,
            target_map: dict[int, dict[str, Any]],
        ) -> tuple[str | None, bool]:
            async with semaphore:
                details = await client.fetch_details(
                    kind,
                    tid,
                    append_to_response="external_ids,keywords",
                )
                target_map[tid] = details
                ext_ids = details.get("external_ids") or {}
                imdb_id = _clean_imdb_id(ext_ids.get("imdb_id") or details.get("imdb_id"))
                _, has_anime_kw = extract_keywords_from_details(details)
                return imdb_id, has_anime_kw

        http_tasks: dict[int, asyncio.Task[tuple[str | None, bool]]] = {
            tid: asyncio.create_task(_fetch_external_http(tid, details_map)) for tid in missing_ids
        }

        timed_out_in_page = False
        page_completed = True
        newly_resolved: list[tuple[int, str | None, bool]] = []

        try:
            for idx_in_page, item in slice_items:
                tmdb_id = item.get("id")
                if not isinstance(tmdb_id, int):
                    current_idx = idx_in_page + 1
                    continue

                if tmdb_id in excluded_tmdb_ids:
                    current_idx = idx_in_page + 1
                    continue

                if hide_unreleased and is_raw_item_unreleased(kind, item, today_iso):
                    current_idx = idx_in_page + 1
                    continue

                tmdb_v_avg = (
                    float(item["vote_average"])
                    if item.get("vote_average") is not None
                    else None
                )
                tmdb_v_cnt = (
                    int(item["vote_count"]) if item.get("vote_count") is not None else None
                )
                if min_rating is not None and (tmdb_v_avg is None or tmdb_v_avg < min_rating):
                    current_idx = idx_in_page + 1
                    continue
                if min_votes is not None and (tmdb_v_cnt is None or tmdb_v_cnt < min_votes):
                    current_idx = idx_in_page + 1
                    continue

                if kind == "tv" and mode == "trending" and is_talk_show(item):
                    current_idx = idx_in_page + 1
                    continue

                ov_action = overrides.get(tmdb_id)
                is_mapped = tmdb_id in mapped_anibridge_show_ids
                if not filter_anime(
                    item,
                    override_action=ov_action,
                    has_anime_keyword=False,
                    is_anibridge_mapped=is_mapped,
                ):
                    current_idx = idx_in_page + 1
                    continue

                if tmdb_id not in resolved_map:
                    rem = remaining_time()
                    if rem <= 0:
                        timed_out_in_page = True
                        next_cursor = encode_live_cursor(current_page, idx_in_page)
                        page_completed = False
                        break
                    task = http_tasks[tmdb_id]
                    try:
                        imdb_id, has_anime_kw = await asyncio.wait_for(
                            asyncio.shield(task), timeout=rem
                        )
                    except TimeoutError:
                        timed_out_in_page = True
                        next_cursor = encode_live_cursor(current_page, idx_in_page)
                        page_completed = False
                        break

                    resolved_map[tmdb_id] = (imdb_id, has_anime_kw)
                    newly_resolved.append((tmdb_id, imdb_id, has_anime_kw))

                imdb_id, has_anime_kw = resolved_map[tmdb_id]
                current_idx = idx_in_page + 1

                if not filter_anime(
                    item,
                    override_action=ov_action,
                    has_anime_keyword=has_anime_kw,
                    is_anibridge_mapped=is_mapped,
                ):
                    continue

                if (
                    kind == "tv"
                    and mode == "trending"
                    and is_talk_show(item, details_map.get(tmdb_id))
                ):
                    continue

                kept_raw.append((item, imdb_id))
                if len(kept_raw) >= LIVE_PAGE_SIZE:
                    if current_idx < len(results):
                        next_cursor = encode_live_cursor(current_page, current_idx)
                    elif current_page < total_pages:
                        next_cursor = encode_live_cursor(current_page + 1, 0)
                    else:
                        next_cursor = None
                    page_completed = False
                    break
        finally:
            for t in http_tasks.values():
                if not t.done():
                    t.cancel()
            if http_tasks:
                await asyncio.gather(*http_tasks.values(), return_exceptions=True)
            if newly_resolved:
                await _batch_upsert_tmdb_externals(session, kind, newly_resolved)

        if timed_out_in_page or len(kept_raw) >= LIVE_PAGE_SIZE:
            break

        if page_completed:
            if current_page >= total_pages:
                next_cursor = None
                break
            current_page += 1
            current_idx = 0
            if pages_fetched >= MAX_UPSTREAM_PAGES_PER_REQUEST:
                next_cursor = encode_live_cursor(current_page, 0)
                break

    imdb_ids = [imdb_id for _, imdb_id in kept_raw if imdb_id]
    imdb_lookup: dict[str, tuple[float, int]] = {}
    if imdb_ids:
        rem = remaining_time()
        if rem > 0:
            try:
                imdb_lookup = await asyncio.wait_for(
                    get_imdb_ratings_by_tconsts(session, imdb_ids),
                    timeout=rem,
                )
            except TimeoutError:
                imdb_lookup = {}

    unmatched_raw_items = [it for it, iid in kept_raw if not iid or iid not in imdb_lookup]
    title_year_lookup: dict[int, tuple[str, float, int]] = {}
    if unmatched_raw_items and remaining_time() > 0:
        title_year_lookup = await _match_imdb_ratings_by_title_and_year(
            session, kind, unmatched_raw_items
        )

    cards: list[ScreenCardItem] = []
    for item, imdb_id in kept_raw:
        tmdb_id = int(item["id"])
        title = str(item.get("title") if kind == "movie" else item.get("name") or "Untitled")
        date_str = item.get("release_date") if kind == "movie" else item.get("first_air_date")
        genre_ids = [int(g) for g in (item.get("genre_ids") or []) if isinstance(g, int)]
        imdb_info = imdb_lookup.get(imdb_id) if imdb_id else None
        if imdb_info is None and tmdb_id in title_year_lookup:
            fb_tconst, fb_rat, fb_vts = title_year_lookup[tmdb_id]
            imdb_id = imdb_id or fb_tconst
            imdb_info = (fb_rat, fb_vts)

        tmdb_vote_avg = (
            float(item["vote_average"])
            if item.get("vote_average") is not None
            else None
        )
        tmdb_vote_cnt = (
            int(item["vote_count"]) if item.get("vote_count") is not None else None
        )
        imdb_rat = imdb_info[0] if imdb_info else None
        imdb_vts = imdb_info[1] if imdb_info else None

        if hide_unreleased and is_raw_item_unreleased(kind, item, today_iso):
            continue
        if min_rating is not None and (tmdb_vote_avg is None or tmdb_vote_avg < min_rating):
            continue
        if min_votes is not None and (tmdb_vote_cnt is None or tmdb_vote_cnt < min_votes):
            continue
        if min_imdb_rating is not None and (imdb_rat is None or imdb_rat < min_imdb_rating):
            continue
        if min_imdb_votes is not None and (imdb_vts is None or imdb_vts < min_imdb_votes):
            continue

        cards.append(
            ScreenCardItem(
                kind=kind,
                tmdb_id=tmdb_id,
                imdb_id=imdb_id,
                title=title,
                release_year=_parse_year(date_str),
                release_date=date_str if isinstance(date_str, str) and date_str else None,
                is_unreleased=is_raw_item_unreleased(kind, item, today_iso),
                overview=item.get("overview"),
                poster_path=item.get("poster_path"),
                backdrop_path=item.get("backdrop_path"),
                genres=_map_genre_names(kind, genre_ids),
                tmdb_vote_average=tmdb_vote_avg,
                tmdb_vote_count=tmdb_vote_cnt,
                imdb_rating=imdb_rat,
                imdb_votes=imdb_vts,
            )
        )

    if user_id and cards:
        tmdb_ids = [c.tmdb_id for c in cards]
        _media_t = sa.table(
            "media",
            sa.column("id", sa.UUID),
            sa.column("kind", sa.String),
            sa.column("tmdb_id", sa.Integer),
        )
        _lib_t = sa.table(
            "library_entries",
            sa.column("user_id", sa.UUID),
            sa.column("media_id", sa.UUID),
            sa.column("status", sa.String),
        )
        stmt = (
            select(_media_t.c.tmdb_id, _lib_t.c.status)
            .join(_lib_t, _lib_t.c.media_id == _media_t.c.id)
            .where(
                _lib_t.c.user_id == user_id,
                _media_t.c.kind == kind,
                _media_t.c.tmdb_id.in_(tmdb_ids),
            )
        )
        try:
            lib_res = await session.execute(stmt)
            status_map = {row[0]: str(row[1]) for row in lib_res.all()}
            for c in cards:
                if c.tmdb_id in status_map:
                    c.in_library = True
                    c.library_status = status_map[c.tmdb_id]
        except Exception as exc:
            logger.debug("Failed to enrich screen cards with library status: %s", exc)

    if sort_by and sort_by.startswith("imdb_"):
        is_desc = sort_by.endswith(".desc")
        if "imdb_rating" in sort_by:
            cards.sort(
                key=lambda c: (c.imdb_rating is not None, c.imdb_rating or 0.0),
                reverse=is_desc,
            )
        elif "imdb_votes" in sort_by:
            cards.sort(
                key=lambda c: (c.imdb_votes is not None, c.imdb_votes or 0),
                reverse=is_desc,
            )
        elif "imdb_wr" in sort_by:
            def _calc_card_wr(c: ScreenCardItem) -> float:
                if c.imdb_rating is None or c.imdb_votes is None or c.imdb_votes <= 0:
                    return 0.0
                v = float(c.imdb_votes)
                m = 1000.0
                c_mean = 6.8
                return (v / (v + m)) * float(c.imdb_rating) + (m / (v + m)) * c_mean

            cards.sort(
                key=lambda c: (c.imdb_rating is not None, _calc_card_wr(c)),
                reverse=is_desc,
            )

    return ScreenPageResponse(items=cards, next_cursor=next_cursor)


# ===========================================================================
# 6. Storage Boundary: ensure_stored() vs Dismissal (R1, R3, ARCHITECTURE §6)
# ===========================================================================


def _parse_iso_date(val: str | None) -> date | None:
    if not val:
        return None
    try:
        return date.fromisoformat(val[:10])
    except ValueError:
        return None


async def ensure_dismissal_media(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    tmdb_id: int,
    *,
    title: str = "Dismissed Title",
    release_year: int | None = None,
) -> uuid.UUID:
    """Create ONLY media identity for a dismissal without storing Movie/Show (R3)."""
    media = await catalog_get_or_create(
        session,
        kind=kind,
        tmdb_id=tmdb_id,
        title=title,
        release_year=release_year,
    )
    await session.commit()
    return media.id


async def ensure_stored(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    tmdb_id: int,
    *,
    tmdb_client: TmdbApiClient | None = None,
    force_refresh: bool = False,
    reject_anime: bool = False,
    now: datetime | None = None,
) -> uuid.UUID:
    """Fetch full TMDB details and store/update Movie or Show (+ Seasons/Episodes) in Postgres."""
    if not force_refresh:
        if kind == "movie":
            existing_movie_id = (
                await session.execute(
                    select(Movie.media_id).where(Movie.tmdb_id == tmdb_id)
                )
            ).scalar_one_or_none()
            if existing_movie_id is not None:
                mid = getattr(existing_movie_id, "media_id", existing_movie_id)
                if reject_anime:
                    existing_movie_row = (
                        await session.execute(
                            select(Movie).where(Movie.media_id == mid)
                        )
                    ).scalar_one_or_none()
                    if isinstance(existing_movie_row, Movie):
                        overrides = await get_overrides_map(session, kind)
                        ov_action = overrides.get(tmdb_id)
                        has_anime_kw = any(
                            str(k).strip().lower() == "anime"
                            for k in (existing_movie_row.keywords or [])
                        )
                        stored_dict: dict[str, Any] = {
                            "genres": existing_movie_row.genres or [],
                            "original_language": existing_movie_row.original_language,
                            "origin_country": existing_movie_row.countries or [],
                        }
                        if is_anime_title(
                            stored_dict,
                            override_action=ov_action,
                            has_anime_keyword=has_anime_kw,
                        ):
                            raise AnimeSegregationError(
                                f"Cannot store {kind} #{tmdb_id}: item is identified as anime and "
                                "belongs in the Anime catalog."
                            )
                return mid
        else:
            existing_show_id = (
                await session.execute(
                    select(Show.media_id).where(Show.tmdb_id == tmdb_id)
                )
            ).scalar_one_or_none()
            if existing_show_id is not None:
                mid = getattr(existing_show_id, "media_id", existing_show_id)
                if reject_anime:
                    existing_show_row = (
                        await session.execute(
                            select(Show).where(Show.media_id == mid)
                        )
                    ).scalar_one_or_none()
                    if isinstance(existing_show_row, Show):
                        overrides = await get_overrides_map(session, kind)
                        ov_action = overrides.get(tmdb_id)
                        has_anime_kw = any(
                            str(k).strip().lower() == "anime"
                            for k in (existing_show_row.keywords or [])
                        )
                        stored_dict = {
                            "genres": existing_show_row.genres or [],
                            "original_language": existing_show_row.original_language,
                            "origin_country": existing_show_row.origin_country or [],
                        }
                        if is_anime_title(
                            stored_dict,
                            override_action=ov_action,
                            has_anime_keyword=has_anime_kw,
                        ):
                            raise AnimeSegregationError(
                                f"Cannot store {kind} #{tmdb_id}: item is identified as anime and "
                                "belongs in the Anime catalog."
                            )
                return mid

    client = tmdb_client or get_tmdb_client()
    details = await client.fetch_details(
        kind,
        tmdb_id,
        append_to_response="credits,keywords,external_ids",
        use_cache=not force_refresh,
    )

    ext_ids = details.get("external_ids") or {}
    imdb_id = _clean_imdb_id(ext_ids.get("imdb_id") or details.get("imdb_id"))

    keywords_list, has_anime_kw = extract_keywords_from_details(details)

    overrides = await get_overrides_map(session, kind)
    ov_action = overrides.get(tmdb_id)

    if ov_action == "force_hide" or (
        reject_anime
        and is_anime_title(
            details, override_action=ov_action, has_anime_keyword=has_anime_kw
        )
    ):
        await _upsert_tmdb_external(
            session,
            kind=kind,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            has_anime_keyword=has_anime_kw,
        )
        raise AnimeSegregationError(
            f"Cannot store {kind} #{tmdb_id}: item is identified as anime and "
            "belongs in the Anime catalog."
        )

    genres_list = [
        str(g["name"]).strip()
        for g in (details.get("genres") or [])
        if isinstance(g, dict) and g.get("name")
    ]
    credits_raw = details.get("credits") or {}
    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)

    if kind == "movie":
        title = str(details.get("title") or "Untitled")
        rel_date = _parse_iso_date(details.get("release_date"))
        rel_year = rel_date.year if rel_date else None
        countries = [
            str(c.get("iso_3166_1")).strip()
            for c in (details.get("production_countries") or [])
            if isinstance(c, dict) and c.get("iso_3166_1")
        ]

        media = await catalog_get_or_create(
            session,
            kind="movie",
            tmdb_id=tmdb_id,
            title=title,
            release_year=rel_year,
            imdb_id=imdb_id,
        )
        media_id = media.id

        vote_avg = (
            Decimal(str(details["vote_average"]))
            if details.get("vote_average") is not None
            else None
        )
        existing_movie = (
            await session.execute(select(Movie).where(Movie.media_id == media_id))
        ).scalar_one_or_none()

        if existing_movie is not None:
            existing_movie.imdb_id = imdb_id
            existing_movie.title = title
            existing_movie.original_language = details.get("original_language")
            existing_movie.overview = details.get("overview")
            existing_movie.release_date = rel_date
            existing_movie.runtime = details.get("runtime")
            existing_movie.genres = genres_list
            existing_movie.keywords = keywords_list
            existing_movie.countries = countries
            existing_movie.poster_path = details.get("poster_path")
            existing_movie.backdrop_path = details.get("backdrop_path")
            existing_movie.vote_average = vote_avg
            existing_movie.vote_count = details.get("vote_count")
            existing_movie.credits = credits_raw
            existing_movie.fetched_at = current_time
        else:
            session.add(
                Movie(
                    media_id=media_id,
                    tmdb_id=tmdb_id,
                    imdb_id=imdb_id,
                    title=title,
                    original_language=details.get("original_language"),
                    overview=details.get("overview"),
                    release_date=rel_date,
                    runtime=details.get("runtime"),
                    genres=genres_list,
                    keywords=keywords_list,
                    countries=countries,
                    poster_path=details.get("poster_path"),
                    backdrop_path=details.get("backdrop_path"),
                    vote_average=vote_avg,
                    vote_count=details.get("vote_count"),
                    credits=credits_raw,
                    fetched_at=current_time,
                )
            )

        await _upsert_tmdb_external(
            session,
            kind="movie",
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            has_anime_keyword=has_anime_kw,
        )
        await session.commit()
        return media_id

    # TV Show
    name = str(details.get("name") or "Untitled")
    first_air = _parse_iso_date(details.get("first_air_date"))
    last_air = _parse_iso_date(details.get("last_air_date"))
    rel_year = first_air.year if first_air else None
    tvdb_id = ext_ids.get("tvdb_id")
    origin_country = [str(c) for c in (details.get("origin_country") or []) if c]
    networks = [
        str(n["name"]).strip()
        for n in (details.get("networks") or [])
        if isinstance(n, dict) and n.get("name")
    ]
    next_ep_info = details.get("next_episode_to_air") or {}
    next_air_date = _parse_iso_date(
        next_ep_info.get("air_date") if isinstance(next_ep_info, dict) else None
    )

    media = await catalog_get_or_create(
        session,
        kind="tv",
        tmdb_id=tmdb_id,
        title=name,
        release_year=rel_year,
        imdb_id=imdb_id,
    )
    media_id = media.id

    vote_avg = (
        Decimal(str(details["vote_average"]))
        if details.get("vote_average") is not None
        else None
    )
    existing_show = (
        await session.execute(select(Show).where(Show.media_id == media_id))
    ).scalar_one_or_none()

    if existing_show is not None:
        existing_show.imdb_id = imdb_id
        existing_show.tvdb_id = int(tvdb_id) if isinstance(tvdb_id, int) else None
        existing_show.name = name
        existing_show.original_language = details.get("original_language")
        existing_show.origin_country = origin_country
        existing_show.overview = details.get("overview")
        existing_show.first_air_date = first_air
        existing_show.last_air_date = last_air
        existing_show.status = details.get("status")
        existing_show.networks = networks
        existing_show.genres = genres_list
        existing_show.keywords = keywords_list
        existing_show.poster_path = details.get("poster_path")
        existing_show.backdrop_path = details.get("backdrop_path")
        existing_show.vote_average = vote_avg
        existing_show.vote_count = details.get("vote_count")
        existing_show.credits = credits_raw
        existing_show.next_episode_air_date = next_air_date
        existing_show.fetched_at = current_time
    else:
        session.add(
            Show(
                media_id=media_id,
                tmdb_id=tmdb_id,
                imdb_id=imdb_id,
                tvdb_id=int(tvdb_id) if isinstance(tvdb_id, int) else None,
                name=name,
                original_language=details.get("original_language"),
                origin_country=origin_country,
                overview=details.get("overview"),
                first_air_date=first_air,
                last_air_date=last_air,
                status=details.get("status"),
                networks=networks,
                genres=genres_list,
                keywords=keywords_list,
                poster_path=details.get("poster_path"),
                backdrop_path=details.get("backdrop_path"),
                vote_average=vote_avg,
                vote_count=details.get("vote_count"),
                credits=credits_raw,
                next_episode_air_date=next_air_date,
                fetched_at=current_time,
            )
        )

    # Show/Season/Episode have no ORM relationship(), so the unit of work does not know the
    # show row must be inserted first. Flush it explicitly before adding children; otherwise
    # an autoflush can emit the episode INSERTs first (episodes_show_media_id_fkey violation).
    await session.flush()

    await session.execute(delete(Episode).where(Episode.show_media_id == media_id))
    await session.execute(delete(Season).where(Season.show_media_id == media_id))

    seasons_raw = [
        s
        for s in (details.get("seasons") or [])
        if isinstance(s, dict) and s.get("season_number") is not None
    ]
    positive_season_nums: list[int] = []
    for s_data in seasons_raw:
        s_num = int(s_data["season_number"])
        season_obj = Season(
            show_media_id=media_id,
            season_number=s_num,
            name=s_data.get("name"),
            air_date=_parse_iso_date(s_data.get("air_date")),
            episode_count=s_data.get("episode_count"),
            poster_path=s_data.get("poster_path"),
        )
        session.add(season_obj)
        if s_num > 0:
            positive_season_nums.append(s_num)

    if positive_season_nums:
        season_sem = asyncio.Semaphore(8)

        async def _fetch_season(s_num: int) -> tuple[int, dict[str, Any] | None]:
            async with season_sem:
                try:
                    return s_num, await client.fetch_season_details(
                        tmdb_id, s_num, use_cache=not force_refresh
                    )
                except Exception as exc:
                    logger.warning(
                        "Could not fetch season %s for show tmdb_id=%s: %s",
                        s_num,
                        tmdb_id,
                        exc,
                    )
                    return s_num, None

        season_details = await asyncio.gather(
            *(_fetch_season(s_num) for s_num in positive_season_nums)
        )
        for s_num, s_detail in season_details:
            if not s_detail:
                continue
            for ep_data in s_detail.get("episodes") or []:
                if not isinstance(ep_data, dict) or ep_data.get("episode_number") is None:
                    continue
                ep_obj = Episode(
                    show_media_id=media_id,
                    season_number=s_num,
                    episode_number=int(ep_data["episode_number"]),
                    name=ep_data.get("name"),
                    air_date=_parse_iso_date(ep_data.get("air_date")),
                    runtime=ep_data.get("runtime"),
                    vote_average=(
                        Decimal(str(ep_data["vote_average"]))
                        if ep_data.get("vote_average") is not None
                        else None
                    ),
                )
                session.add(ep_obj)

    await _upsert_tmdb_external(
        session,
        kind="tv",
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        has_anime_keyword=has_anime_kw,
    )
    await session.commit()
    return media_id


async def run_tmdb_refresh_library(
    job_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    tmdb_client: TmdbApiClient | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Refresh stored Movies and TV Shows per ARCHITECTURE §6.

    - Followed shows, shows with status in ('Returning Series', 'In Production'),
      followed movies, and movies with a future release_date -> refreshed daily.
    - All other stored movies and shows -> refreshed when fetched_at is older than 7 days.
    - Uses one details call per title with append_to_response=credits,keywords,external_ids
      (plus season details for refreshed shows).
    """
    from app.core.db import async_session_maker

    maker = session_factory or async_session_maker
    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)
    today_date = current_time.date()
    stale_cutoff = current_time - timedelta(days=7)

    async with maker() as session:
        followed_rows = (
            await session.execute(
                text(
                    """
                    SELECT DISTINCT media_id
                    FROM library_entries
                    WHERE is_followed = true
                    """
                )
            )
        ).all()
        followed_media_ids = {
            r[0] if isinstance(r[0], uuid.UUID) else uuid.UUID(str(r[0]))
            for r in followed_rows
            if r[0] is not None
        }

        movie_rows = (
            await session.execute(
                select(
                    Movie.media_id,
                    Movie.tmdb_id,
                    Movie.release_date,
                    Movie.fetched_at,
                )
            )
        ).all()

        show_rows = (
            await session.execute(
                select(
                    Show.media_id,
                    Show.tmdb_id,
                    Show.status,
                    Show.fetched_at,
                )
            )
        ).all()

    movies_to_refresh: list[int] = []
    for m_mid, m_tmdb_id, m_rel_date, m_fetched in movie_rows:
        fetched_utc = (
            m_fetched.replace(tzinfo=UTC)
            if m_fetched.tzinfo is None
            else m_fetched.astimezone(UTC)
        )
        is_daily = (
            m_mid in followed_media_ids
            or (m_rel_date is not None and m_rel_date >= today_date)
        )
        if is_daily or fetched_utc < stale_cutoff:
            movies_to_refresh.append(int(m_tmdb_id))

    shows_to_refresh: list[int] = []
    for s_mid, s_tmdb_id, s_status, s_fetched in show_rows:
        fetched_utc = (
            s_fetched.replace(tzinfo=UTC)
            if s_fetched.tzinfo is None
            else s_fetched.astimezone(UTC)
        )
        is_daily = (
            s_mid in followed_media_ids
            or (s_status in ("Returning Series", "In Production"))
        )
        if is_daily or fetched_utc < stale_cutoff:
            shows_to_refresh.append(int(s_tmdb_id))

    movies_refreshed = 0
    shows_refreshed = 0
    errors = 0

    for tmdb_id in movies_to_refresh:
        try:
            async with maker() as session:
                await ensure_stored(
                    session,
                    "movie",
                    tmdb_id,
                    tmdb_client=tmdb_client,
                    force_refresh=True,
                    now=current_time,
                )
                movies_refreshed += 1
        except Exception as exc:
            logger.warning("Failed to refresh movie tmdb_id=%s: %s", tmdb_id, exc)
            errors += 1

    for tmdb_id in shows_to_refresh:
        try:
            async with maker() as session:
                await ensure_stored(
                    session,
                    "tv",
                    tmdb_id,
                    tmdb_client=tmdb_client,
                    force_refresh=True,
                    now=current_time,
                )
                shows_refreshed += 1
        except Exception as exc:
            logger.warning("Failed to refresh show tmdb_id=%s: %s", tmdb_id, exc)
            errors += 1

    return {
        "movies_refreshed": movies_refreshed,
        "shows_refreshed": shows_refreshed,
        "errors": errors,
    }


# ===========================================================================
# 7. Movie, Show & Season Detail Queries (Live + Stored + IMDb Ratings)
# ===========================================================================


def _extract_cast_and_directors(
    credits: dict[str, Any],
) -> tuple[list[CastMemberItem], list[CrewMemberItem]]:
    cast_items: list[CastMemberItem] = []
    for c in (credits.get("cast") or [])[:12]:
        if isinstance(c, dict) and c.get("name"):
            cast_items.append(
                CastMemberItem(
                    id=c.get("id"),
                    name=str(c["name"]),
                    character=c.get("character"),
                    profile_path=c.get("profile_path"),
                )
            )
    directors: list[CrewMemberItem] = []
    for cr in credits.get("crew") or []:
        if isinstance(cr, dict) and cr.get("job") == "Director" and cr.get("name"):
            directors.append(
                CrewMemberItem(id=cr.get("id"), name=str(cr["name"]), job="Director")
            )
    return cast_items, directors


MAX_SIMILAR_ITEMS = 12


async def _get_user_screen_library_status_map(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    tmdb_ids: Sequence[int],
    user_id: uuid.UUID | None,
) -> dict[int, str]:
    """Return {tmdb_id: library_status} for tracked titles of the given kind."""
    if not user_id or not tmdb_ids:
        return {}
    _media_t = sa.table(
        "media",
        sa.column("id", sa.UUID),
        sa.column("kind", sa.String),
        sa.column("tmdb_id", sa.Integer),
    )
    _lib_t = sa.table(
        "library_entries",
        sa.column("user_id", sa.UUID),
        sa.column("media_id", sa.UUID),
        sa.column("status", sa.String),
    )
    stmt = (
        select(_media_t.c.tmdb_id, _lib_t.c.status)
        .join(_lib_t, _lib_t.c.media_id == _media_t.c.id)
        .where(
            _lib_t.c.user_id == user_id,
            _media_t.c.kind == kind,
            _media_t.c.tmdb_id.in_(list(tmdb_ids)),
        )
    )
    try:
        res = await session.execute(stmt)
        return {
            int(row[0]): str(row[1])
            for row in res.all()
            if isinstance(row, (tuple, list)) and len(row) >= 2 and row[0] is not None
        }
    except Exception as exc:
        logger.debug("Failed to query screen library status map: %s", exc)
        return {}


async def _extract_and_enrich_similar_items(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    focal_tmdb_id: int,
    details: dict[str, Any],
    *,
    overrides: dict[int, str],
    user_id: uuid.UUID | None = None,
) -> list[ScreenCardItem]:
    """Extract, deduplicate, filter non-anime, and enrich similar/recommended TMDB items."""
    raw_candidates: list[dict[str, Any]] = []
    for block_key in ("recommendations", "similar"):
        block = details.get(block_key)
        if isinstance(block, dict):
            res_list = block.get("results")
            if isinstance(res_list, list):
                for item in res_list:
                    if isinstance(item, dict):
                        raw_candidates.append(item)

    if not raw_candidates:
        return []

    seen_ids: set[int] = {focal_tmdb_id}
    mapped_anibridge_show_ids: set[int] = set()
    if kind == "tv":
        raw_ids = [int(it["id"]) for it in raw_candidates if isinstance(it.get("id"), int)]
        if raw_ids:
            mapped_anibridge_show_ids = await get_anibridge_mapped_show_ids(session, raw_ids)

    filtered_raw: list[dict[str, Any]] = []
    for item in raw_candidates:
        cid = item.get("id")
        if not isinstance(cid, int) or cid <= 0 or cid in seen_ids:
            continue
        if bool(item.get("adult")):
            continue
        ov_action = overrides.get(cid)
        is_mapped = cid in mapped_anibridge_show_ids
        if not filter_anime(
            item,
            override_action=ov_action,
            has_anime_keyword=False,
            is_anibridge_mapped=is_mapped,
        ):
            continue
        if ov_action != "force_show" and is_an_seg_2_fallback_anime(item):
            continue
        if kind == "tv" and is_talk_show(item):
            continue
        seen_ids.add(cid)
        filtered_raw.append(item)
        if len(filtered_raw) >= MAX_SIMILAR_ITEMS * 2:
            break

    if not filtered_raw:
        return []

    candidate_ids = [int(it["id"]) for it in filtered_raw]
    ext_map = await _get_cached_tmdb_externals_map(session, kind, candidate_ids)

    kept_items: list[tuple[dict[str, Any], str | None]] = []
    for item in filtered_raw:
        cid = int(item["id"])
        ov_action = overrides.get(cid)
        imdb_id: str | None = None
        if cid in ext_map:
            cached_imdb, cached_anime_kw = ext_map[cid]
            if cached_anime_kw and ov_action != "force_show":
                continue
            imdb_id = cached_imdb
        kept_items.append((item, imdb_id))
        if len(kept_items) >= MAX_SIMILAR_ITEMS:
            break

    imdb_ids = [iid for _, iid in kept_items if iid]
    imdb_lookup = await get_imdb_ratings_by_tconsts(session, imdb_ids) if imdb_ids else {}

    unmatched_sim_items = [it for it, iid in kept_items if not iid or iid not in imdb_lookup]
    sim_title_year_lookup = (
        await _match_imdb_ratings_by_title_and_year(session, kind, unmatched_sim_items)
        if unmatched_sim_items
        else {}
    )

    status_map = await _get_user_screen_library_status_map(
        session,
        kind,
        [int(it["id"]) for it, _ in kept_items],
        user_id,
    )

    cards: list[ScreenCardItem] = []
    today_iso = datetime.now(UTC).date().isoformat()
    for item, imdb_id in kept_items:
        cid = int(item["id"])
        title = str(item.get("title") if kind == "movie" else item.get("name") or "Untitled")
        date_str = item.get("release_date") if kind == "movie" else item.get("first_air_date")
        genre_ids = [int(g) for g in (item.get("genre_ids") or []) if isinstance(g, int)]
        imdb_info = imdb_lookup.get(imdb_id) if imdb_id else None
        if imdb_info is None and cid in sim_title_year_lookup:
            fb_tconst, fb_rat, fb_vts = sim_title_year_lookup[cid]
            imdb_id = imdb_id or fb_tconst
            imdb_info = (fb_rat, fb_vts)
        lib_status = status_map.get(cid)

        cards.append(
            ScreenCardItem(
                kind=kind,
                tmdb_id=cid,
                imdb_id=imdb_id,
                title=title,
                release_year=_parse_year(date_str),
                release_date=date_str if isinstance(date_str, str) and date_str else None,
                is_unreleased=is_raw_item_unreleased(kind, item, today_iso),
                overview=item.get("overview"),
                poster_path=item.get("poster_path"),
                backdrop_path=item.get("backdrop_path"),
                genres=_map_genre_names(kind, genre_ids),
                tmdb_vote_average=(
                    float(item["vote_average"])
                    if item.get("vote_average") is not None
                    else None
                ),
                tmdb_vote_count=(
                    int(item["vote_count"]) if item.get("vote_count") is not None else None
                ),
                imdb_rating=imdb_info[0] if imdb_info else None,
                imdb_votes=imdb_info[1] if imdb_info else None,
                in_library=lib_status is not None,
                library_status=lib_status,
            )
        )

    return cards


async def get_movie_detail(
    session: AsyncSession,
    tmdb_id: int,
    *,
    user_id: uuid.UUID | None = None,
    tmdb_client: TmdbApiClient | None = None,
) -> MovieDetailResponse | None:
    """Return Movie detail (stored if tracked, otherwise live from TMDB) with IMDb ratings."""
    overrides = await get_overrides_map(session, "movie")
    ov_action = overrides.get(tmdb_id)
    if ov_action == "force_hide":
        return None

    client = tmdb_client or get_tmdb_client()
    details = await client.fetch_details(
        "movie",
        tmdb_id,
        append_to_response="credits,keywords,external_ids,videos,recommendations,similar",
    )

    _, has_anime_kw = extract_keywords_from_details(details)
    if not filter_anime(details, override_action=ov_action, has_anime_keyword=has_anime_kw):
        return None

    ext_ids = details.get("external_ids") or {}
    imdb_id = _clean_imdb_id(ext_ids.get("imdb_id") or details.get("imdb_id"))

    await _upsert_tmdb_external(
        session,
        kind="movie",
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        has_anime_keyword=has_anime_kw,
    )

    imdb_map = await get_imdb_ratings_by_tconsts(session, [imdb_id] if imdb_id else [])
    imdb_info = imdb_map.get(imdb_id) if imdb_id else None

    cast_items, directors = _extract_cast_and_directors(details.get("credits") or {})
    rel_date = details.get("release_date") or None
    genres = [
        str(g["name"]).strip()
        for g in (details.get("genres") or [])
        if isinstance(g, dict) and g.get("name")
    ]
    countries = [
        str(c.get("iso_3166_1")).strip()
        for c in (details.get("production_countries") or [])
        if isinstance(c, dict) and c.get("iso_3166_1")
    ]
    prod_countries = [
        str(c.get("name") or c.get("iso_3166_1")).strip()
        for c in (details.get("production_countries") or [])
        if isinstance(c, dict) and (c.get("name") or c.get("iso_3166_1"))
    ]
    prod_companies = [
        ProductionCompanyItem(
            id=c.get("id"),
            name=str(c.get("name")),
            logo_path=c.get("logo_path"),
            origin_country=c.get("origin_country"),
        )
        for c in (details.get("production_companies") or [])
        if isinstance(c, dict) and c.get("name")
    ]
    spoken_langs = [
        str(lang.get("english_name") or lang.get("name")).strip()
        for lang in (details.get("spoken_languages") or [])
        if isinstance(lang, dict) and (lang.get("english_name") or lang.get("name"))
    ]
    has_during_credits, has_after_credits = extract_credit_stingers(details)

    collection_item: MovieCollectionItem | None = None
    btc = details.get("belongs_to_collection")
    if isinstance(btc, dict) and btc.get("id"):
        col_id = int(btc["id"])
        try:
            col_data = await client.fetch_collection(col_id)
            parts: list[CollectionMovieItem] = []
            for p in col_data.get("parts") or []:
                if isinstance(p, dict) and isinstance(p.get("id"), int):
                    p_tid = int(p["id"])
                    p_ov = overrides.get(p_tid)
                    if filter_anime(p, override_action=p_ov, has_anime_keyword=False):
                        p_date = p.get("release_date") or None
                        parts.append(
                            CollectionMovieItem(
                                tmdb_id=p_tid,
                                title=str(p.get("title") or "Untitled"),
                                release_date=p_date,
                                release_year=_parse_year(p_date),
                                poster_path=p.get("poster_path"),
                                backdrop_path=p.get("backdrop_path"),
                                overview=p.get("overview"),
                                tmdb_vote_average=(
                                    float(p["vote_average"])
                                    if p.get("vote_average") is not None
                                    else None
                                ),
                            )
                        )
            parts.sort(key=lambda x: x.release_date or "9999-99-99")
            collection_item = MovieCollectionItem(
                id=col_id,
                name=str(col_data.get("name") or btc.get("name") or "Collection"),
                overview=col_data.get("overview"),
                poster_path=col_data.get("poster_path") or btc.get("poster_path"),
                backdrop_path=col_data.get("backdrop_path") or btc.get("backdrop_path"),
                parts=parts,
            )
        except Exception as exc:
            logger.warning("Could not fetch collection %s for movie %s: %s", col_id, tmdb_id, exc)
            collection_item = MovieCollectionItem(
                id=col_id,
                name=str(btc.get("name") or "Collection"),
                poster_path=btc.get("poster_path"),
                backdrop_path=btc.get("backdrop_path"),
                parts=[],
            )

    rel_year = _parse_year(rel_date)
    media_row = await catalog_get_or_create(
        session,
        kind="movie",
        tmdb_id=tmdb_id,
        title=str(details.get("title") or "Untitled"),
        release_year=rel_year,
        imdb_id=imdb_id,
    )
    await session.commit()

    similar_cards = await _extract_and_enrich_similar_items(
        session,
        "movie",
        tmdb_id,
        details,
        overrides=overrides,
        user_id=user_id,
    )

    return MovieDetailResponse(
        media_id=media_row.id,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        title=str(details.get("title") or "Untitled"),
        original_title=details.get("original_title"),
        tagline=details.get("tagline"),
        status=details.get("status"),
        original_language=details.get("original_language"),
        overview=details.get("overview"),
        release_date=rel_date,
        release_year=_parse_year(rel_date),
        runtime=details.get("runtime"),
        budget=details.get("budget"),
        revenue=details.get("revenue"),
        homepage=details.get("homepage"),
        genres=genres,
        countries=countries,
        production_companies=prod_companies,
        production_countries=prod_countries,
        spoken_languages=spoken_langs,
        has_after_credits=has_after_credits,
        has_during_credits=has_during_credits,
        collection=collection_item,
        poster_path=details.get("poster_path"),
        backdrop_path=details.get("backdrop_path"),
        tmdb_vote_average=(
            float(details["vote_average"])
            if details.get("vote_average") is not None
            else None
        ),
        tmdb_vote_count=(
            int(details["vote_count"]) if details.get("vote_count") is not None else None
        ),
        imdb_rating=imdb_info[0] if imdb_info else None,
        imdb_votes=imdb_info[1] if imdb_info else None,
        tmdb_url=f"https://www.themoviedb.org/movie/{tmdb_id}",
        imdb_url=f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None,
        trailer_url=extract_youtube_trailer_url(details),
        cast=cast_items,
        directors=directors,
        similar=similar_cards,
    )


async def get_show_detail(
    session: AsyncSession,
    tmdb_id: int,
    *,
    user_id: uuid.UUID | None = None,
    tmdb_client: TmdbApiClient | None = None,
    include_similar: bool = True,
) -> ShowDetailResponse | None:
    """Return TV Show detail with seasons list and IMDb rating/votes."""
    overrides = await get_overrides_map(session, "tv")
    ov_action = overrides.get(tmdb_id)
    if ov_action == "force_hide":
        return None

    if ov_action != "force_show":
        mapped_anilist = await get_anibridge_anilist_id_for_tmdb(session, tmdb_id)
        if mapped_anilist is not None:
            return None

    client = tmdb_client or get_tmdb_client()
    details = await client.fetch_details(
        "tv",
        tmdb_id,
        append_to_response="credits,keywords,external_ids,videos,recommendations,similar",
    )

    _, has_anime_kw = extract_keywords_from_details(details)
    if not filter_anime(details, override_action=ov_action, has_anime_keyword=has_anime_kw):
        return None

    ext_ids = details.get("external_ids") or {}
    imdb_id = _clean_imdb_id(ext_ids.get("imdb_id") or details.get("imdb_id"))

    await _upsert_tmdb_external(
        session,
        kind="tv",
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        has_anime_keyword=has_anime_kw,
    )

    imdb_map = await get_imdb_ratings_by_tconsts(session, [imdb_id] if imdb_id else [])
    imdb_info = imdb_map.get(imdb_id) if imdb_id else None

    season_imdb_avg: dict[int, float] = {}
    if imdb_id:
        imdb_rows = (
            await session.execute(
                select(
                    ImdbEpisode.season,
                    sa.func.avg(ImdbRating.rating),
                )
                .join(ImdbRating, ImdbRating.tconst == ImdbEpisode.tconst)
                .where(ImdbEpisode.parent_tconst == imdb_id)
                .group_by(ImdbEpisode.season)
            )
        ).all()
        for s_no, avg_r in imdb_rows:
            if s_no is not None and avg_r is not None:
                season_imdb_avg[int(s_no)] = round(float(avg_r), 1)

    cast_items, _ = _extract_cast_and_directors(details.get("credits") or {})
    creators = [
        CrewMemberItem(id=cr.get("id"), name=str(cr["name"]), job="Creator")
        for cr in (details.get("created_by") or [])
        if isinstance(cr, dict) and cr.get("name")
    ]

    seasons: list[SeasonSummaryItem] = []
    for s in details.get("seasons") or []:
        if isinstance(s, dict) and s.get("season_number") is not None:
            s_num = int(s["season_number"])
            raw_vote = s.get("vote_average")
            tmdb_v = (
                float(raw_vote)
                if raw_vote is not None and float(raw_vote) > 0
                else None
            )
            seasons.append(
                SeasonSummaryItem(
                    season_number=s_num,
                    name=str(s.get("name") or f"Season {s_num}"),
                    air_date=s.get("air_date"),
                    episode_count=int(s.get("episode_count") or 0),
                    poster_path=s.get("poster_path"),
                    tmdb_vote_average=tmdb_v,
                    imdb_rating=season_imdb_avg.get(s_num),
                )
            )

    first_air = details.get("first_air_date") or None
    next_ep_info = details.get("next_episode_to_air") or {}
    next_air = next_ep_info.get("air_date") if isinstance(next_ep_info, dict) else None

    prod_countries = [
        str(c.get("name") or c.get("iso_3166_1")).strip()
        for c in (details.get("production_countries") or [])
        if isinstance(c, dict) and (c.get("name") or c.get("iso_3166_1"))
    ]
    prod_companies = [
        ProductionCompanyItem(
            id=c.get("id"),
            name=str(c.get("name")),
            logo_path=c.get("logo_path"),
            origin_country=c.get("origin_country"),
        )
        for c in (details.get("production_companies") or [])
        if isinstance(c, dict) and c.get("name")
    ]
    spoken_langs = [
        str(lang.get("english_name") or lang.get("name")).strip()
        for lang in (details.get("spoken_languages") or [])
        if isinstance(lang, dict) and (lang.get("english_name") or lang.get("name"))
    ]
    episode_run_times = [
        int(t) for t in (details.get("episode_run_time") or []) if isinstance(t, int)
    ]

    rel_year = _parse_year(first_air)
    media_row = await catalog_get_or_create(
        session,
        kind="tv",
        tmdb_id=tmdb_id,
        title=str(details.get("name") or "Untitled"),
        release_year=rel_year,
        imdb_id=imdb_id,
    )
    await session.commit()

    similar_cards = (
        await _extract_and_enrich_similar_items(
            session,
            "tv",
            tmdb_id,
            details,
            overrides=overrides,
            user_id=user_id,
        )
        if include_similar
        else []
    )

    return ShowDetailResponse(
        media_id=media_row.id,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        tvdb_id=ext_ids.get("tvdb_id"),
        name=str(details.get("name") or "Untitled"),
        original_name=details.get("original_name"),
        tagline=details.get("tagline"),
        type=details.get("type"),
        original_language=details.get("original_language"),
        origin_country=[str(c) for c in (details.get("origin_country") or []) if c],
        overview=details.get("overview"),
        first_air_date=first_air,
        last_air_date=details.get("last_air_date"),
        release_year=_parse_year(first_air),
        status=details.get("status"),
        number_of_seasons=details.get("number_of_seasons"),
        number_of_episodes=details.get("number_of_episodes"),
        episode_run_time=episode_run_times,
        homepage=details.get("homepage"),
        networks=[
            str(n["name"]).strip()
            for n in (details.get("networks") or [])
            if isinstance(n, dict) and n.get("name")
        ],
        genres=[
            str(g["name"]).strip()
            for g in (details.get("genres") or [])
            if isinstance(g, dict) and g.get("name")
        ],
        production_companies=prod_companies,
        production_countries=prod_countries,
        spoken_languages=spoken_langs,
        poster_path=details.get("poster_path"),
        backdrop_path=details.get("backdrop_path"),
        tmdb_vote_average=(
            float(details["vote_average"])
            if details.get("vote_average") is not None
            else None
        ),
        tmdb_vote_count=(
            int(details["vote_count"]) if details.get("vote_count") is not None else None
        ),
        imdb_rating=imdb_info[0] if imdb_info else None,
        imdb_votes=imdb_info[1] if imdb_info else None,
        next_episode_air_date=next_air,
        tmdb_url=f"https://www.themoviedb.org/tv/{tmdb_id}",
        imdb_url=f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None,
        trailer_url=extract_youtube_trailer_url(details),
        seasons=seasons,
        cast=cast_items,
        creators=creators,
        similar=similar_cards,
    )


_SELF_ROLES = {"self", "himself", "herself", "themselves", "archive footage", "guest"}


async def get_person_detail(
    session: AsyncSession,
    person_id: int,
    *,
    user_id: uuid.UUID | None = None,
    tmdb_client: TmdbApiClient | None = None,
) -> PersonDetailResponse | None:
    """Return actor/person biography, info, and non-anime movie/TV credits."""
    if person_id <= 0:
        return None

    client = tmdb_client or get_tmdb_client()
    try:
        details = await client.fetch_person_details(person_id)
    except TmdbNotFoundError:
        return None
    if not isinstance(details, dict) or not details.get("name"):
        return None

    ext_ids = details.get("external_ids") or {}
    imdb_id = _clean_imdb_id(ext_ids.get("imdb_id") or details.get("imdb_id"))

    movie_overrides = await get_overrides_map(session, "movie")
    tv_overrides = await get_overrides_map(session, "tv")

    combined = details.get("combined_credits") or {}
    raw_cast = combined.get("cast") if isinstance(combined, dict) else []
    if not isinstance(raw_cast, list):
        raw_cast = []

    dedup_credits: dict[tuple[Literal["movie", "tv"], int], dict[str, Any]] = {}
    for entry in raw_cast:
        if not isinstance(entry, dict):
            continue
        if bool(entry.get("adult")):
            continue
        media_type = str(entry.get("media_type") or "").strip().lower()
        if media_type not in ("movie", "tv"):
            continue
        kind = cast(Literal["movie", "tv"], media_type)
        cid = entry.get("id")
        if not isinstance(cid, int) or cid <= 0:
            continue

        ov_map = movie_overrides if kind == "movie" else tv_overrides
        ov_action = ov_map.get(cid)
        if not filter_anime(entry, override_action=ov_action, has_anime_keyword=False):
            continue
        if ov_action != "force_show" and is_an_seg_2_fallback_anime(entry):
            continue

        if kind == "tv" and is_talk_show(entry):
            continue

        raw_char = str(entry.get("character") or "").strip()
        if kind == "tv" and raw_char.lower() in _SELF_ROLES:
            genre_ids = entry.get("genre_ids") or []
            if any(gid in (10763, 10764, 10767, 99) for gid in genre_ids if isinstance(gid, int)):
                continue

        key = (kind, cid)
        if key not in dedup_credits:
            dedup_credits[key] = {
                "item": entry,
                "characters": [raw_char] if raw_char else [],
                "episode_count": (
                    int(entry["episode_count"])
                    if isinstance(entry.get("episode_count"), int) and entry["episode_count"] > 0
                    else None
                ),
            }
        else:
            existing = dedup_credits[key]
            if raw_char and raw_char not in existing["characters"]:
                existing["characters"].append(raw_char)
            ep_cnt = entry.get("episode_count")
            if isinstance(ep_cnt, int) and ep_cnt > (existing["episode_count"] or 0):
                existing["episode_count"] = ep_cnt

    movie_ids = [cid for (k, cid) in dedup_credits if k == "movie"]
    tv_ids = [cid for (k, cid) in dedup_credits if k == "tv"]

    movie_ext_map = await _get_cached_tmdb_externals_map(session, "movie", movie_ids)
    tv_ext_map = await _get_cached_tmdb_externals_map(session, "tv", tv_ids)

    kept_entries: list[tuple[Literal["movie", "tv"], int, dict[str, Any], str | None]] = []
    all_imdb_ids: list[str] = []

    for (kind, cid), bundle in dedup_credits.items():
        ov_map = movie_overrides if kind == "movie" else tv_overrides
        ov_action = ov_map.get(cid)
        ext_lookup = movie_ext_map if kind == "movie" else tv_ext_map
        c_imdb_id: str | None = None
        if cid in ext_lookup:
            cached_imdb, cached_anime_kw = ext_lookup[cid]
            if cached_anime_kw and ov_action != "force_show":
                continue
            c_imdb_id = cached_imdb
            if c_imdb_id:
                all_imdb_ids.append(c_imdb_id)
        kept_entries.append((kind, cid, bundle, c_imdb_id))

    imdb_ratings_map = (
        await get_imdb_ratings_by_tconsts(session, all_imdb_ids) if all_imdb_ids else {}
    )

    unmatched_movie_items = [
        bundle["item"]
        for k, _cid, bundle, iid in kept_entries
        if k == "movie" and (not iid or iid not in imdb_ratings_map)
    ]
    unmatched_tv_items = [
        bundle["item"]
        for k, _cid, bundle, iid in kept_entries
        if k == "tv" and (not iid or iid not in imdb_ratings_map)
    ]
    movie_title_year_map = (
        await _match_imdb_ratings_by_title_and_year(session, "movie", unmatched_movie_items)
        if unmatched_movie_items
        else {}
    )
    tv_title_year_map = (
        await _match_imdb_ratings_by_title_and_year(session, "tv", unmatched_tv_items)
        if unmatched_tv_items
        else {}
    )

    movie_status_map = await _get_user_screen_library_status_map(
        session, "movie", [cid for k, cid, _, _ in kept_entries if k == "movie"], user_id
    )
    tv_status_map = await _get_user_screen_library_status_map(
        session, "tv", [cid for k, cid, _, _ in kept_entries if k == "tv"], user_id
    )

    credits_out: list[ActorCreditItem] = []
    for kind, cid, bundle, c_imdb_id in kept_entries:
        item = bundle["item"]
        title = str(item.get("title") if kind == "movie" else item.get("name") or "Untitled")
        date_str = item.get("release_date") if kind == "movie" else item.get("first_air_date")
        genre_ids = [int(g) for g in (item.get("genre_ids") or []) if isinstance(g, int)]
        imdb_info = imdb_ratings_map.get(c_imdb_id) if c_imdb_id else None
        if imdb_info is None:
            fb_lookup = movie_title_year_map if kind == "movie" else tv_title_year_map
            if cid in fb_lookup:
                fb_tconst, fb_rat, fb_vts = fb_lookup[cid]
                c_imdb_id = c_imdb_id or fb_tconst
                imdb_info = (fb_rat, fb_vts)
        lib_status = (
            movie_status_map.get(cid) if kind == "movie" else tv_status_map.get(cid)
        )
        chars = bundle["characters"]
        char_str = " / ".join(chars[:2]) if chars else None

        credits_out.append(
            ActorCreditItem(
                kind=kind,
                tmdb_id=cid,
                imdb_id=c_imdb_id,
                title=title,
                character=char_str,
                release_year=_parse_year(date_str),
                release_date=date_str or None,
                poster_path=item.get("poster_path"),
                backdrop_path=item.get("backdrop_path"),
                genres=_map_genre_names(kind, genre_ids),
                episode_count=bundle["episode_count"],
                popularity=float(item.get("popularity") or 0.0),
                tmdb_vote_average=(
                    float(item["vote_average"])
                    if item.get("vote_average") is not None
                    else None
                ),
                tmdb_vote_count=(
                    int(item["vote_count"]) if item.get("vote_count") is not None else None
                ),
                imdb_rating=imdb_info[0] if imdb_info else None,
                imdb_votes=imdb_info[1] if imdb_info else None,
                in_library=lib_status is not None,
                library_status=lib_status,
            )
        )

    credits_out.sort(
        key=lambda x: (
            1 if x.poster_path else 0,
            x.tmdb_vote_count or 0,
            x.popularity,
            x.release_year or 0,
        ),
        reverse=True,
    )

    also_known = [
        str(a).strip()
        for a in (details.get("also_known_as") or [])
        if isinstance(a, str) and a.strip()
    ]
    bio_raw = str(details.get("biography") or "").strip()

    return PersonDetailResponse(
        id=person_id,
        name=str(details["name"]),
        biography=bio_raw or None,
        birthday=details.get("birthday") or None,
        deathday=details.get("deathday") or None,
        place_of_birth=details.get("place_of_birth") or None,
        known_for_department=details.get("known_for_department") or None,
        profile_path=details.get("profile_path") or None,
        also_known_as=also_known,
        imdb_id=imdb_id,
        tmdb_url=f"https://www.themoviedb.org/person/{person_id}",
        imdb_url=f"https://www.imdb.com/name/{imdb_id}/" if imdb_id else None,
        credits=credits_out,
    )


async def get_season_detail(
    session: AsyncSession,
    tmdb_id: int,
    season_number: int,
    *,
    tmdb_client: TmdbApiClient | None = None,
) -> SeasonDetailResponse | None:
    """Return TV Season detail with episode-level TMDB and IMDb ratings & votes (T-13)."""
    show = await get_show_detail(
        session, tmdb_id, tmdb_client=tmdb_client, include_similar=False
    )
    if show is None:
        return None

    client = tmdb_client or get_tmdb_client()
    season_data = await client.fetch_season_details(tmdb_id, season_number)

    ep_imdb_map = await get_episode_imdb_ratings(session, show.imdb_id, season_number)

    episodes: list[EpisodeItem] = []
    for ep in season_data.get("episodes") or []:
        if not isinstance(ep, dict) or ep.get("episode_number") is None:
            continue
        ep_num = int(ep["episode_number"])
        imdb_ep = ep_imdb_map.get(ep_num)

        episodes.append(
            EpisodeItem(
                season_number=season_number,
                episode_number=ep_num,
                name=str(ep.get("name") or f"Episode {ep_num}"),
                air_date=ep.get("air_date"),
                runtime=ep.get("runtime"),
                overview=ep.get("overview"),
                still_path=ep.get("still_path"),
                tmdb_vote_average=(
                    float(ep["vote_average"])
                    if ep.get("vote_average") is not None
                    else None
                ),
                imdb_tconst=imdb_ep[0] if imdb_ep else None,
                imdb_rating=imdb_ep[1] if imdb_ep else None,
                imdb_votes=imdb_ep[2] if imdb_ep else None,
            )
        )

    return SeasonDetailResponse(
        media_id=show.media_id,
        tmdb_id=tmdb_id,
        show_name=show.name,
        imdb_id=show.imdb_id,
        season_number=season_number,
        name=str(season_data.get("name") or f"Season {season_number}"),
        air_date=season_data.get("air_date"),
        poster_path=season_data.get("poster_path"),
        backdrop_path=show.backdrop_path,
        overview=season_data.get("overview"),
        episodes=episodes,
    )


async def is_screen_media_stored(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    media_id: uuid.UUID,
) -> bool:
    """Return True if the Movie or Show row is already stored in Postgres."""
    if kind == "movie":
        stmt = select(Movie.media_id).where(Movie.media_id == media_id)
    else:
        stmt = select(Show.media_id).where(Show.media_id == media_id)
    return (await session.execute(stmt)).scalar_one_or_none() is not None


async def get_screen_summaries_by_media_ids(
    session: AsyncSession,
    media_ids: list[uuid.UUID],
) -> dict[uuid.UUID, dict[str, Any]]:
    """Return stored Movie/Show metadata and episode lists keyed by media_id."""
    if not media_ids:
        return {}

    out: dict[uuid.UUID, dict[str, Any]] = {}
    movies = (
        await session.execute(select(Movie).where(Movie.media_id.in_(media_ids)))
    ).scalars().all()
    for m in movies:
        out[m.media_id] = {
            "tmdb_id": m.tmdb_id,
            "title": m.title,
            "release_year": m.release_date.year if m.release_date else None,
            "poster_path": m.poster_path,
            "total_episodes": None,
            "episodes": [],
        }

    shows = (
        await session.execute(select(Show).where(Show.media_id.in_(media_ids)))
    ).scalars().all()
    show_ids = [s.media_id for s in shows]
    episodes_by_show: dict[uuid.UUID, list[tuple[int, int]]] = {sid: [] for sid in show_ids}
    if show_ids:
        ep_rows = (
            await session.execute(
                select(Episode.show_media_id, Episode.season_number, Episode.episode_number)
                .where(Episode.show_media_id.in_(show_ids), Episode.season_number > 0)
                .order_by(Episode.season_number.asc(), Episode.episode_number.asc())
            )
        ).all()
        for sid, s_num, e_num in ep_rows:
            episodes_by_show.setdefault(sid, []).append((int(s_num), int(e_num)))

    for s in shows:
        ep_list = episodes_by_show.get(s.media_id, [])
        out[s.media_id] = {
            "tmdb_id": s.tmdb_id,
            "title": s.name,
            "release_year": s.first_air_date.year if s.first_air_date else None,
            "poster_path": s.poster_path,
            "total_episodes": len(ep_list) if ep_list else None,
            "episodes": ep_list,
        }

    return out


async def find_tmdb_by_external_id(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    *,
    imdb_id: str | None = None,
    tvdb_id: int | None = None,
    tmdb_client: TmdbApiClient | None = None,
) -> int | None:
    """Resolve a TMDB ID of matching kind via local cache or TMDB /find (INGESTION §3 & §5)."""
    if imdb_id:
        clean_imdb = imdb_id.strip()
        if kind == "movie":
            local_tid = (
                await session.execute(
                    select(Movie.tmdb_id).where(Movie.imdb_id == clean_imdb).limit(1)
                )
            ).scalar_one_or_none()
        else:
            local_tid = (
                await session.execute(
                    select(Show.tmdb_id).where(Show.imdb_id == clean_imdb).limit(1)
                )
            ).scalar_one_or_none()
        if local_tid is not None:
            return int(local_tid)

        ext_tid = (
            await session.execute(
                select(TmdbExternal.tmdb_id)
                .where(TmdbExternal.kind == kind, TmdbExternal.imdb_id == clean_imdb)
                .limit(1)
            )
        ).scalar_one_or_none()
        if ext_tid is not None:
            return int(ext_tid)

    if tvdb_id is not None and kind == "tv":
        local_tvdb_tid = (
            await session.execute(
                select(Show.tmdb_id).where(Show.tvdb_id == tvdb_id).limit(1)
            )
        ).scalar_one_or_none()
        if local_tvdb_tid is not None:
            return int(local_tvdb_tid)

    client = tmdb_client or get_tmdb_client()
    result_key = "movie_results" if kind == "movie" else "tv_results"

    if imdb_id:
        find_data = await client.find_by_external_id(
            imdb_id.strip(), external_source="imdb_id"
        )
        matches = find_data.get(result_key) or []
        if matches and isinstance(matches[0], dict) and isinstance(matches[0].get("id"), int):
            return int(matches[0]["id"])

    if tvdb_id is not None and kind == "tv":
        find_data = await client.find_by_external_id(
            tvdb_id, external_source="tvdb_id"
        )
        matches = find_data.get("tv_results") or []
        if matches and isinstance(matches[0], dict) and isinstance(matches[0].get("id"), int):
            return int(matches[0]["id"])

    return None


async def get_stored_aired_episode_positions(
    session: AsyncSession,
    show_media_id: uuid.UUID,
    *,
    as_of: date | None = None,
) -> set[tuple[int, int]]:
    """Return {(season_number, episode_number)} for aired regular episodes of a stored TV show."""
    cutoff = as_of or datetime.now(UTC).date()
    rows = (
        await session.execute(
            select(Episode.season_number, Episode.episode_number, Episode.air_date).where(
                Episode.show_media_id == show_media_id,
                Episode.season_number > 0,
            )
        )
    ).all()
    aired: set[tuple[int, int]] = set()
    for s_num, e_num, air_dt in rows:
        if air_dt is None or air_dt <= cutoff:
            aired.add((int(s_num), int(e_num)))
    return aired


async def get_tmdb_show_seasons_for_comparison(
    session: AsyncSession,
    tmdb_id: int,
    *,
    tmdb_client: TmdbApiClient | None = None,
) -> dict[str, Any] | None:
    """Fetch read-only TMDB show, season, and episode metadata for AniBridge comparison.

    Does not apply anime exclusion (AN-SEG-1) and does not persist rows to `shows`.
    Enriches show, season, and episode ratings from TMDB and local IMDb tables.
    """
    client = tmdb_client or get_tmdb_client()
    raw_show: dict[str, Any] | None = None
    try:
        try:
            raw_show = await client.get_tv_details(
                tmdb_id,
                append_to_response="external_ids,videos",
            )
        except TypeError:
            raw_show = await client.get_tv_details(tmdb_id)
    except Exception as exc:
        logger.warning(
            "TMDB TV comparison lookup failed for tmdb_id=%d: %s",
            tmdb_id,
            exc,
        )
        raw_show = None

    stored_show = (
        await session.execute(select(Show).where(Show.tmdb_id == tmdb_id))
    ).scalar_one_or_none()

    if not isinstance(raw_show, dict) and stored_show is None:
        return None

    # 1. Extract show-level fields & external_ids
    if isinstance(raw_show, dict):
        name = str(
            raw_show.get("name")
            or (stored_show.name if stored_show else f"TMDB #{tmdb_id}")
        )
        poster_path = (
            str(raw_show["poster_path"])
            if isinstance(raw_show.get("poster_path"), str)
            else (stored_show.poster_path if stored_show else None)
        )
        backdrop_path = (
            str(raw_show["backdrop_path"])
            if isinstance(raw_show.get("backdrop_path"), str)
            else (stored_show.backdrop_path if stored_show else None)
        )
        first_air_date = (
            str(raw_show["first_air_date"])
            if raw_show.get("first_air_date")
            else (
                stored_show.first_air_date.isoformat()
                if stored_show and stored_show.first_air_date
                else None
            )
        )
        raw_vote_avg = raw_show.get("vote_average")
        tmdb_vote_average: float | None = (
            round(float(raw_vote_avg), 1)
            if isinstance(raw_vote_avg, (int, float, Decimal)) and float(raw_vote_avg) > 0
            else (
                round(float(stored_show.vote_average), 1)
                if stored_show and stored_show.vote_average is not None
                else None
            )
        )
        raw_vote_cnt = raw_show.get("vote_count")
        tmdb_vote_count: int | None = (
            int(raw_vote_cnt)
            if isinstance(raw_vote_cnt, int) and raw_vote_cnt >= 0
            else (stored_show.vote_count if stored_show else None)
        )
        ext_ids_raw = raw_show.get("external_ids")
        ext_ids: dict[str, Any] = (
            cast(dict[str, Any], ext_ids_raw)
            if isinstance(ext_ids_raw, dict)
            else {}
        )
        raw_imdb_id = ext_ids.get("imdb_id") or raw_show.get("imdb_id")
        imdb_id: str | None = (
            str(raw_imdb_id).strip()
            if isinstance(raw_imdb_id, str) and str(raw_imdb_id).strip()
            else (stored_show.imdb_id if stored_show else None)
        )
    else:
        assert stored_show is not None
        name = stored_show.name
        poster_path = stored_show.poster_path
        backdrop_path = stored_show.backdrop_path
        first_air_date = (
            stored_show.first_air_date.isoformat()
            if stored_show.first_air_date
            else None
        )
        tmdb_vote_average = (
            round(float(stored_show.vote_average), 1)
            if stored_show.vote_average is not None
            else None
        )
        tmdb_vote_count = stored_show.vote_count
        imdb_id = stored_show.imdb_id

    if not imdb_id:
        ext_row = (
            await session.execute(
                select(TmdbExternal.imdb_id).where(
                    TmdbExternal.kind == "tv",
                    TmdbExternal.tmdb_id == tmdb_id,
                )
            )
        ).scalar_one_or_none()
        if ext_row:
            imdb_id = str(ext_row)

    # 2. Show-level IMDb rating & single batch join for all episode IMDb ratings
    show_imdb_rating: float | None = None
    show_imdb_votes: int | None = None
    episode_imdb_map: dict[tuple[int, int], tuple[float, int]] = {}
    season_imdb_scores: dict[int, list[float]] = {}

    if imdb_id:
        show_imdb_row = (
            await session.execute(
                select(ImdbRating.rating, ImdbRating.votes).where(
                    ImdbRating.tconst == imdb_id
                )
            )
        ).first()
        if show_imdb_row is not None:
            show_imdb_rating = round(float(show_imdb_row[0]), 1)
            show_imdb_votes = int(show_imdb_row[1])

        ep_imdb_rows = (
            await session.execute(
                select(
                    ImdbEpisode.season,
                    ImdbEpisode.episode,
                    ImdbRating.rating,
                    ImdbRating.votes,
                )
                .join(ImdbRating, ImdbRating.tconst == ImdbEpisode.tconst)
                .where(
                    ImdbEpisode.parent_tconst == imdb_id,
                    ImdbRating.votes >= 100,
                )
            )
        ).all()
        for s_no, ep_no, ep_rating, ep_votes in ep_imdb_rows:
            s_int = int(s_no)
            e_int = int(ep_no)
            r_float = round(float(ep_rating), 1)
            v_int = int(ep_votes)
            episode_imdb_map[(s_int, e_int)] = (r_float, v_int)
            season_imdb_scores.setdefault(s_int, []).append(r_float)

    # 3. Fetch seasons & attach season/episode ratings
    raw_seasons_val = raw_show.get("seasons") if isinstance(raw_show, dict) else None
    raw_seasons: list[Any] = (
        raw_seasons_val
        if isinstance(raw_seasons_val, list)
        else []
    )

    seasons_out: list[dict[str, Any]] = []
    for s_summary in raw_seasons:
        if not isinstance(s_summary, dict) or s_summary.get("season_number") is None:
            continue
        s_num = int(s_summary["season_number"])
        if s_num < 0:
            continue

        s_name = str(
            s_summary.get("name")
            or (f"Season {s_num}" if s_num > 0 else "Specials")
        )
        s_air_date = (
            str(s_summary["air_date"]) if s_summary.get("air_date") else None
        )
        s_ep_count = int(s_summary.get("episode_count") or 0)
        s_poster = (
            str(s_summary["poster_path"])
            if isinstance(s_summary.get("poster_path"), str)
            else None
        )
        raw_s_vote = s_summary.get("vote_average")
        season_tmdb_vote_avg: float | None = (
            round(float(raw_s_vote), 1)
            if isinstance(raw_s_vote, (int, float, Decimal)) and float(raw_s_vote) > 0
            else None
        )

        # Fetch season episode list from TMDB client if available
        s_detail: dict[str, Any] | None = None
        if hasattr(client, "get_tv_season_details"):
            try:
                s_detail = await client.get_tv_season_details(tmdb_id, s_num)
            except Exception:
                s_detail = None

        raw_eps: list[Any] = []
        if isinstance(s_detail, dict) and isinstance(s_detail.get("episodes"), list):
            raw_eps = cast(list[Any], s_detail["episodes"])
        elif isinstance(s_summary.get("episodes"), list):
            raw_eps = cast(list[Any], s_summary["episodes"])

        episodes_out: list[dict[str, Any]] = []
        ep_tmdb_votes: list[float] = []
        for ep_obj in raw_eps:
            if not isinstance(ep_obj, dict) or ep_obj.get("episode_number") is None:
                continue
            ep_num = int(ep_obj["episode_number"])
            if ep_num < 1:
                continue
            raw_ep_vote = ep_obj.get("vote_average")
            ep_vote_avg: float | None = (
                round(float(raw_ep_vote), 1)
                if isinstance(raw_ep_vote, (int, float, Decimal)) and float(raw_ep_vote) > 0
                else None
            )
            if ep_vote_avg is not None:
                ep_tmdb_votes.append(ep_vote_avg)

            imdb_ep_pair = episode_imdb_map.get((s_num, ep_num))
            ep_imdb_rating = imdb_ep_pair[0] if imdb_ep_pair else None
            ep_imdb_votes = imdb_ep_pair[1] if imdb_ep_pair else None

            episodes_out.append(
                {
                    "episode_number": ep_num,
                    "name": str(ep_obj.get("name") or f"Episode {ep_num}"),
                    "overview": (
                        str(ep_obj["overview"])
                        if isinstance(ep_obj.get("overview"), str) and ep_obj["overview"].strip()
                        else None
                    ),
                    "air_date": (
                        str(ep_obj["air_date"]) if ep_obj.get("air_date") else None
                    ),
                    "runtime": (
                        int(ep_obj["runtime"])
                        if isinstance(ep_obj.get("runtime"), int) and ep_obj["runtime"] > 0
                        else None
                    ),
                    "still_path": (
                        str(ep_obj["still_path"])
                        if isinstance(ep_obj.get("still_path"), str)
                        else None
                    ),
                    "vote_average": ep_vote_avg,
                    "tmdb_vote_average": ep_vote_avg,
                    "imdb_rating": ep_imdb_rating,
                    "imdb_votes": ep_imdb_votes,
                }
            )

        if season_tmdb_vote_avg is None and ep_tmdb_votes:
            season_tmdb_vote_avg = round(sum(ep_tmdb_votes) / len(ep_tmdb_votes), 1)

        s_imdb_list = season_imdb_scores.get(s_num, [])
        season_imdb_rating: float | None = (
            round(sum(s_imdb_list) / len(s_imdb_list), 1) if s_imdb_list else None
        )

        seasons_out.append(
            {
                "season_number": s_num,
                "name": s_name,
                "air_date": s_air_date,
                "episode_count": max(s_ep_count, len(episodes_out)),
                "poster_path": s_poster,
                "tmdb_vote_average": season_tmdb_vote_avg,
                "imdb_rating": season_imdb_rating,
                "episodes": episodes_out,
            }
        )

    seasons_out.sort(key=lambda s: int(s["season_number"]))

    return {
        "tmdb_id": tmdb_id,
        "name": name,
        "poster_path": poster_path,
        "backdrop_path": backdrop_path,
        "first_air_date": first_air_date,
        "trailer_url": (
            extract_youtube_trailer_url(raw_show) if isinstance(raw_show, dict) else None
        ),
        "tmdb_url": f"https://www.themoviedb.org/tv/{tmdb_id}",
        "tmdb_vote_average": tmdb_vote_average,
        "tmdb_vote_count": tmdb_vote_count,
        "imdb_id": imdb_id,
        "imdb_rating": show_imdb_rating,
        "imdb_votes": show_imdb_votes,
        "imdb_url": f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None,
        "seasons": seasons_out,
    }

