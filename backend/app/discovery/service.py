"""Discovery service: IMDb Discover (M5)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Media
from app.discovery.schemas import (
    MOVIE_IMDB_TYPES,
    TV_IMDB_TYPES,
    ImdbDiscoverCardItem,
    ImdbDiscoverPageResponse,
    ImdbPosterItem,
    ImdbSectionLiteral,
    ImdbSortField,
    SortDirection,
)
from app.screen.client import (
    TmdbApiClient,
    TmdbApiError,
    get_tmdb_client,
)
from app.screen.models import (
    ImdbTitle,
    ImdbTmdbMap,
    Movie,
    Show,
)
from app.screen.service import (
    ensure_stored,
    get_anibridge_mapped_show_ids,
    is_an_seg_2_fallback_anime,
    resolve_tmdb_external,
)
from app.tracking.models import LibraryEntry
from app.tracking.schemas import (
    LibraryEntryResponse,
    LibraryEntryUpsertRequest,
    LibraryStatus,
)
from app.tracking.service import upsert_library_entry

logger = logging.getLogger(__name__)

NEGATIVE_CACHE_TTL_DAYS = 30
MAX_POSTER_BATCH = 50
FIND_CONCURRENCY_LIMIT = 8


class ImdbMappingError(ValueError):
    """Raised when an IMDb title cannot be added to a library (no TMDB match or is anime)."""


class ImdbUpstreamUnavailableError(Exception):
    """Raised when TMDB /find or upstream metadata is unreachable or fails transiently."""


def encode_imdb_cursor(
    sort_field: ImdbSortField,
    sort_dir: SortDirection,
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


def _coerce_cursor_value(sort_field: ImdbSortField, raw_val: Any) -> Any:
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
    sort_dir: SortDirection,
) -> Any:
    """Apply NULL-safe keyset predicate matching ORDER BY sort_col <DIR> NULLS LAST, tconst ASC."""
    if cursor_val is None:
        return stmt.where(
            and_(
                sort_col.is_(None),
                ImdbTitle.tconst > cursor_tconst,
            )
        )

    if sort_dir == "desc":
        return stmt.where(
            or_(
                sort_col < cursor_val,
                and_(sort_col == cursor_val, ImdbTitle.tconst > cursor_tconst),
                sort_col.is_(None),
            )
        )

    return stmt.where(
        or_(
            sort_col > cursor_val,
            and_(sort_col == cursor_val, ImdbTitle.tconst > cursor_tconst),
            sort_col.is_(None),
        )
    )


async def _get_user_imdb_tracking_state(
    session: AsyncSession,
    user_id: uuid.UUID,
    section: ImdbSectionLiteral,
) -> tuple[dict[str, str], set[str]]:
    """Return ({imdb_id: library_status}, {dismissed_imdb_ids}) for the user in `section`."""
    lib_stmt = (
        select(Media.imdb_id, LibraryEntry.status)
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(
            LibraryEntry.user_id == user_id,
            Media.kind == section,
            Media.imdb_id.is_not(None),
        )
    )
    lib_rows = (await session.execute(lib_stmt)).all()
    lib_map = {str(imdb_id): str(status) for imdb_id, status in lib_rows if imdb_id}

    # Also check tconst mapped via imdb_tmdb_map -> Media.tmdb_id
    mapped_lib_stmt = (
        select(ImdbTmdbMap.tconst, LibraryEntry.status)
        .join(
            Media,
            and_(
                Media.kind == ImdbTmdbMap.tmdb_kind,
                Media.tmdb_id == ImdbTmdbMap.tmdb_id,
            ),
        )
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(
            LibraryEntry.user_id == user_id,
            ImdbTmdbMap.tmdb_kind == section,
        )
    )
    for tc, status in (await session.execute(mapped_lib_stmt)).all():
        lib_map.setdefault(str(tc), str(status))

    # M6 recommendations and dismissals de-scoped per R61
    return lib_map, set()


async def discover_imdb_titles(
    session: AsyncSession,
    *,
    section: ImdbSectionLiteral,
    user_id: uuid.UUID,
    show_adult: bool = False,
    q: str | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    genres: Sequence[str] | None = None,
    excluded_genres: Sequence[str] | None = None,
    min_rating: float | None = None,
    min_votes: int | None = None,
    hide_unreleased: bool = False,
    title_type: str | None = None,
    runtime_min: int | None = None,
    runtime_max: int | None = None,
    hide_tracked: bool = False,
    exclude_status: Sequence[str] | None = None,
    sort: ImdbSortField = "wr",
    sort_dir: SortDirection = "desc",
    limit: int = 24,
    cursor: str | None = None,
) -> ImdbDiscoverPageResponse:
    """Query local `imdb_titles` with filters, weighted rating sort, and keyset pagination (D-8)."""
    allowed_types = MOVIE_IMDB_TYPES if section == "movie" else TV_IMDB_TYPES
    if title_type and title_type not in allowed_types:
        raise ValueError(
            f"Invalid title_type {title_type!r} for section {section!r}. "
            f"Allowed: {', '.join(allowed_types)}."
        )

    lib_map, dismissed_set = await _get_user_imdb_tracking_state(session, user_id, section)

    stmt = select(ImdbTitle).where(ImdbTitle.section == section)

    if not show_adult:
        stmt = stmt.where(ImdbTitle.is_adult.is_(False))

    if title_type:
        stmt = stmt.where(ImdbTitle.title_type == title_type)

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                ImdbTitle.primary_title.ilike(pattern),
                ImdbTitle.original_title.ilike(pattern),
            )
        )

    if year_from is not None:
        stmt = stmt.where(ImdbTitle.start_year >= year_from)

    if year_to is not None:
        stmt = stmt.where(ImdbTitle.start_year <= year_to)

    if genres:
        clean_genres = [g.strip() for g in genres if g and g.strip()]
        for g in clean_genres:
            stmt = stmt.where(ImdbTitle.genres.any(g))  # type: ignore[arg-type]

    if excluded_genres:
        clean_ex_genres = [g.strip() for g in excluded_genres if g and g.strip()]
        for g in clean_ex_genres:
            stmt = stmt.where(~ImdbTitle.genres.any(g))  # type: ignore[arg-type]

    if hide_unreleased:
        current_year = datetime.now(UTC).year
        stmt = stmt.where(ImdbTitle.start_year.is_not(None), ImdbTitle.start_year <= current_year)

    if min_rating is not None:
        stmt = stmt.where(ImdbTitle.rating >= Decimal(str(min_rating)))

    if min_votes is not None:
        stmt = stmt.where(ImdbTitle.votes >= min_votes)

    if runtime_min is not None:
        stmt = stmt.where(ImdbTitle.runtime_min >= runtime_min)

    if runtime_max is not None:
        stmt = stmt.where(ImdbTitle.runtime_min <= runtime_max)

    if hide_tracked:
        excluded_tconsts = set(lib_map.keys()) | dismissed_set
        if excluded_tconsts:
            stmt = stmt.where(ImdbTitle.tconst.not_in(excluded_tconsts))
    elif exclude_status:
        clean_exclude = set(exclude_status)
        status_excluded = {tc for tc, st in lib_map.items() if st in clean_exclude}
        if status_excluded:
            stmt = stmt.where(ImdbTitle.tconst.not_in(status_excluded))

    sort_col_map: dict[ImdbSortField, Any] = {
        "wr": ImdbTitle.wr,
        "votes": ImdbTitle.votes,
        "rating": ImdbTitle.rating,
        "year": ImdbTitle.start_year,
        "title": ImdbTitle.primary_title,
        "runtime": ImdbTitle.runtime_min,
    }
    sort_col = sort_col_map[sort]

    if cursor:
        c_sort, c_dir, raw_val, c_tconst = decode_imdb_cursor(cursor)
        if c_sort != sort or c_dir != sort_dir:
            raise ValueError("Cursor sort parameters do not match request sort parameters.")
        coerced_val = _coerce_cursor_value(sort, raw_val)
        stmt = _apply_imdb_keyset(
            stmt,
            sort_col,
            coerced_val,
            c_tconst,
            sort_dir=sort_dir,
        )

    order_expr = (
        sort_col.desc().nulls_last()
        if sort_dir == "desc"
        else sort_col.asc().nulls_last()
    )
    stmt = stmt.order_by(order_expr, ImdbTitle.tconst.asc()).limit(limit + 1)

    rows = list((await session.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    kept = rows[:limit]

    # Attach any already-cached posters from imdb_tmdb_map without making external calls
    tconsts = [r.tconst for r in kept]
    cached_map: dict[str, ImdbTmdbMap] = {}
    stored_tmdb_scores: dict[str, float] = {}
    if tconsts:
        map_rows = (
            await session.execute(
                select(ImdbTmdbMap).where(ImdbTmdbMap.tconst.in_(tconsts))
            )
        ).scalars().all()
        cached_map = {m.tconst: m for m in map_rows}
        try:
            if section == "movie":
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
            logger.debug("Failed querying stored scores for imdb discover: %s", exc)

    items: list[ImdbDiscoverCardItem] = []
    for r in kept:
        cm = cached_map.get(r.tconst)
        lib_status = lib_map.get(r.tconst)
        items.append(
            ImdbDiscoverCardItem(
                tconst=r.tconst,
                section=section,
                title_type=r.title_type,
                primary_title=r.primary_title,
                original_title=r.original_title,
                start_year=r.start_year,
                end_year=r.end_year,
                runtime_min=r.runtime_min,
                genres=list(r.genres or []),
                is_adult=bool(r.is_adult),
                rating=float(r.rating),
                votes=int(r.votes),
                wr=float(r.wr) if r.wr is not None else None,
                imdb_url=f"https://www.imdb.com/title/{r.tconst}/",
                poster_path=cm.poster_path if cm else None,
                tmdb_id=cm.tmdb_id if cm else None,
                tmdb_vote_average=(
                    float(cm.tmdb_vote_average)
                    if cm and cm.tmdb_vote_average is not None
                    else stored_tmdb_scores.get(r.tconst)
                ),
                in_library=lib_status is not None,
                library_status=lib_status,
                is_dismissed=r.tconst in dismissed_set,
            )
        )

    next_cursor: str | None = None
    if has_more and kept:
        last_item = kept[-1]
        attr_name = {
            "wr": "wr",
            "votes": "votes",
            "rating": "rating",
            "year": "start_year",
            "title": "primary_title",
            "runtime": "runtime_min",
        }[sort]
        last_val = getattr(last_item, attr_name)
        next_cursor = encode_imdb_cursor(sort, sort_dir, last_val, last_item.tconst)

    return ImdbDiscoverPageResponse(items=items, next_cursor=next_cursor)


def _is_map_entry_fresh(entry: ImdbTmdbMap, now: datetime) -> bool:
    """Positive matches are kept once tmdb_vote_average is populated; negatives expire in 30d."""
    if entry.tmdb_id is not None:
        return entry.tmdb_vote_average is not None
    checked = entry.checked_at
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=UTC)
    return (now - checked) < timedelta(days=NEGATIVE_CACHE_TTL_DAYS)


async def _upsert_imdb_tmdb_map(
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


async def resolve_single_imdb_tconst(
    session: AsyncSession,
    tconst: str,
    section: ImdbSectionLiteral,
    *,
    tmdb_client: TmdbApiClient | None = None,
    now: datetime | None = None,
    raise_on_upstream_error: bool = False,
) -> ImdbPosterItem:
    """Resolve a single IMDb tconst to TMDB via `imdb_tmdb_map` or TMDB `/find` (R36, D-10)."""
    current_time = now or datetime.now(UTC)
    existing = (
        await session.execute(
            select(ImdbTmdbMap).where(ImdbTmdbMap.tconst == tconst)
        )
    ).scalar_one_or_none()

    if existing is not None and _is_map_entry_fresh(existing, current_time):
        # Verify cached match matches the requested section kind
        if existing.tmdb_id is not None and existing.tmdb_kind != section:
            return ImdbPosterItem(tconst=tconst)
        return ImdbPosterItem(
            tconst=existing.tconst,
            tmdb_id=existing.tmdb_id,
            tmdb_kind=existing.tmdb_kind,
            poster_path=existing.poster_path,
            is_anime=bool(existing.is_anime),
            tmdb_vote_average=(
                float(existing.tmdb_vote_average)
                if existing.tmdb_vote_average is not None
                else None
            ),
        )

    client = tmdb_client or get_tmdb_client()
    try:
        find_data = await client.find_by_external_id(tconst, external_source="imdb_id")
    except (TmdbApiError, Exception) as exc:
        logger.warning("TMDB /find failed for %s: %s", tconst, exc)
        if raise_on_upstream_error:
            raise ImdbUpstreamUnavailableError(
                f"TMDB upstream service is temporarily unavailable while resolving {tconst}: {exc}"
            ) from exc
        # Return empty poster without writing a negative cache row so next request retries
        return ImdbPosterItem(tconst=tconst)

    results_key = "movie_results" if section == "movie" else "tv_results"
    candidates = find_data.get(results_key)
    if not isinstance(candidates, list) or not candidates:
        # Strict kind rule (R36): even if the other list had results, this section is "no match"
        return await _upsert_imdb_tmdb_map(
            session,
            tconst=tconst,
            tmdb_id=None,
            tmdb_kind=None,
            poster_path=None,
            is_anime=False,
            now=current_time,
        )

    first = candidates[0]
    if not isinstance(first, dict) or not isinstance(first.get("id"), int):
        return await _upsert_imdb_tmdb_map(
            session,
            tconst=tconst,
            tmdb_id=None,
            tmdb_kind=None,
            poster_path=None,
            is_anime=False,
            now=current_time,
        )

    tmdb_id = int(first["id"])
    poster_path = (
        str(first["poster_path"]) if isinstance(first.get("poster_path"), str) else None
    )
    vote_avg = (
        float(first["vote_average"])
        if first.get("vote_average") is not None
        else None
    )

    # Check anime segregation (AN-SEG-1 / AN-SEG-2 / AN-SEG-3)
    has_anime_kw = False
    try:
        _, has_anime_kw = await resolve_tmdb_external(
            session,
            section,
            tmdb_id,
            tmdb_client=client,
        )
    except (TmdbApiError, Exception) as exc:
        logger.warning("TMDB external keywords failed for %s: %s", tconst, exc)
        if raise_on_upstream_error:
            raise ImdbUpstreamUnavailableError(
                f"TMDB upstream service is temporarily unavailable while resolving {tconst}: {exc}"
            ) from exc

    is_anime = bool(has_anime_kw or is_an_seg_2_fallback_anime(first))
    if section == "tv":
        mapped_show_ids = await get_anibridge_mapped_show_ids(session, [tmdb_id])
        if tmdb_id in mapped_show_ids:
            is_anime = True

    return await _upsert_imdb_tmdb_map(
        session,
        tconst=tconst,
        tmdb_id=tmdb_id,
        tmdb_kind=section,
        poster_path=poster_path,
        is_anime=is_anime,
        tmdb_vote_average=vote_avg,
        now=current_time,
    )


async def resolve_imdb_posters(
    session: AsyncSession,
    tconsts: Sequence[str],
    *,
    section: ImdbSectionLiteral | None = None,
    tmdb_client: TmdbApiClient | None = None,
    now: datetime | None = None,
) -> dict[str, ImdbPosterItem]:
    """Resolve posters for up to 50 visible IMDb tconsts (ARCHITECTURE §6, D-10)."""
    clean_ids = list(dict.fromkeys(tc.strip() for tc in tconsts if tc and tc.strip()))[
        :MAX_POSTER_BATCH
    ]
    if not clean_ids:
        return {}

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

    out: dict[str, ImdbPosterItem] = {}
    to_fetch: list[tuple[str, ImdbSectionLiteral]] = []

    for tc in clean_ids:
        sec = section_by_tconst.get(tc, section or "movie")
        cached = existing_map.get(tc)
        if cached is not None and _is_map_entry_fresh(cached, current_time):
            if cached.tmdb_id is not None and cached.tmdb_kind != sec:
                out[tc] = ImdbPosterItem(tconst=tc)
            else:
                out[tc] = ImdbPosterItem(
                    tconst=cached.tconst,
                    tmdb_id=cached.tmdb_id,
                    tmdb_kind=cached.tmdb_kind,
                    poster_path=cached.poster_path,
                    is_anime=bool(cached.is_anime),
                    tmdb_vote_average=(
                        float(cached.tmdb_vote_average)
                        if cached.tmdb_vote_average is not None
                        else stored_scores.get(cached.tmdb_id) if cached.tmdb_id else None
                    ),
                )
        else:
            to_fetch.append((tc, sec))

    if not to_fetch:
        return out

    client = tmdb_client or get_tmdb_client()
    sem = asyncio.Semaphore(FIND_CONCURRENCY_LIMIT)

    async def _fetch_find(tc: str) -> tuple[str, dict[str, Any] | None]:
        async with sem:
            try:
                data = await client.find_by_external_id(tc, external_source="imdb_id")
                return tc, data
            except Exception as exc:
                logger.warning("TMDB /find error for %s: %s", tc, exc)
                return tc, None

    find_results = dict(await asyncio.gather(*(_fetch_find(tc) for tc, _ in to_fetch)))

    for tc, sec in to_fetch:
        find_data = find_results.get(tc)
        if find_data is None:
            out[tc] = ImdbPosterItem(tconst=tc)
            continue

        results_key = "movie_results" if sec == "movie" else "tv_results"
        candidates = find_data.get(results_key)
        if not isinstance(candidates, list) or not candidates:
            out[tc] = await _upsert_imdb_tmdb_map(
                session,
                tconst=tc,
                tmdb_id=None,
                tmdb_kind=None,
                poster_path=None,
                is_anime=False,
                now=current_time,
            )
            continue

        first = candidates[0]
        if not isinstance(first, dict) or not isinstance(first.get("id"), int):
            out[tc] = await _upsert_imdb_tmdb_map(
                session,
                tconst=tc,
                tmdb_id=None,
                tmdb_kind=None,
                poster_path=None,
                is_anime=False,
                now=current_time,
            )
            continue

        tmdb_id = int(first["id"])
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
        has_anime_kw = False
        try:
            _, has_anime_kw = await resolve_tmdb_external(
                session,
                sec,
                tmdb_id,
                tmdb_client=client,
            )
        except Exception as exc:
            logger.debug("Failed checking external anime keywords for %s: %s", tmdb_id, exc)

        is_anime = bool(has_anime_kw or is_an_seg_2_fallback_anime(first))
        if sec == "tv":
            mapped_show_ids = await get_anibridge_mapped_show_ids(session, [tmdb_id])
            if tmdb_id in mapped_show_ids:
                is_anime = True

        upserted = await _upsert_imdb_tmdb_map(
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

    await session.commit()
    return out


async def add_imdb_title_to_library(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    tconst: str,
    status: LibraryStatus = "plan_to_watch",
    section: ImdbSectionLiteral | None = None,
    tmdb_client: TmdbApiClient | None = None,
) -> LibraryEntryResponse:
    """Resolve an IMDb title via TMDB /find and add it to library (INGESTION §3, D-10)."""
    clean_tconst = tconst.strip()
    title_row = (
        await session.execute(
            select(ImdbTitle).where(ImdbTitle.tconst == clean_tconst)
        )
    ).scalar_one_or_none()

    if section is not None:
        target_section: Literal["movie", "tv"] = section
        if title_row is not None and title_row.section != section:
            raise ImdbMappingError(
                f"IMDb title {clean_tconst} belongs to section "
                f"'{title_row.section}', not '{section}'."
            )
    elif title_row is not None and title_row.section in ("movie", "tv"):
        target_section = title_row.section  # type: ignore[assignment]
    else:
        raise ImdbMappingError(f"IMDb title {clean_tconst} not found in local catalog.")

    try:
        mapped = await resolve_single_imdb_tconst(
            session,
            clean_tconst,
            target_section,
            tmdb_client=tmdb_client,
            raise_on_upstream_error=True,
        )
    except (TmdbApiError, ImdbUpstreamUnavailableError) as exc:
        raise ImdbUpstreamUnavailableError(
            f"TMDB upstream service is temporarily unavailable: {exc}"
        ) from exc

    if mapped.tmdb_id is None or mapped.tmdb_kind != target_section:
        await session.commit()
        raise ImdbMappingError(
            f"Cannot add '{title_row.primary_title if title_row else clean_tconst}': "
            f"TMDB has no matching {target_section} entry for {clean_tconst}."
        )

    try:
        media_id = await ensure_stored(
            session,
            target_section,
            mapped.tmdb_id,
            tmdb_client=tmdb_client,
        )
    except TmdbApiError as exc:
        raise ImdbUpstreamUnavailableError(
            f"TMDB upstream service is temporarily unavailable: {exc}"
        ) from exc

    entry = await upsert_library_entry(
        session,
        user_id,
        LibraryEntryUpsertRequest(media_id=media_id, status=status),
    )
    await session.commit()
    return entry
