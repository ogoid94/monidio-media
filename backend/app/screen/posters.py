"""IMDb poster resolution and TMDB mapping cache (M5/R36/D-10)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.anibridge import get_anibridge_mapped_show_ids
from app.screen.client import (
    TmdbApiClient,
    get_tmdb_client,
)
from app.screen.models import (
    ImdbTitle,
    ImdbTmdbMap,
    Movie,
    Show,
    TmdbExternal,
)
from app.screen.schemas import (
    ImdbPosterItem,
    ImdbSectionLiteral,
)
from app.screen.segregation import (
    batch_upsert_tmdb_externals,
    clean_imdb_id,
    extract_keywords_from_details,
    get_overrides_map,
    is_an_seg_2_fallback_anime,
)

logger = logging.getLogger(__name__)

NEGATIVE_CACHE_TTL_DAYS = 30
MAX_POSTER_BATCH = 50
FIND_CONCURRENCY_LIMIT = 8


def is_map_entry_fresh(entry: ImdbTmdbMap, now: datetime) -> bool:
    """Positive matches are kept once tmdb_vote_average is populated; negatives expire in 30d."""
    if entry.tmdb_id is not None:
        return entry.tmdb_vote_average is not None
    checked = entry.checked_at
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=UTC)
    return (now - checked) < timedelta(days=NEGATIVE_CACHE_TTL_DAYS)


_is_map_entry_fresh = is_map_entry_fresh


async def upsert_imdb_tmdb_map(
    session: AsyncSession,
    *,
    tconst: str,
    tmdb_id: int | None,
    tmdb_kind: ImdbSectionLiteral | None,
    poster_path: str | None,
    is_anime: bool,
    tmdb_vote_average: float | None = None,
    now: datetime,
) -> ImdbPosterItem:
    """Upsert an IMDb-TMDB mapping entry."""
    bind = session.get_bind()
    dialect = getattr(bind.dialect, "name", "") if bind is not None else ""
    vote_dec = (
        Decimal(str(round(tmdb_vote_average, 2)))
        if tmdb_vote_average is not None
        else None
    )

    if dialect == "postgresql":
        stmt = pg_insert(ImdbTmdbMap).values(
            tconst=tconst,
            tmdb_id=tmdb_id,
            tmdb_kind=tmdb_kind,
            poster_path=poster_path,
            is_anime=is_anime,
            tmdb_vote_average=vote_dec,
            checked_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[ImdbTmdbMap.tconst],
            set_={
                "tmdb_id": stmt.excluded.tmdb_id,
                "tmdb_kind": stmt.excluded.tmdb_kind,
                "poster_path": stmt.excluded.poster_path,
                "is_anime": stmt.excluded.is_anime,
                "tmdb_vote_average": sa.func.coalesce(
                    stmt.excluded.tmdb_vote_average, ImdbTmdbMap.tmdb_vote_average
                ),
                "checked_at": stmt.excluded.checked_at,
            },
        )
        await session.execute(stmt)
    else:
        existing = (
            await session.execute(
                select(ImdbTmdbMap).where(ImdbTmdbMap.tconst == tconst)
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                ImdbTmdbMap(
                    tconst=tconst,
                    tmdb_id=tmdb_id,
                    tmdb_kind=tmdb_kind,
                    poster_path=poster_path,
                    is_anime=is_anime,
                    tmdb_vote_average=vote_dec,
                    checked_at=now,
                )
            )
        else:
            existing.tmdb_id = tmdb_id
            existing.tmdb_kind = tmdb_kind
            existing.poster_path = poster_path
            existing.is_anime = is_anime
            if vote_dec is not None or existing.tmdb_vote_average is None:
                existing.tmdb_vote_average = vote_dec
            existing.checked_at = now
    await session.flush()

    return ImdbPosterItem(
        tconst=tconst,
        tmdb_id=tmdb_id,
        tmdb_kind=tmdb_kind,
        poster_path=poster_path,
        is_anime=is_anime,
        tmdb_vote_average=tmdb_vote_average,
    )


async def resolve_imdb_posters_with_status(
    session: AsyncSession,
    tconsts: Sequence[str],
    *,
    section: ImdbSectionLiteral | None = None,
    tmdb_client: TmdbApiClient | None = None,
    now: datetime | None = None,
) -> tuple[dict[str, ImdbPosterItem], set[str]]:
    """Resolve posters for up to 50 IMDb tconsts and report transient /find failures."""
    clean_ids = list(dict.fromkeys(tc.strip() for tc in tconsts if tc and tc.strip()))[
        :MAX_POSTER_BATCH
    ]
    if not clean_ids:
        return {}, set()

    current_time = now or datetime.now(UTC)

    # Determine section per tconst from imdb_titles when not explicitly provided
    section_by_tconst: dict[str, ImdbSectionLiteral] = {}
    if section is not None:
        for tc in clean_ids:
            section_by_tconst[tc] = section
    else:
        title_rows = (
            await session.execute(
                select(ImdbTitle.tconst, ImdbTitle.section).where(
                    ImdbTitle.tconst.in_(clean_ids)
                )
            )
        ).all()
        for tc, sec in title_rows:
            if sec == "movie":
                section_by_tconst[str(tc)] = "movie"
            elif sec == "tv":
                section_by_tconst[str(tc)] = "tv"

    existing_rows = (
        await session.execute(
            select(ImdbTmdbMap).where(ImdbTmdbMap.tconst.in_(clean_ids))
        )
    ).scalars().all()
    existing_map = {r.tconst: r for r in existing_rows}

    cached_tmdb_ids = [r.tmdb_id for r in existing_rows if r.tmdb_id is not None]
    stored_scores: dict[int, float] = {}
    if cached_tmdb_ids:
        try:
            m_res = (
                await session.execute(
                    select(Movie.tmdb_id, Movie.vote_average).where(
                        Movie.tmdb_id.in_(cached_tmdb_ids),
                        Movie.vote_average.is_not(None),
                    )
                )
            ).all()
            for tid, vavg in m_res:
                if tid is not None and vavg is not None:
                    stored_scores[int(tid)] = float(vavg)
            s_res = (
                await session.execute(
                    select(Show.tmdb_id, Show.vote_average).where(
                        Show.tmdb_id.in_(cached_tmdb_ids),
                        Show.vote_average.is_not(None),
                    )
                )
            ).all()
            for tid, vavg in s_res:
                if tid is not None and vavg is not None:
                    stored_scores[int(tid)] = float(vavg)
        except Exception as exc:
            logger.debug("Failed querying stored scores for cached imdb posters: %s", exc)

    movie_overrides = await get_overrides_map(session, "movie")
    tv_overrides = await get_overrides_map(session, "tv")

    cached_tv_ids = [
        cached.tmdb_id
        for tc in clean_ids
        if (cached := existing_map.get(tc)) is not None
        and is_map_entry_fresh(cached, current_time)
        and cached.tmdb_id is not None
        and section_by_tconst.get(tc, section or "movie") == "tv"
        and cached.tmdb_kind == "tv"
    ]
    cached_ab_ids: set[int] = (
        await get_anibridge_mapped_show_ids(session, list(dict.fromkeys(cached_tv_ids)))
        if cached_tv_ids
        else set()
    )

    out: dict[str, ImdbPosterItem] = {}
    to_fetch: list[tuple[str, ImdbSectionLiteral]] = []
    has_writes = False

    for tc in clean_ids:
        sec = section_by_tconst.get(tc, section or "movie")
        cached = existing_map.get(tc)
        if cached is not None and is_map_entry_fresh(cached, current_time):
            if cached.tmdb_id is not None and cached.tmdb_kind != sec:
                out[tc] = ImdbPosterItem(tconst=tc)
            else:
                ov_map = tv_overrides if sec == "tv" else movie_overrides
                ov_action = ov_map.get(cached.tmdb_id) if cached.tmdb_id is not None else None
                if ov_action == "force_show":
                    effective_is_anime = False
                elif ov_action == "force_hide":
                    effective_is_anime = True
                else:
                    is_ab = bool(
                        sec == "tv"
                        and cached.tmdb_id is not None
                        and cached.tmdb_id in cached_ab_ids
                    )
                    effective_is_anime = bool(cached.is_anime or is_ab)
                    if is_ab and not cached.is_anime:
                        cached.is_anime = True
                        has_writes = True
                out[tc] = ImdbPosterItem(
                    tconst=cached.tconst,
                    tmdb_id=cached.tmdb_id,
                    tmdb_kind=cached.tmdb_kind,
                    poster_path=cached.poster_path,
                    is_anime=effective_is_anime,
                    tmdb_vote_average=(
                        float(cached.tmdb_vote_average)
                        if cached.tmdb_vote_average is not None
                        else stored_scores.get(cached.tmdb_id) if cached.tmdb_id else None
                    ),
                )
        else:
            to_fetch.append((tc, sec))

    if not to_fetch:
        if has_writes:
            await session.commit()
        return out, set()

    client = tmdb_client or get_tmdb_client()
    sem = asyncio.Semaphore(FIND_CONCURRENCY_LIMIT)

    async def _fetch_find(tc: str) -> tuple[str, dict[str, Any] | None, bool]:
        async with sem:
            try:
                data = await client.find_by_external_id(tc, external_source="imdb_id")
                return tc, data, False
            except Exception as exc:
                logger.warning("TMDB /find error for %s: %s", tc, exc)
                return tc, None, True

    find_raw = await asyncio.gather(*(_fetch_find(tc) for tc, _ in to_fetch))
    find_results: dict[str, dict[str, Any] | None] = {}
    failed_tconsts: set[str] = set()
    for tc, data, failed in find_raw:
        find_results[tc] = data
        if failed:
            failed_tconsts.add(tc)

    valid_candidates: list[tuple[str, ImdbSectionLiteral, dict[str, Any], int]] = []
    for tc, sec in to_fetch:
        find_data = find_results.get(tc)
        if find_data is None:
            out[tc] = ImdbPosterItem(tconst=tc)
            continue

        results_key = "movie_results" if sec == "movie" else "tv_results"
        candidates = find_data.get(results_key)
        if not isinstance(candidates, list) or not candidates:
            out[tc] = await upsert_imdb_tmdb_map(
                session,
                tconst=tc,
                tmdb_id=None,
                tmdb_kind=None,
                poster_path=None,
                is_anime=False,
                now=current_time,
            )
            has_writes = True
            continue

        first = candidates[0]
        if not isinstance(first, dict) or not isinstance(first.get("id"), int):
            out[tc] = await upsert_imdb_tmdb_map(
                session,
                tconst=tc,
                tmdb_id=None,
                tmdb_kind=None,
                poster_path=None,
                is_anime=False,
                now=current_time,
            )
            has_writes = True
            continue

        valid_candidates.append((tc, sec, first, int(first["id"])))

    candidate_tmdb_ids = list(dict.fromkeys(tmdb_id for _, _, _, tmdb_id in valid_candidates))
    tv_tmdb_ids = list(
        dict.fromkeys(tmdb_id for _, sec, _, tmdb_id in valid_candidates if sec == "tv")
    )

    ab_mapped_ids: set[int] = set()
    if tv_tmdb_ids:
        ab_mapped_ids = await get_anibridge_mapped_show_ids(session, tv_tmdb_ids)

    cached_externals: dict[tuple[str, int], tuple[str | None, bool]] = {}
    if candidate_tmdb_ids:
        ext_rows = (
            await session.execute(
                select(TmdbExternal).where(
                    TmdbExternal.tmdb_id.in_(candidate_tmdb_ids)
                )
            )
        ).scalars().all()
        cutoff = current_time - timedelta(days=NEGATIVE_CACHE_TTL_DAYS)
        for r in ext_rows:
            checked_ts = r.checked_at if r.checked_at.tzinfo else r.checked_at.replace(tzinfo=UTC)
            if checked_ts >= cutoff and r.has_anime_keyword is not None:
                cached_externals[(r.kind, r.tmdb_id)] = (r.imdb_id, bool(r.has_anime_keyword))

    # Determine which candidates need concurrent TMDB external/keyword checks
    need_ext: dict[tuple[ImdbSectionLiteral, int], None] = {}
    for _, sec, first, tmdb_id in valid_candidates:
        ov_action = tv_overrides.get(tmdb_id) if sec == "tv" else movie_overrides.get(tmdb_id)
        if ov_action in ("force_show", "force_hide"):
            continue
        if is_an_seg_2_fallback_anime(first):
            continue
        if sec == "tv" and tmdb_id in ab_mapped_ids:
            continue
        if (sec, tmdb_id) in cached_externals:
            continue
        need_ext[(sec, tmdb_id)] = None

    fetched_externals: dict[tuple[ImdbSectionLiteral, int], tuple[str | None, bool]] = {}
    if need_ext:
        async def _fetch_ext(
            sec: ImdbSectionLiteral,
            tid: int,
        ) -> tuple[ImdbSectionLiteral, int, str | None, bool] | None:
            async with sem:
                try:
                    details = await client.fetch_details(
                        sec,
                        tid,
                        append_to_response="external_ids,keywords",
                    )
                    ext_ids = details.get("external_ids") or {}
                    ext_imdb_id = clean_imdb_id(
                        ext_ids.get("imdb_id") or details.get("imdb_id")
                    )
                    _, has_anime_kw = extract_keywords_from_details(details)
                    return sec, tid, ext_imdb_id, has_anime_kw
                except Exception as exc:
                    logger.debug("Failed checking external anime keywords for %s: %s", tid, exc)
                    return None

        ext_results = await asyncio.gather(
            *(_fetch_ext(sec, tid) for sec, tid in need_ext)
        )
        newly_resolved_by_kind: dict[ImdbSectionLiteral, list[tuple[int, str | None, bool]]] = {
            "movie": [],
            "tv": [],
        }
        for ext_res in ext_results:
            if ext_res is None:
                continue
            r_sec, r_tid, r_imdb, r_has_kw = ext_res
            fetched_externals[(r_sec, r_tid)] = (r_imdb, r_has_kw)
            newly_resolved_by_kind[r_sec].append((r_tid, r_imdb, r_has_kw))

        for kind_key, items_to_upsert in newly_resolved_by_kind.items():
            if items_to_upsert:
                await batch_upsert_tmdb_externals(session, kind_key, items_to_upsert)
                has_writes = True

    for tc, sec, first, tmdb_id in valid_candidates:
        poster_path = (
            str(first["poster_path"])
            if isinstance(first.get("poster_path"), str)
            else None
        )
        vote_avg = (
            float(first["vote_average"])
            if first.get("vote_average") is not None
            else stored_scores.get(tmdb_id)
        )

        ov_action = tv_overrides.get(tmdb_id) if sec == "tv" else movie_overrides.get(tmdb_id)
        if ov_action == "force_show":
            is_anime = False
        elif (
            ov_action == "force_hide"
            or is_an_seg_2_fallback_anime(first)
            or (sec == "tv" and tmdb_id in ab_mapped_ids)
        ):
            is_anime = True
        else:
            has_anime_kw = False
            if (sec, tmdb_id) in cached_externals:
                _, has_anime_kw = cached_externals[(sec, tmdb_id)]
            elif (sec, tmdb_id) in fetched_externals:
                _, has_anime_kw = fetched_externals[(sec, tmdb_id)]
            is_anime = bool(has_anime_kw)

        upserted = await upsert_imdb_tmdb_map(
            session,
            tconst=tc,
            tmdb_id=tmdb_id,
            tmdb_kind=sec,
            poster_path=poster_path,
            is_anime=is_anime,
            tmdb_vote_average=vote_avg,
            now=current_time,
        )
        out[tc] = upserted
        has_writes = True

    if has_writes:
        await session.commit()
    return out, failed_tconsts


async def resolve_imdb_posters(
    session: AsyncSession,
    tconsts: Sequence[str],
    *,
    section: ImdbSectionLiteral | None = None,
    tmdb_client: TmdbApiClient | None = None,
    now: datetime | None = None,
) -> dict[str, ImdbPosterItem]:
    """Resolve posters for up to 50 visible IMDb tconsts (ARCHITECTURE §6, D-10)."""
    posters, _ = await resolve_imdb_posters_with_status(
        session,
        tconsts,
        section=section,
        tmdb_client=tmdb_client,
        now=now,
    )
    return posters


# Aliases for backwards compatibility
_is_map_entry_fresh = is_map_entry_fresh
_upsert_imdb_tmdb_map = upsert_imdb_tmdb_map
