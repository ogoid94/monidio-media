"""IMDb discover keyset pagination and local catalog queries (M5/D-10)."""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, cast

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.anibridge import AniBridgeMapping
from app.core.errors import ValidationError
from app.core.pagination import (
    decode_cursor,
    decode_number,
    encode_cursor,
    shuffle_key,
    shuffle_order,
    shuffle_seed,
)
from app.screen.client import TmdbApiClient
from app.screen.mix import MIX_POOL_SIZE, MIX_SORT
from app.screen.models import (
    ImdbTitle,
    ImdbTmdbMap,
    Movie,
    Show,
    TmdbExternal,
)
from app.screen.posters import NEGATIVE_CACHE_TTL_DAYS, resolve_imdb_posters_with_status
from app.screen.schemas import (
    ImdbPosterItem,
    ScreenCardItem,
    ScreenPageResponse,
)
from app.screen.segregation import get_overrides_map, map_tmdb_genre_to_imdb
from app.tracking.queries import fetch_user_library_status_maps

logger = logging.getLogger(__name__)

LIVE_PAGE_SIZE = 24
IMDB_BATCH_SIZE = 32
MAX_IMDB_BATCHES = 5
DEFAULT_IMDB_DEADLINE_SECONDS = 4.5


def encode_imdb_cursor(
    sort_field: str,
    sort_dir: str,
    sort_val: Any,
    tconst: str,
    *,
    seed: int | None = None,
) -> str:
    """Encode keyset cursor on (sort_value, tconst)."""
    serialized_val: Any = str(sort_val) if isinstance(sort_val, Decimal) else sort_val
    payload = {"s": sort_field, "d": sort_dir, "v": serialized_val, "id": tconst}
    if seed is not None:
        payload["seed"] = seed
    return encode_cursor(payload)


def decode_imdb_cursor(cursor: str) -> tuple[str, str, Any, str]:
    """Decode keyset cursor into (sort_field, sort_dir, sort_val, tconst)."""
    try:
        data = decode_cursor(cursor, required_keys=("id",), error_status_code=400)
        return (
            str(data.get("s", "wr")),
            str(data.get("d", "desc")),
            data.get("v"),
            str(data["id"]),
        )
    except Exception as exc:
        raise ValidationError(f"Invalid IMDb pagination cursor: {cursor}", status_code=400) from exc


def _coerce_imdb_cursor_value(sort_field: str, raw_val: Any) -> Any:
    if raw_val is None:
        return None
    if sort_field in ("wr", "rating"):
        return decode_number(raw_val, Decimal)
    if sort_field in ("votes", "year", "runtime"):
        return decode_number(raw_val, int)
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


