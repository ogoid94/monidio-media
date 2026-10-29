"""Anime segregation, keyword extraction, and TMDB external ID caching rules (AN-SEG-1..4)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.screen.client import TmdbApiClient, get_tmdb_client
from app.screen.models import (
    ImdbTmdbMap,
    Movie,
    Show,
    TmdbExternal,
    TmdbOverride,
)

logger = logging.getLogger(__name__)

ANIME_KEYWORD_ID = 210024
DURING_CREDITS_KEYWORD_ID = 179431
AFTER_CREDITS_KEYWORD_ID = 179430
ANIMATION_GENRE_ID = 16
TALK_SHOW_GENRE_ID = 10767
TMDB_EXTERNAL_TTL_DAYS = 30

TMDB_TO_IMDB_GENRE_MAP: dict[str, list[str]] = {
    "Action & Adventure": ["Action", "Adventure"],
    "Sci-Fi & Fantasy": ["Sci-Fi", "Fantasy"],
    "Science Fiction": ["Sci-Fi"],
    "War & Politics": ["War"],
    "Reality": ["Reality-TV"],
    "Talk": ["Talk-Show"],
}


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


def map_tmdb_genre_to_imdb(g: str) -> list[str]:
    """Map composite or differently-named TMDB genres to atomic IMDb genres."""
    clean = g.strip()
    return TMDB_TO_IMDB_GENRE_MAP.get(clean, [clean])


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


async def get_overrides_map(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
) -> dict[int, str]:
    """Return {tmdb_id: action} for the given section kind."""
    stmt = select(TmdbOverride).where(TmdbOverride.kind == kind)
    res = await session.execute(stmt)
    rows = res.scalars().all()
    return {row.tmdb_id: row.action for row in rows if row.kind == kind}


async def upsert_tmdb_external(
    session: AsyncSession,
    *,
    kind: Literal["movie", "tv"],
    tmdb_id: int,
    imdb_id: str | None,
    has_anime_keyword: bool,
) -> TmdbExternal:
    """Upsert a single tmdb_external mapping record."""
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
        await session.flush()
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
        await session.flush()
        return existing

    obj = TmdbExternal(
        kind=kind,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        has_anime_keyword=has_anime_keyword,
        checked_at=now,
    )
    session.add(obj)
    await session.flush()
    return obj


async def batch_upsert_tmdb_externals(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    items: list[tuple[int, str | None, bool]],
) -> None:
    """Batch-upsert newly resolved external IDs and flush changes."""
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
        await session.flush()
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
        await session.flush()


def clean_imdb_id(val: Any) -> str | None:
    """Validate and clean raw IMDb identifier."""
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
    imdb_id = clean_imdb_id(ext_ids.get("imdb_id") or details.get("imdb_id"))

    _, has_anime_kw = extract_keywords_from_details(details)
    await upsert_tmdb_external(
        session,
        kind=kind,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        has_anime_keyword=has_anime_kw,
    )
    return imdb_id, has_anime_kw


async def get_cached_tmdb_externals_map(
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


# Backwards compatibility aliases
_upsert_tmdb_external = upsert_tmdb_external
_batch_upsert_tmdb_externals = batch_upsert_tmdb_externals
_clean_imdb_id = clean_imdb_id
_get_cached_tmdb_externals_map = get_cached_tmdb_externals_map
