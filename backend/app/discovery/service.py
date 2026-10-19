"""Discovery service: IMDb Discover, For You recommendations, and dismissals (M5, M6)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import time
import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, cast

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.models import (
    AnimeEntry,
    AnimeRecommendation,
    AnimeRelation,
    AnimeTag,
    MalStat,
)
from app.catalog.models import Media
from app.catalog.service import get_media_by_id, get_or_create
from app.core.cache import (
    for_you_cache,
    tmdb_details_cache,
    tmdb_recommendations_cache,
)
from app.discovery.models import RecDismissal
from app.discovery.schemas import (
    MOVIE_IMDB_TYPES,
    TV_IMDB_TYPES,
    DismissalCreateRequest,
    DismissalItemResponse,
    ForYouItem,
    ForYouResponse,
    ImdbDiscoverCardItem,
    ImdbDiscoverPageResponse,
    ImdbPosterItem,
    ImdbSectionLiteral,
    ImdbSortField,
    RecSectionLiteral,
    SortDirection,
)
from app.ingestion.anilist.client import current_season_and_year
from app.screen.client import (
    TMDB_MOVIE_GENRES,
    TMDB_TV_GENRES,
    TmdbApiClient,
    TmdbApiError,
    get_tmdb_client,
)
from app.screen.models import (
    ImdbRating,
    ImdbTitle,
    ImdbTmdbMap,
    Movie,
    Show,
    TmdbOverride,
)
from app.screen.service import (
    assemble_live_page,
    ensure_dismissal_media,
    ensure_stored,
    filter_anime,
    resolve_tmdb_external,
)
from app.tracking.models import LibraryEntry, Rating
from app.tracking.schemas import (
    LibraryEntryResponse,
    LibraryEntryUpsertRequest,
    LibraryStatus,
)
from app.tracking.service import upsert_library_entry
from app.users.models import User, UserSettings
from app.users.schemas import AnimePreferences, SectionPreferences, UserPreferences

logger = logging.getLogger(__name__)

NEGATIVE_CACHE_TTL_DAYS = 30
MAX_POSTER_BATCH = 50
FIND_CONCURRENCY_LIMIT = 8

# M6 Recommendations constants (ARCHITECTURE §8)
MAX_SEEDS = 30
MIN_SEEDS_FOR_PERSONAL = 3
SEED_MIN_RATING = 7
UNRATED_COMPLETED_SEED_RATING = 7.0
SEED_FETCH_TIMEOUT_SECONDS = 2.0
OVERALL_DEADLINE_SECONDS = 3.0
DEGRADED_CACHE_TTL_SECONDS = 300.0  # 5 minutes
MAX_PREQUEL_DEPTH = 20
TOP_ENRICH_LIMIT = 100
TOP_RETURN_LIMIT = 50

_MOVIE_GENRE_ID_TO_NAME: dict[int, str] = TMDB_MOVIE_GENRES
_TV_GENRE_ID_TO_NAME: dict[int, str] = TMDB_TV_GENRES


class ImdbMappingError(ValueError):
    """Raised when an IMDb title cannot be added to a library (no TMDB match or is anime)."""


class ImdbUpstreamUnavailableError(Exception):
    """Raised when TMDB /find or upstream metadata is unreachable or fails transiently."""


@dataclass(slots=True)
class SeedItem:
    """Normalized user recommendation seed (ARCHITECTURE §8.1)."""

    media_id: uuid.UUID
    rating: float
    recency: datetime
    tmdb_id: int | None = None
    anilist_id: int | None = None


@dataclass(slots=True)
class _AnimeCandidateAcc:
    """Accumulator for anime candidate score components."""

    anilist_id: int
    seed_sum: float = 0.0
    link_bonus: float = 0.0
    seed_ids: list[int] = field(default_factory=list)
    replaced_from: list[int] = field(default_factory=list)


@dataclass(slots=True)
class _ScreenCandidateAcc:
    """Accumulator for Movie/TV candidate score components."""

    tmdb_id: int
    raw_item: dict[str, Any]
    seed_sum: float = 0.0
    seed_ids: list[int] = field(default_factory=list)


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

    dis_stmt = (
        select(Media.imdb_id)
        .join(RecDismissal, RecDismissal.media_id == Media.id)
        .where(
            RecDismissal.user_id == user_id,
            Media.kind == section,
            Media.imdb_id.is_not(None),
        )
    )
    dismissed_set = {
        str(row[0]) for row in (await session.execute(dis_stmt)).all() if row[0]
    }

    mapped_dis_stmt = (
        select(ImdbTmdbMap.tconst)
        .join(
            Media,
            and_(
                Media.kind == ImdbTmdbMap.tmdb_kind,
                Media.tmdb_id == ImdbTmdbMap.tmdb_id,
            ),
        )
        .join(RecDismissal, RecDismissal.media_id == Media.id)
        .where(
            RecDismissal.user_id == user_id,
            ImdbTmdbMap.tmdb_kind == section,
        )
    )
    for (tc,) in (await session.execute(mapped_dis_stmt)).all():
        dismissed_set.add(str(tc))

    return lib_map, dismissed_set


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
    min_rating: float | None = None,
    min_votes: int | None = None,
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
    if tconsts:
        map_rows = (
            await session.execute(
                select(ImdbTmdbMap).where(ImdbTmdbMap.tconst.in_(tconsts))
            )
        ).scalars().all()
        cached_map = {m.tconst: m for m in map_rows}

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
    """Positive matches are kept indefinitely; 'no match' rows expire after 30 days (R36, D-10)."""
    if entry.tmdb_id is not None:
        return True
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
    now: datetime,
) -> ImdbPosterItem:
    bind = session.get_bind()
    dialect = getattr(bind.dialect, "name", "") if bind is not None else ""

    if dialect == "postgresql":
        stmt = pg_insert(ImdbTmdbMap).values(
            tconst=tconst,
            tmdb_id=tmdb_id,
            tmdb_kind=tmdb_kind,
            poster_path=poster_path,
            is_anime=is_anime,
            checked_at=now,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[ImdbTmdbMap.tconst],
            set_={
                "tmdb_id": stmt.excluded.tmdb_id,
                "tmdb_kind": stmt.excluded.tmdb_kind,
                "poster_path": stmt.excluded.poster_path,
                "is_anime": stmt.excluded.is_anime,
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
                    checked_at=now,
                )
            )
        else:
            existing.tmdb_id = tmdb_id
            existing.tmdb_kind = tmdb_kind
            existing.poster_path = poster_path
            existing.is_anime = is_anime
            existing.checked_at = now
    await session.flush()

    return ImdbPosterItem(
        tconst=tconst,
        tmdb_id=tmdb_id,
        tmdb_kind=tmdb_kind,
        poster_path=poster_path,
        is_anime=is_anime,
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
            is_anime=False,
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

    # Check anime segregation (AN-SEG-1 / AN-SEG-2 / AN-SEG-3)
    try:
        await resolve_tmdb_external(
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

    return await _upsert_imdb_tmdb_map(
        session,
        tconst=tconst,
        tmdb_id=tmdb_id,
        tmdb_kind=section,
        poster_path=poster_path,
        is_anime=False,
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
                    is_anime=False,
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
        await resolve_tmdb_external(
            session,
            sec,
            tmdb_id,
            tmdb_client=client,
        )
        out[tc] = await _upsert_imdb_tmdb_map(
            session,
            tconst=tc,
            tmdb_id=tmdb_id,
            tmdb_kind=sec,
            poster_path=poster_path,
            is_anime=False,
            now=current_time,
        )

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


# ---------------------------------------------------------------------------
# M6: Seeds, Prequel Walk, Scoring & For You Recommendations (ARCHITECTURE §8)
# ---------------------------------------------------------------------------
def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.fromtimestamp(0, tz=UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


async def _load_user_prefs_and_adult(
    session: AsyncSession,
    user: User,
) -> tuple[UserPreferences, bool]:
    settings_obj = getattr(user, "settings", None)
    if settings_obj is None:
        settings_obj = (
            await session.execute(
                select(UserSettings).where(UserSettings.user_id == user.id)
            )
        ).scalar_one_or_none()
    if settings_obj is None:
        return UserPreferences(), False
    prefs = UserPreferences.model_validate(settings_obj.preferences or {})
    return prefs, bool(settings_obj.show_adult)


async def get_section_seeds(
    session: AsyncSession,
    user_id: uuid.UUID,
    section: RecSectionLiteral,
) -> list[SeedItem]:
    """Extract up to 30 most recent seeds for `section` (ARCHITECTURE §8.1).

    - Title-level ratings (season_number IS NULL AND episode_number IS NULL) >= 7.
    - Completed library entries without a title-level rating count as 7.
    - A title rated < 7 is NOT a seed even if Completed.
    - Season/episode ratings are never seeds.
    - Recency = max(rating.rated_at, library_entries.status_updated_at).
    """
    lib_stmt = (
        select(
            LibraryEntry.media_id,
            LibraryEntry.status,
            LibraryEntry.status_updated_at,
            Media.tmdb_id,
            Media.anilist_id,
        )
        .join(Media, Media.id == LibraryEntry.media_id)
        .where(
            LibraryEntry.user_id == user_id,
            Media.kind == section,
        )
    )
    lib_rows = (await session.execute(lib_stmt)).all()
    lib_by_media: dict[uuid.UUID, tuple[str, datetime, int | None, int | None]] = {
        mid: (str(st), _ensure_utc(st_at), tmdb_id, anilist_id)
        for mid, st, st_at, tmdb_id, anilist_id in lib_rows
    }

    rating_stmt = (
        select(
            Rating.media_id,
            Rating.rating,
            Rating.rated_at,
            Media.tmdb_id,
            Media.anilist_id,
        )
        .join(Media, Media.id == Rating.media_id)
        .where(
            Rating.user_id == user_id,
            Media.kind == section,
            Rating.season_number.is_(None),
            Rating.episode_number.is_(None),
        )
    )
    rating_rows = (await session.execute(rating_stmt)).all()
    rated_by_media: dict[uuid.UUID, tuple[int, datetime, int | None, int | None]] = {
        mid: (int(r), _ensure_utc(r_at), tmdb_id, anilist_id)
        for mid, r, r_at, tmdb_id, anilist_id in rating_rows
    }

    all_media_ids = set(lib_by_media.keys()) | set(rated_by_media.keys())
    seeds: list[SeedItem] = []

    for mid in all_media_ids:
        r_info = rated_by_media.get(mid)
        l_info = lib_by_media.get(mid)

        if r_info is not None:
            score_val, rated_at, tmdb_id, anilist_id = r_info
            if score_val < SEED_MIN_RATING:
                # Rated < 7 is excluded even if completed
                continue
            status_at = l_info[1] if l_info is not None else rated_at
            recency = max(rated_at, status_at)
            seeds.append(
                SeedItem(
                    media_id=mid,
                    rating=float(score_val),
                    recency=recency,
                    tmdb_id=tmdb_id,
                    anilist_id=anilist_id,
                )
            )
        elif l_info is not None:
            status_str, status_at, tmdb_id, anilist_id = l_info
            if status_str == "completed":
                seeds.append(
                    SeedItem(
                        media_id=mid,
                        rating=UNRATED_COMPLETED_SEED_RATING,
                        recency=status_at,
                        tmdb_id=tmdb_id,
                        anilist_id=anilist_id,
                    )
                )

    seeds.sort(key=lambda s: (s.recency, str(s.media_id)), reverse=True)
    return seeds[:MAX_SEEDS]


def resolve_earliest_unseen_prequel(
    candidate_id: int,
    prequel_map: dict[int, list[int]],
    completed_ids: set[int],
    *,
    max_depth: int = MAX_PREQUEL_DEPTH,
) -> int:
    """Walk PREQUEL links back (cycle-safe, max depth 20) to earliest uncompleted entry (D-4)."""
    current = candidate_id
    visited: set[int] = {current}

    for _ in range(max_depth):
        prequels = prequel_map.get(current, [])
        uncompleted_prequels = [
            p for p in prequels if p not in completed_ids and p not in visited
        ]
        if not uncompleted_prequels:
            break
        # Deterministic pick when multiple prequel edges exist
        next_id = min(uncompleted_prequels)
        visited.add(next_id)
        current = next_id

    return current


async def _get_user_anime_exclusions(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> tuple[set[int], set[int], set[int]]:
    """Return (in_library_anilist_ids, completed_anilist_ids, dismissed_anilist_ids)."""
    lib_rows = (
        await session.execute(
            select(Media.anilist_id, LibraryEntry.status)
            .join(LibraryEntry, LibraryEntry.media_id == Media.id)
            .where(
                LibraryEntry.user_id == user_id,
                Media.kind == "anime",
                Media.anilist_id.is_not(None),
            )
        )
    ).all()
    in_lib = {int(aid) for aid, _ in lib_rows if aid is not None}
    completed = {
        int(aid) for aid, st in lib_rows if aid is not None and st == "completed"
    }

    dis_rows = (
        await session.execute(
            select(Media.anilist_id)
            .join(RecDismissal, RecDismissal.media_id == Media.id)
            .where(
                RecDismissal.user_id == user_id,
                Media.kind == "anime",
                Media.anilist_id.is_not(None),
            )
        )
    ).all()
    dismissed = {int(aid) for (aid,) in dis_rows if aid is not None}
    return in_lib, completed, dismissed


async def _get_user_screen_exclusions(
    session: AsyncSession,
    user_id: uuid.UUID,
    section: Literal["movie", "tv"],
) -> tuple[set[int], set[int]]:
    """Return (in_library_tmdb_ids, dismissed_tmdb_ids) for movie or tv."""
    lib_rows = (
        await session.execute(
            select(Media.tmdb_id)
            .join(LibraryEntry, LibraryEntry.media_id == Media.id)
            .where(
                LibraryEntry.user_id == user_id,
                Media.kind == section,
                Media.tmdb_id.is_not(None),
            )
        )
    ).all()
    in_lib = {int(tid) for (tid,) in lib_rows if tid is not None}

    dis_rows = (
        await session.execute(
            select(Media.tmdb_id)
            .join(RecDismissal, RecDismissal.media_id == Media.id)
            .where(
                RecDismissal.user_id == user_id,
                Media.kind == section,
                Media.tmdb_id.is_not(None),
            )
        )
    ).all()
    dismissed = {int(tid) for (tid,) in dis_rows if tid is not None}
    return in_lib, dismissed


def _passes_anime_preferences(
    entry: AnimeEntry,
    entry_tags: set[str],
    prefs: AnimePreferences,
    *,
    show_adult: bool,
) -> bool:
    if entry.is_adult and not show_adult:
        return False
    if prefs.excluded_formats and entry.format in set(prefs.excluded_formats):
        return False
    entry_genres = set(entry.genres or [])
    if prefs.excluded_genres and (entry_genres & set(prefs.excluded_genres)):
        return False
    if prefs.excluded_tags and (entry_tags & set(prefs.excluded_tags)):
        return False
    if prefs.year_from is not None and (
        entry.season_year is None or entry.season_year < prefs.year_from
    ):
        return False
    if prefs.year_to is not None and (
        entry.season_year is None or entry.season_year > prefs.year_to
    ):
        return False
    if prefs.min_score is not None:
        if entry.anilist_average_score is None:
            return False
        if (entry.anilist_average_score / 10.0) < prefs.min_score:
            return False
    return True


async def _build_anime_starter_picks(
    session: AsyncSession,
    *,
    prefs: AnimePreferences,
    show_adult: bool,
    excluded_anilist_ids: set[int],
) -> list[ForYouItem]:
    """Starter picks for Anime: current season by MAL members + liked_genres boost (D-12)."""
    cur_year, cur_season = current_season_and_year()
    stmt = (
        select(AnimeEntry, MalStat.score, MalStat.members)
        .outerjoin(MalStat, MalStat.mal_id == AnimeEntry.mal_id)
        .where(
            AnimeEntry.season_year == cur_year,
            AnimeEntry.season == cur_season,
        )
        .order_by(
            MalStat.members.desc().nulls_last(),
            AnimeEntry.anilist_popularity.desc().nulls_last(),
            AnimeEntry.anilist_id.asc(),
        )
        .limit(150)
    )
    rows = (await session.execute(stmt)).all()
    if not rows:
        # Fallback if current season isn't populated in test/dev DB
        fallback_stmt = (
            select(AnimeEntry, MalStat.score, MalStat.members)
            .outerjoin(MalStat, MalStat.mal_id == AnimeEntry.mal_id)
            .order_by(
                MalStat.members.desc().nulls_last(),
                AnimeEntry.anilist_popularity.desc().nulls_last(),
                AnimeEntry.anilist_id.asc(),
            )
            .limit(150)
        )
        rows = (await session.execute(fallback_stmt)).all()

    candidate_ids = [r[0].anilist_id for r in rows]
    tags_by_id: dict[int, set[str]] = defaultdict(set)
    if candidate_ids and prefs.excluded_tags:
        tag_rows = (
            await session.execute(
                select(AnimeTag.anilist_id, AnimeTag.tag).where(
                    AnimeTag.anilist_id.in_(candidate_ids)
                )
            )
        ).all()
        for aid, tag_name in tag_rows:
            tags_by_id[int(aid)].add(str(tag_name))

    liked_set = set(prefs.liked_genres or [])
    items: list[tuple[float, int, int, ForYouItem]] = []

    for rank_idx, (entry, mal_score, mal_members) in enumerate(rows):
        if entry.anilist_id in excluded_anilist_ids:
            continue
        if not _passes_anime_preferences(
            entry,
            tags_by_id.get(entry.anilist_id, set()),
            prefs,
            show_adult=show_adult,
        ):
            continue

        genre_matches = len(set(entry.genres or []) & liked_set)
        genre_bonus = 2.0 * genre_matches
        title = (
            entry.title_english
            or entry.title_romaji
            or entry.title_native
            or f"Anime #{entry.anilist_id}"
        )
        items.append(
            (
                genre_bonus,
                int(mal_members or 0),
                -rank_idx,
                ForYouItem(
                    media_id=entry.media_id,
                    kind="anime",
                    anilist_id=entry.anilist_id,
                    title=title,
                    release_year=entry.season_year,
                    poster_path=entry.cover_image,
                    genres=list(entry.genres or []),
                    is_adult=bool(entry.is_adult),
                    score=round(genre_bonus, 4),
                    anilist_average_score=entry.anilist_average_score,
                    mal_score=float(mal_score) if mal_score is not None else None,
                    mal_members=int(mal_members) if mal_members is not None else None,
                ),
            )
        )

    items.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    return [it[3] for it in items[:TOP_RETURN_LIMIT]]


async def _build_anime_personal_recommendations(
    session: AsyncSession,
    *,
    seeds: list[SeedItem],
    prefs: AnimePreferences,
    show_adult: bool,
    in_lib_ids: set[int],
    completed_ids: set[int],
    dismissed_ids: set[int],
) -> list[ForYouItem]:
    """Compute personal anime recommendations with prequel walk and scoring (ARCHITECTURE §8)."""
    seed_by_anilist: dict[int, SeedItem] = {
        s.anilist_id: s for s in seeds if s.anilist_id is not None
    }
    if not seed_by_anilist:
        return []

    rec_rows = (
        await session.execute(
            select(
                AnimeRecommendation.anilist_id,
                AnimeRecommendation.rec_anilist_id,
                AnimeRecommendation.rating,
            ).where(
                AnimeRecommendation.anilist_id.in_(list(seed_by_anilist.keys())),
                AnimeRecommendation.rating > 0,
            )
        )
    ).all()

    if not rec_rows:
        return []

    raw_acc: dict[int, _AnimeCandidateAcc] = {}
    for seed_aid, rec_aid, rec_rating in rec_rows:
        seed = seed_by_anilist.get(int(seed_aid))
        if seed is None:
            continue
        cid = int(rec_aid)
        acc = raw_acc.get(cid)
        if acc is None:
            acc = _AnimeCandidateAcc(anilist_id=cid)
            raw_acc[cid] = acc
        acc.seed_sum += seed.rating - 5.0
        acc.link_bonus += math.log(1.0 + max(0, int(rec_rating or 0)))
        acc.seed_ids.append(int(seed_aid))

    # Load PREQUEL graph for candidate chain resolution (max depth 20)
    all_prequel_rows = (
        await session.execute(
            select(AnimeRelation.anilist_id, AnimeRelation.related_anilist_id).where(
                AnimeRelation.relation_type == "PREQUEL"
            )
        )
    ).all()
    prequel_map: dict[int, list[int]] = defaultdict(list)
    for src_id, tgt_id in all_prequel_rows:
        prequel_map[int(src_id)].append(int(tgt_id))

    # Apply prequel replacement rule (D-4): sum scores if several candidates map to same prequel
    merged_acc: dict[int, _AnimeCandidateAcc] = {}
    for cid, acc in raw_acc.items():
        target_id = resolve_earliest_unseen_prequel(
            cid,
            prequel_map,
            completed_ids,
        )
        if target_id in in_lib_ids or target_id in dismissed_ids:
            continue

        target_acc = merged_acc.get(target_id)
        if target_acc is None:
            target_acc = _AnimeCandidateAcc(anilist_id=target_id)
            merged_acc[target_id] = target_acc
        target_acc.seed_sum += acc.seed_sum
        target_acc.link_bonus += acc.link_bonus
        target_acc.seed_ids.extend(acc.seed_ids)
        if target_id != cid:
            target_acc.replaced_from.append(cid)

    if not merged_acc:
        return []

    target_ids = list(merged_acc.keys())
    entry_rows = (
        await session.execute(
            select(AnimeEntry, MalStat.score, MalStat.members)
            .outerjoin(MalStat, MalStat.mal_id == AnimeEntry.mal_id)
            .where(AnimeEntry.anilist_id.in_(target_ids))
        )
    ).all()

    tags_by_id: dict[int, set[str]] = defaultdict(set)
    if prefs.excluded_tags:
        tag_rows = (
            await session.execute(
                select(AnimeTag.anilist_id, AnimeTag.tag).where(
                    AnimeTag.anilist_id.in_(target_ids)
                )
            )
        ).all()
        for aid, tag_name in tag_rows:
            tags_by_id[int(aid)].add(str(tag_name))

    liked_set = set(prefs.liked_genres or [])
    scored_items: list[tuple[float, float, int, ForYouItem]] = []

    for entry, mal_score, mal_members in entry_rows:
        aid = entry.anilist_id
        if not _passes_anime_preferences(
            entry,
            tags_by_id.get(aid, set()),
            prefs,
            show_adult=show_adult,
        ):
            continue

        acc = merged_acc[aid]
        genre_bonus = 2.0 * len(set(entry.genres or []) & liked_set)
        total_score = acc.seed_sum + genre_bonus + acc.link_bonus

        logger.debug(
            "ForYou anime candidate anilist_id=%d score=%.3f "
            "(seed_sum=%.2f, genre_bonus=%.2f, link_bonus=%.2f, seeds=%s, replaced_from=%s)",
            aid,
            total_score,
            acc.seed_sum,
            genre_bonus,
            acc.link_bonus,
            acc.seed_ids,
            acc.replaced_from,
        )

        title = (
            entry.title_english
            or entry.title_romaji
            or entry.title_native
            or f"Anime #{aid}"
        )
        mal_score_float = float(mal_score) if mal_score is not None else None
        scored_items.append(
            (
                total_score,
                mal_score_float if mal_score_float is not None else -1.0,
                int(entry.anilist_average_score or 0),
                ForYouItem(
                    media_id=entry.media_id,
                    kind="anime",
                    anilist_id=aid,
                    title=title,
                    release_year=entry.season_year,
                    poster_path=entry.cover_image,
                    genres=list(entry.genres or []),
                    is_adult=bool(entry.is_adult),
                    score=round(total_score, 4),
                    anilist_average_score=entry.anilist_average_score,
                    mal_score=mal_score_float,
                    mal_members=int(mal_members) if mal_members is not None else None,
                    replaced_from_anilist_id=(
                        acc.replaced_from[0] if acc.replaced_from else None
                    ),
                ),
            )
        )

    scored_items.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    return [it[3] for it in scored_items[:TOP_RETURN_LIMIT]]


def _extract_tmdb_item_genres(
    section: Literal["movie", "tv"],
    raw: dict[str, Any],
) -> list[str]:
    id_map = _MOVIE_GENRE_ID_TO_NAME if section == "movie" else _TV_GENRE_ID_TO_NAME
    genre_ids = raw.get("genre_ids")
    if isinstance(genre_ids, list):
        return [id_map[g] for g in genre_ids if isinstance(g, int) and g in id_map]
    genres_list = raw.get("genres")
    if isinstance(genres_list, list):
        return [
            str(g["name"])
            for g in genres_list
            if isinstance(g, dict) and g.get("name")
        ]
    return []


def _extract_tmdb_release_year(
    section: Literal["movie", "tv"],
    raw: dict[str, Any],
) -> int | None:
    date_key = "release_date" if section == "movie" else "first_air_date"
    val = raw.get(date_key)
    if isinstance(val, str) and len(val) >= 4 and val[:4].isdigit():
        return int(val[:4])
    return None


def _passes_screen_min_score(
    min_score: float | None,
    *,
    imdb_rating: float | None,
    tmdb_vote_average: float | None,
    tmdb_vote_count: int | None,
) -> bool:
    """Evaluate R15 min_score source rule for Movies/TV.

    IMDb rating if available, else TMDB vote_average if vote_count >= 50,
    else fails the filter when min_score is set.
    """
    if min_score is None:
        return True
    if imdb_rating is not None:
        return imdb_rating >= min_score
    if tmdb_vote_average is not None and (tmdb_vote_count or 0) >= 50:
        return tmdb_vote_average >= min_score
    return False


async def _fetch_seed_tmdb_recommendations(
    client: TmdbApiClient,
    section: Literal["movie", "tv"],
    tmdb_id: int,
    sem: asyncio.Semaphore,
) -> list[dict[str, Any]]:
    cache_key = (section, tmdb_id)
    cached = tmdb_recommendations_cache.get(cache_key)
    if isinstance(cached, list):
        return cached

    async with sem:
        data = await client.get_recommendations(section, tmdb_id, page=1)
        results = data.get("results") if isinstance(data, dict) else []
        clean_results = (
            [r for r in results if isinstance(r, dict)]
            if isinstance(results, list)
            else []
        )
        tmdb_recommendations_cache.set(cache_key, clean_results)
        return clean_results


async def _build_screen_starter_picks(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    section: Literal["movie", "tv"],
    prefs: SectionPreferences,
    excluded_tmdb_ids: set[int],
    tmdb_client: TmdbApiClient | None = None,
) -> list[ForYouItem]:
    """Starter picks for Movies/TV: TMDB weekly trending + preference filters + liked boost."""
    page = await assemble_live_page(
        session,
        kind=section,
        mode="trending",
        user_id=user_id,
        tmdb_client=tmdb_client,
    )
    liked_set = set(prefs.liked_genres or [])
    excluded_genres = set(prefs.excluded_genres or [])

    tmdb_ids = [it.tmdb_id for it in page.items]
    existing_media: dict[int, uuid.UUID] = {}
    if tmdb_ids:
        m_rows = (
            await session.execute(
                select(Media.tmdb_id, Media.id).where(
                    Media.kind == section,
                    Media.tmdb_id.in_(tmdb_ids),
                )
            )
        ).all()
        existing_media = {int(tid): mid for tid, mid in m_rows if tid is not None}

    scored: list[tuple[float, int, ForYouItem]] = []
    for idx, item in enumerate(page.items):
        if item.tmdb_id in excluded_tmdb_ids:
            continue
        item_genres = set(item.genres or [])
        if excluded_genres and (item_genres & excluded_genres):
            continue
        if prefs.year_from is not None and (
            item.release_year is None or item.release_year < prefs.year_from
        ):
            continue
        if prefs.year_to is not None and (
            item.release_year is None or item.release_year > prefs.year_to
        ):
            continue
        if not _passes_screen_min_score(
            prefs.min_score,
            imdb_rating=item.imdb_rating,
            tmdb_vote_average=item.tmdb_vote_average,
            tmdb_vote_count=item.tmdb_vote_count,
        ):
            continue

        genre_bonus = 2.0 * len(item_genres & liked_set)
        scored.append(
            (
                genre_bonus,
                -idx,
                ForYouItem(
                    media_id=existing_media.get(item.tmdb_id),
                    kind=section,
                    tmdb_id=item.tmdb_id,
                    title=item.title,
                    release_year=item.release_year,
                    poster_path=item.poster_path,
                    genres=list(item.genres or []),
                    is_adult=False,
                    score=round(genre_bonus, 4),
                    tmdb_vote_average=item.tmdb_vote_average,
                    tmdb_vote_count=item.tmdb_vote_count,
                    imdb_rating=item.imdb_rating,
                    imdb_votes=item.imdb_votes,
                ),
            )
        )

    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [s[2] for s in scored[:TOP_RETURN_LIMIT]]


async def _build_screen_personal_recommendations(
    session: AsyncSession,
    *,
    section: Literal["movie", "tv"],
    seeds: list[SeedItem],
    prefs: SectionPreferences,
    excluded_tmdb_ids: set[int],
    tmdb_client: TmdbApiClient | None = None,
) -> tuple[list[ForYouItem], bool, int]:
    """Compute Movies/TV personal recommendations with 2s seed timeout and 3s overall deadline."""
    client = tmdb_client or get_tmdb_client()
    sem = asyncio.Semaphore(FIND_CONCURRENCY_LIMIT)
    degraded = False

    valid_seeds = [s for s in seeds if s.tmdb_id is not None]
    if not valid_seeds:
        return [], False, 0

    # 1. Fetch seed recommendations concurrently with a 2.0s deadline (ARCHITECTURE §8)
    seed_tasks: dict[asyncio.Task[list[dict[str, Any]]], SeedItem] = {
        asyncio.create_task(
            _fetch_seed_tmdb_recommendations(client, section, int(s.tmdb_id), sem)  # type: ignore[arg-type]
        ): s
        for s in valid_seeds
    }

    done, pending = await asyncio.wait(
        seed_tasks.keys(),
        timeout=SEED_FETCH_TIMEOUT_SECONDS,
    )
    if pending:
        degraded = True
        for p_task in pending:
            p_task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    succeeded_seeds: list[tuple[SeedItem, list[dict[str, Any]]]] = []
    for d_task in done:
        seed_obj = seed_tasks[d_task]
        try:
            recs = d_task.result()
            succeeded_seeds.append((seed_obj, recs))
        except Exception as exc:
            logger.warning(
                "TMDB seed recommendation call failed for %s tmdb_id=%s: %s",
                section,
                seed_obj.tmdb_id,
                exc,
            )
            degraded = True

    if not succeeded_seeds:
        return [], True, 0

    # 2. Load TMDB overrides for immediate AN-SEG-2 + override filtering
    ov_rows = (
        await session.execute(
            select(TmdbOverride.tmdb_id, TmdbOverride.action).where(
                TmdbOverride.kind == section
            )
        )
    ).all()
    overrides_map = {int(tid): str(act) for tid, act in ov_rows}

    candidates: dict[int, _ScreenCandidateAcc] = {}
    for seed_obj, raw_list in succeeded_seeds:
        for raw_item in raw_list:
            if bool(raw_item.get("adult")):
                continue
            tid = raw_item.get("id")
            if not isinstance(tid, int) or tid <= 0:
                continue
            if tid in excluded_tmdb_ids:
                continue
            if not filter_anime(
                raw_item,
                override_action=overrides_map.get(tid),
                has_anime_keyword=False,
            ):
                continue

            acc = candidates.get(tid)
            if acc is None:
                acc = _ScreenCandidateAcc(tmdb_id=tid, raw_item=raw_item)
                candidates[tid] = acc
            acc.seed_sum += seed_obj.rating - 5.0
            acc.seed_ids.append(int(seed_obj.tmdb_id or 0))

    if not candidates:
        return [], degraded, len(succeeded_seeds)

    # 3. Filter by preferences (genres, year range) and score
    liked_set = set(prefs.liked_genres or [])
    excluded_genres = set(prefs.excluded_genres or [])
    scored_candidates: list[tuple[float, int, _ScreenCandidateAcc, list[str], int | None]] = []

    for tid, acc in candidates.items():
        genres = _extract_tmdb_item_genres(section, acc.raw_item)
        genre_set = set(genres)
        if excluded_genres and (genre_set & excluded_genres):
            continue

        rel_year = _extract_tmdb_release_year(section, acc.raw_item)
        if prefs.year_from is not None and (rel_year is None or rel_year < prefs.year_from):
            continue
        if prefs.year_to is not None and (rel_year is None or rel_year > prefs.year_to):
            continue

        genre_bonus = 2.0 * len(genre_set & liked_set)
        total_score = acc.seed_sum + genre_bonus
        scored_candidates.append((total_score, tid, acc, genres, rel_year))

    # Sort and take top 100 for enrichment (ARCHITECTURE §8.6)
    scored_candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
    top_100 = scored_candidates[:TOP_ENRICH_LIMIT]

    # 4. Enrich top 100 via tmdb_external + IMDb ratings within remaining 3s budget
    enriched_ext: dict[int, tuple[str | None, bool]] = {}
    try:
        async with asyncio.timeout(1.0):
            for _, tid, _, _, _ in top_100:
                imdb_id, has_anime_kw = await resolve_tmdb_external(
                    session,
                    section,
                    tid,
                    tmdb_client=client,
                )
                enriched_ext[tid] = (imdb_id, bool(has_anime_kw))
    except TimeoutError:
        logger.warning(
            "ForYou %s enrichment hit 3s deadline; returning partially enriched results",
            section,
        )
        degraded = True
    except Exception as exc:
        logger.warning("ForYou %s enrichment error: %s", section, exc)
        degraded = True

    imdb_ids = [
        imdb_id for imdb_id, _ in enriched_ext.values() if imdb_id is not None
    ]
    imdb_map: dict[str, tuple[float, int]] = {}
    if imdb_ids:
        ir_rows = (
            await session.execute(
                select(ImdbRating.tconst, ImdbRating.rating, ImdbRating.votes).where(
                    ImdbRating.tconst.in_(imdb_ids)
                )
            )
        ).all()
        imdb_map = {
            str(tc): (float(rt), int(vt)) for tc, rt, vt in ir_rows
        }

    top_tids = [tid for _, tid, _, _, _ in top_100]
    existing_media: dict[int, uuid.UUID] = {}
    if top_tids:
        m_rows = (
            await session.execute(
                select(Media.tmdb_id, Media.id).where(
                    Media.kind == section,
                    Media.tmdb_id.in_(top_tids),
                )
            )
        ).all()
        existing_media = {int(tid): mid for tid, mid in m_rows if tid is not None}

    final_ranked: list[tuple[float, float, float, ForYouItem]] = []
    for total_score, tid, acc, genres, rel_year in top_100:
        ext_info = enriched_ext.get(tid)
        imdb_id = None
        has_anime_kw = False
        if ext_info is not None:
            imdb_id, has_anime_kw = ext_info
            if not filter_anime(
                acc.raw_item,
                override_action=overrides_map.get(tid),
                has_anime_keyword=has_anime_kw,
            ):
                continue

        imdb_rating: float | None = None
        imdb_votes: int | None = None
        if imdb_id and imdb_id in imdb_map:
            imdb_rating, imdb_votes = imdb_map[imdb_id]

        raw = acc.raw_item
        vote_avg_raw = raw.get("vote_average")
        vote_cnt_raw = raw.get("vote_count")
        tmdb_vote_avg = (
            float(vote_avg_raw)
            if isinstance(vote_avg_raw, (int, float)) and vote_avg_raw > 0
            else None
        )
        tmdb_vote_cnt = (
            int(vote_cnt_raw) if isinstance(vote_cnt_raw, (int, float)) else None
        )

        if not _passes_screen_min_score(
            prefs.min_score,
            imdb_rating=imdb_rating,
            tmdb_vote_average=tmdb_vote_avg,
            tmdb_vote_count=tmdb_vote_cnt,
        ):
            continue

        genre_bonus = total_score - acc.seed_sum
        logger.debug(
            "ForYou %s candidate tmdb_id=%d score=%.3f "
            "(seed_sum=%.2f, genre_bonus=%.2f, seeds=%s, imdb_rating=%s)",
            section,
            tid,
            total_score,
            acc.seed_sum,
            genre_bonus,
            acc.seed_ids,
            imdb_rating,
        )

        title = str(
            raw.get("title")
            or raw.get("name")
            or f"TMDB #{tid}"
        )
        poster_path = (
            str(raw["poster_path"])
            if isinstance(raw.get("poster_path"), str)
            else None
        )
        final_ranked.append(
            (
                total_score,
                imdb_rating if imdb_rating is not None else -1.0,
                tmdb_vote_avg if tmdb_vote_avg is not None else -1.0,
                ForYouItem(
                    media_id=existing_media.get(tid),
                    kind=section,
                    tmdb_id=tid,
                    title=title,
                    release_year=rel_year,
                    poster_path=poster_path,
                    genres=genres,
                    is_adult=False,
                    score=round(total_score, 4),
                    tmdb_vote_average=tmdb_vote_avg,
                    tmdb_vote_count=tmdb_vote_cnt,
                    imdb_rating=imdb_rating,
                    imdb_votes=imdb_votes,
                ),
            )
        )

    final_ranked.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    return (
        [item[3] for item in final_ranked[:TOP_RETURN_LIMIT]],
        degraded,
        len(succeeded_seeds),
    )


async def get_for_you_recommendations(
    session: AsyncSession,
    *,
    user: User,
    section: RecSectionLiteral,
    tmdb_client: TmdbApiClient | None = None,
) -> ForYouResponse:
    """Compute or return cached For You recommendations for `(user_id, section, data_version)`."""
    cache_key = (str(user.id), section, int(user.data_version))
    cached_entry = for_you_cache.get(cache_key)
    now_mono = time.monotonic()

    if isinstance(cached_entry, tuple) and len(cached_entry) == 2:
        cached_at, cached_resp = cached_entry
        if isinstance(cached_resp, ForYouResponse) and (
            not cached_resp.degraded or (now_mono - cached_at) < DEGRADED_CACHE_TTL_SECONDS
        ):
            return cached_resp

    prefs, show_adult = await _load_user_prefs_and_adult(session, user)
    seeds = await get_section_seeds(session, user.id, section)

    # Cold start (< 3 seeds) -> Starter picks (D-12, R44)
    if len(seeds) < MIN_SEEDS_FOR_PERSONAL:
        if section == "anime":
            in_lib, _, dismissed = await _get_user_anime_exclusions(session, user.id)
            items = await _build_anime_starter_picks(
                session,
                prefs=prefs.anime,
                show_adult=show_adult,
                excluded_anilist_ids=in_lib | dismissed,
            )
        else:
            in_lib_screen, dismissed_screen = await _get_user_screen_exclusions(
                session, user.id, section
            )
            sec_prefs = prefs.movie if section == "movie" else prefs.tv
            items = await _build_screen_starter_picks(
                session,
                user_id=user.id,
                section=section,
                prefs=sec_prefs,
                excluded_tmdb_ids=in_lib_screen | dismissed_screen,
                tmdb_client=tmdb_client,
            )

        resp = ForYouResponse(
            section=section,
            mode="starter",
            degraded=False,
            seeds_used=len(seeds),
            items=items,
        )
        for_you_cache.set(cache_key, (time.monotonic(), resp))
        return resp

    # Personal mode (>= 3 seeds)
    if section == "anime":
        in_lib, completed, dismissed = await _get_user_anime_exclusions(session, user.id)
        items = await _build_anime_personal_recommendations(
            session,
            seeds=seeds,
            prefs=prefs.anime,
            show_adult=show_adult,
            in_lib_ids=in_lib,
            completed_ids=completed,
            dismissed_ids=dismissed,
        )
        resp = ForYouResponse(
            section="anime",
            mode="personal",
            degraded=False,
            seeds_used=len(seeds),
            items=items,
        )
        for_you_cache.set(cache_key, (time.monotonic(), resp))
        return resp

    in_lib_screen, dismissed_screen = await _get_user_screen_exclusions(
        session, user.id, section
    )
    sec_prefs = prefs.movie if section == "movie" else prefs.tv
    items, degraded, seeds_used = await _build_screen_personal_recommendations(
        session,
        section=section,
        seeds=seeds,
        prefs=sec_prefs,
        excluded_tmdb_ids=in_lib_screen | dismissed_screen,
        tmdb_client=tmdb_client,
    )
    if degraded:
        logger.warning(
            "ForYou %s returned degraded=True for user=%s (seeds_used=%d/%d)",
            section,
            user.id,
            seeds_used,
            len(seeds),
        )
    resp = ForYouResponse(
        section=section,
        mode="personal",
        degraded=degraded,
        seeds_used=seeds_used,
        items=items,
    )
    for_you_cache.set(cache_key, (time.monotonic(), resp))
    return resp


# ---------------------------------------------------------------------------
# M6: Dismissals ("Not interested" + Undo in Settings, D-7 / R3 / R39)
# ---------------------------------------------------------------------------
async def dismiss_media(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: DismissalCreateRequest,
) -> DismissalItemResponse:
    """Create a RecDismissal row (creating only the `media` row if needed) and bump data_version."""
    now = datetime.now(UTC)

    if req.media_id is not None:
        media = await get_media_by_id(session, req.media_id)
        if media is None:
            raise LookupError(f"Media {req.media_id} not found.")
    elif req.kind == "anime" and req.anilist_id is not None:
        media = await get_or_create(
            session,
            kind="anime",
            anilist_id=req.anilist_id,
        )
    elif req.kind in ("movie", "tv") and req.tmdb_id is not None:
        media_id = await ensure_dismissal_media(session, req.kind, req.tmdb_id)
        media = await get_media_by_id(session, media_id)
        if media is None:
            raise LookupError(f"Media {media_id} not found.")
    else:
        raise ValueError("Invalid dismissal target.")

    existing = (
        await session.execute(
            select(RecDismissal).where(
                RecDismissal.user_id == user_id,
                RecDismissal.media_id == media.id,
            )
        )
    ).scalar_one_or_none()

    if existing is None:
        existing = RecDismissal(
            user_id=user_id,
            media_id=media.id,
            dismissed_at=now,
        )
        session.add(existing)
        await session.execute(
            update(User)
            .where(User.id == user_id)
            .values(data_version=User.data_version + 1)
        )
        await session.flush()

    return (await _hydrate_dismissals(session, [existing]))[0]


async def undismiss_media(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
) -> None:
    """Remove a RecDismissal row and increment users.data_version."""
    res = await session.execute(
        delete(RecDismissal).where(
            RecDismissal.user_id == user_id,
            RecDismissal.media_id == media_id,
        )
    )
    if getattr(res, "rowcount", 0) == 0:
        raise LookupError(f"Dismissal for media {media_id} not found.")

    await session.execute(
        update(User)
        .where(User.id == user_id)
        .values(data_version=User.data_version + 1)
    )
    await session.flush()


async def _hydrate_dismissals(
    session: AsyncSession,
    rows: Sequence[RecDismissal],
    *,
    tmdb_client: TmdbApiClient | None = None,
) -> list[DismissalItemResponse]:
    if not rows:
        return []

    media_ids = [r.media_id for r in rows]
    media_rows = (
        await session.execute(select(Media).where(Media.id.in_(media_ids)))
    ).scalars().all()
    media_map = {m.id: m for m in media_rows}

    anime_mids = [m.id for m in media_rows if m.kind == "anime"]
    movie_mids = [m.id for m in media_rows if m.kind == "movie"]
    tv_mids = [m.id for m in media_rows if m.kind == "tv"]

    anime_meta: dict[uuid.UUID, tuple[str, int | None, str | None]] = {}
    if anime_mids:
        a_rows = (
            await session.execute(
                select(
                    AnimeEntry.media_id,
                    AnimeEntry.title_english,
                    AnimeEntry.title_romaji,
                    AnimeEntry.title_native,
                    AnimeEntry.season_year,
                    AnimeEntry.cover_image,
                ).where(AnimeEntry.media_id.in_(anime_mids))
            )
        ).all()
        for mid, t_en, t_ro, t_na, s_yr, cov in a_rows:
            anime_meta[mid] = (
                t_en or t_ro or t_na or "Untitled Anime",
                s_yr,
                cov,
            )

    movie_meta: dict[uuid.UUID, tuple[str, int | None, str | None]] = {}
    if movie_mids:
        mv_rows = (
            await session.execute(
                select(
                    Movie.media_id,
                    Movie.title,
                    Movie.release_date,
                    Movie.poster_path,
                ).where(Movie.media_id.in_(movie_mids))
            )
        ).all()
        for mid, title, r_date, p_path in mv_rows:
            movie_meta[mid] = (title, r_date.year if r_date else None, p_path)

    show_meta: dict[uuid.UUID, tuple[str, int | None, str | None]] = {}
    if tv_mids:
        sh_rows = (
            await session.execute(
                select(
                    Show.media_id,
                    Show.name,
                    Show.first_air_date,
                    Show.poster_path,
                ).where(Show.media_id.in_(tv_mids))
            )
        ).all()
        for mid, name, f_date, p_path in sh_rows:
            show_meta[mid] = (name, f_date.year if f_date else None, p_path)

    out: list[DismissalItemResponse] = []
    for r in rows:
        m = media_map.get(r.media_id)
        if m is None:
            continue
        title = m.title or f"{m.kind.upper()} #{m.tmdb_id or m.anilist_id}"
        year = m.release_year
        poster: str | None = None

        if m.kind == "anime" and m.id in anime_meta:
            title, year, poster = anime_meta[m.id]
        elif m.kind == "movie" and m.id in movie_meta:
            title, year, poster = movie_meta[m.id]
        elif m.kind == "tv" and m.id in show_meta:
            title, year, poster = show_meta[m.id]
        elif m.kind in ("movie", "tv") and m.tmdb_id is not None:
            # Check 1-day tmdb_details_cache if not stored in movies/shows (ARCHITECTURE §6)
            cached = tmdb_details_cache.get((m.kind, m.tmdb_id))
            if isinstance(cached, dict):
                title = str(cached.get("title") or cached.get("name") or title)
                year = _extract_tmdb_release_year(m.kind, cached) or year  # type: ignore[arg-type]
                if isinstance(cached.get("poster_path"), str):
                    poster = str(cached["poster_path"])

        out.append(
            DismissalItemResponse(
                media_id=m.id,
                kind=cast(RecSectionLiteral, m.kind),
                tmdb_id=m.tmdb_id,
                anilist_id=m.anilist_id,
                title=title,
                release_year=year,
                poster_path=poster,
                dismissed_at=r.dismissed_at,
            )
        )
    return out


async def list_dismissals(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    limit: int = 100,
) -> list[DismissalItemResponse]:
    """List dismissed titles for `user_id` ordered by dismissed_at DESC."""
    stmt = (
        select(RecDismissal)
        .where(RecDismissal.user_id == user_id)
        .order_by(RecDismissal.dismissed_at.desc())
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    return await _hydrate_dismissals(session, rows)