async def execute_imdb_discovery(
    session: AsyncSession,
    *,
    kind: Literal["movie", "tv"],
    show_adult: bool,
    title_type: str | None,
    query: str | None,
    year_from: int | None,
    year_to: int | None,
    hide_unreleased: bool,
    genre: str | Sequence[str] | None,
    excluded_genre: str | Sequence[str] | None,
    min_imdb_rating: float | None,
    min_imdb_votes: int | None,
    runtime_min: int | None,
    runtime_max: int | None,
    sort_by: str | None,
    cursor: str | None,
    user_id: uuid.UUID | None,
    excluded_tmdb_ids: set[int],
    excluded_imdb_ids: set[str],
    tmdb_client: TmdbApiClient | None = None,
    deadline_seconds: float = DEFAULT_IMDB_DEADLINE_SECONDS,
    now: datetime | None = None,
) -> ScreenPageResponse:
    """Execute local SQL-based discovery against imdb_titles with keyset pagination."""
    start_monotonic = time.monotonic()
    current_time = now or datetime.now(UTC)
    neg_cutoff = current_time - timedelta(days=NEGATIVE_CACHE_TTL_DAYS)

    stmt_imdb = select(ImdbTitle).where(ImdbTitle.section == kind)
    if not show_adult:
        stmt_imdb = stmt_imdb.where(ImdbTitle.is_adult.is_(False))
    if title_type:
        stmt_imdb = stmt_imdb.where(ImdbTitle.title_type == title_type)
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
        cur_yr = current_time.year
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
                        sa.any_(ImdbTitle.genres) == mapped[0]
                    )
                elif len(mapped) > 1:
                    stmt_imdb = stmt_imdb.where(
                        sa.or_(*(sa.any_(ImdbTitle.genres) == m for m in mapped))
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
                        ~(sa.any_(ImdbTitle.genres) == m)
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

    anime_tmdb_crit: list[Any] = [ImdbTmdbMap.is_anime.is_(True)]
    if force_show_tmdb_ids:
        anime_tmdb_crit.append(
            sa.or_(
                ImdbTmdbMap.tmdb_id.is_(None),
                ~ImdbTmdbMap.tmdb_id.in_(list(force_show_tmdb_ids)),
            )
        )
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
                AniBridgeMapping.source_provider == "tmdb_show",
                AniBridgeMapping.source_id,
            ),
            else_=AniBridgeMapping.target_id,
        )
        ab_conds = [
            sa.or_(
                AniBridgeMapping.source_provider == "tmdb_show",
                AniBridgeMapping.target_provider == "tmdb_show",
            )
        ]
        if force_show_tmdb_ids:
            ab_conds.append(~ab_case.in_(list(force_show_tmdb_ids)))
        anibridge_show_ids_subq = select(ab_case).where(sa.and_(*ab_conds))
        stmt_imdb = stmt_imdb.where(
            ~ImdbTitle.tconst.in_(
                select(ImdbTmdbMap.tconst).where(
                    ImdbTmdbMap.tmdb_kind == kind,
                    ImdbTmdbMap.tmdb_id.in_(anibridge_show_ids_subq),
                )
            )
        )

    if force_hide_tmdb_ids:
        stmt_imdb = stmt_imdb.where(
            ~ImdbTitle.tconst.in_(
                select(ImdbTmdbMap.tconst).where(
                    ImdbTmdbMap.tmdb_kind == kind,
                    ImdbTmdbMap.tmdb_id.in_(list(force_hide_tmdb_ids)),
                )
            )
        )

    stmt_imdb = stmt_imdb.where(
        ~ImdbTitle.tconst.in_(
            select(ImdbTmdbMap.tconst).where(
                sa.or_(
                    sa.and_(
                        ImdbTmdbMap.tmdb_id.is_(None),
                        ImdbTmdbMap.checked_at >= neg_cutoff,
                    ),
                    sa.and_(
                        ImdbTmdbMap.tmdb_id.is_not(None),
                        ImdbTmdbMap.tmdb_kind != kind,
                    ),
                )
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
    sort_c: Any = col_map.get(sort_fld, ImdbTitle.wr)
    attr_name = {
        "wr": "wr",
        "votes": "votes",
        "rating": "rating",
        "year": "start_year",
        "title": "primary_title",
        "runtime": "runtime_min",
    }.get(sort_fld, "wr")

    seed: int | None = None
    if sort_by == MIX_SORT and not (query and query.strip()):
        # The filters decide what is good enough, so the pool is simply the best known matches
        seed = shuffle_seed(cursor)
        pool = (
            stmt_imdb.with_only_columns(ImdbTitle.tconst)
            .order_by(ImdbTitle.votes.desc(), ImdbTitle.tconst.asc())
            .limit(MIX_POOL_SIZE)
            .subquery()
        )
        stmt_imdb = select(ImdbTitle).where(ImdbTitle.tconst.in_(select(pool.c.tconst)))
        sort_fld, sort_dir = MIX_SORT, "asc"
        sort_c = shuffle_order(seed, ImdbTitle.tconst)

    def sort_value(row: ImdbTitle) -> Any:
        return shuffle_key(seed, row.tconst) if seed is not None else getattr(row, attr_name)

    has_cursor = False
    current_cursor_val: Any = None
    current_cursor_tconst = ""
    if cursor:
        c_sort, c_dir, raw_val, c_tconst = decode_imdb_cursor(cursor)
        if c_sort != sort_fld or c_dir != sort_dir:
            raise ValidationError(
                "IMDb pagination cursor sort does not match request sort.",
                status_code=400,
            )
        has_cursor = True
        current_cursor_val = _coerce_imdb_cursor_value(sort_fld, raw_val)
        current_cursor_tconst = c_tconst

    kept_rows: list[tuple[ImdbTitle, ImdbPosterItem]] = []
    batches_fetched = 0
    exhausted = False
    last_consumed_row: ImdbTitle | None = None

    while len(kept_rows) < LIVE_PAGE_SIZE and batches_fetched < MAX_IMDB_BATCHES:
        batch_stmt = stmt_imdb
        if has_cursor:
            batch_stmt = _apply_imdb_keyset(
                batch_stmt,
                sort_c,
                current_cursor_val,
                current_cursor_tconst,
                sort_dir=cast(Literal["asc", "desc"], sort_dir),
            )

        if sort_dir == "asc":
            batch_stmt = batch_stmt.order_by(sort_c.asc().nulls_last(), ImdbTitle.tconst.asc())
        else:
            batch_stmt = batch_stmt.order_by(sort_c.desc().nulls_last(), ImdbTitle.tconst.asc())

        batch_stmt = batch_stmt.limit(IMDB_BATCH_SIZE + 1)
        raw_res = list((await session.execute(batch_stmt)).scalars().all())
        batches_fetched += 1
        if not raw_res:
            exhausted = True
            break

        batch_has_more = len(raw_res) > IMDB_BATCH_SIZE
        batch = raw_res[:IMDB_BATCH_SIZE]

        resolved_map, failed_tconsts = await resolve_imdb_posters_with_status(
            session,
            [r.tconst for r in batch],
            section=kind,
            tmdb_client=tmdb_client,
            now=current_time,
            deadline=start_monotonic + deadline_seconds if deadline_seconds > 0 else None,
        )

        for idx, row in enumerate(batch):
            last_consumed_row = row
            poster_info = resolved_map.get(row.tconst)
            lookup_failed = row.tconst in failed_tconsts

            if poster_info is not None and poster_info.is_anime:
                continue
            if (poster_info is None or poster_info.tmdb_id is None) and not lookup_failed:
                continue
            if (
                poster_info is not None
                and poster_info.tmdb_id is not None
                and (
                    poster_info.tmdb_id in excluded_tmdb_ids
                    or ov_map.get(poster_info.tmdb_id) == "force_hide"
                )
            ):
                continue

            kept_rows.append((row, poster_info or ImdbPosterItem(tconst=row.tconst)))
            if len(kept_rows) >= LIVE_PAGE_SIZE:
                if idx + 1 >= len(batch) and not batch_has_more:
                    exhausted = True
                break

        if len(kept_rows) >= LIVE_PAGE_SIZE:
            break
        if not batch_has_more:
            exhausted = True
            break

        assert last_consumed_row is not None
        has_cursor = True
        current_cursor_val = sort_value(last_consumed_row)
        current_cursor_tconst = last_consumed_row.tconst

        if deadline_seconds > 0 and (time.monotonic() - start_monotonic) >= deadline_seconds:
            break

    next_cursor: str | None = None
    if not exhausted and last_consumed_row is not None:
        next_cursor = encode_imdb_cursor(
            sort_fld,
            sort_dir,
            sort_value(last_consumed_row),
            last_consumed_row.tconst,
            seed=seed,
        )

    imdb_cards: list[ScreenCardItem] = []
    if kept_rows:
        tconsts = [row.tconst for row, _ in kept_rows]
        stored_tmdb_scores: dict[str, float] = {}
        if any(p.tmdb_vote_average is None for _, p in kept_rows):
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

        cur_year = current_time.year
        for row, poster_info in kept_rows:
            tmdb_vote_avg = (
                poster_info.tmdb_vote_average
                if poster_info.tmdb_vote_average is not None
                else stored_tmdb_scores.get(row.tconst)
            )
            imdb_cards.append(
                ScreenCardItem(
                    kind=kind,
                    tmdb_id=poster_info.tmdb_id if poster_info.tmdb_id else 0,
                    imdb_id=row.tconst,
                    title=row.primary_title,
                    release_year=row.start_year,
                    release_date=(
                        f"{row.start_year}-01-01" if row.start_year else None
                    ),
                    is_unreleased=bool(row.start_year and row.start_year > cur_year),
                    overview=None,
                    poster_path=poster_info.poster_path,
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
            if valid_tids or valid_iids:
                try:
                    status_res = await fetch_user_library_status_maps(
                        session,
                        user_id,
                        tmdb_ids=valid_tids,
                        imdb_ids=valid_iids,
                        tmdb_kind=kind,
                    )
                    tmdb_status_map = status_res.get("by_tmdb_id", {})
                    imdb_status_map = status_res.get("by_imdb_id", {})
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
