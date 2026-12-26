"""Live TMDB browsing and list assembly with anime segregation and server-side keyset cursors."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.anibridge import get_anibridge_mapped_show_ids
from app.core.errors import ValidationError
from app.screen.client import TMDB_MAX_PAGE, TmdbApiClient
from app.screen.imdb_discover import execute_imdb_discovery
from app.screen.imdb_enrichment import (
    match_imdb_ratings_by_title_and_year,
    parse_year,
)
from app.screen.live_params import (
    _build_tmdb_discover_params,
    _map_genre_names,
    decode_live_cursor,
    encode_live_cursor,
    is_raw_item_unreleased,
)
from app.screen.mix import MIX_SORT, MixedPool
from app.screen.schemas import (
    ScreenCardItem,
    ScreenPageResponse,
)
from app.screen.segregation import (
    batch_upsert_tmdb_externals,
    clean_imdb_id,
    extract_keywords_from_details,
    filter_anime,
    is_talk_show,
)
from app.tracking.queries import (
    fetch_excluded_screen_ids,
    fetch_user_library_status_maps,
)

logger = logging.getLogger(__name__)

LIVE_PAGE_SIZE = 20
LIVE_PAGE_DEADLINE_SECONDS = 4.5
MAX_UPSTREAM_PAGES_PER_REQUEST = 6
MAX_EXTERNAL_CONCURRENCY = 8

MOVIE_TITLE_TYPES: set[str] = {"movie", "tvMovie"}
TV_TITLE_TYPES: set[str] = {"tvSeries", "tvMiniSeries"}


async def assemble_live_page(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    *,
    query: str | None = None,
    mode: Literal["discover", "trending", "search"] = "discover",
    cursor: str | None = None,
    genre: str | Sequence[str] | None = None,
    excluded_genre: str | Sequence[str] | None = None,
    language: str | Sequence[str] | None = None,
    excluded_language: str | Sequence[str] | None = None,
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
    title_type: str | None = None,
    show_adult: bool = False,
) -> ScreenPageResponse:
    """Assemble a full page of up to 24 non-anime items on the server (ARCHITECTURE §6)."""
    start_monotonic = time.monotonic()
    if title_type:
        if kind == "movie" and title_type not in MOVIE_TITLE_TYPES:
            raise ValidationError("Invalid title_type for section", status_code=422)
        if kind == "tv" and title_type not in TV_TITLE_TYPES:
            raise ValidationError("Invalid title_type for section", status_code=422)

    # If filtering or sorting by IMDb metrics in Discover mode, query local IMDb dataset
    use_imdb_discovery = (
        mode == "discover"
        and not language
        and not excluded_language
        and (
            (bool(sort_by and sort_by.startswith("imdb_")))
            or (min_imdb_rating is not None and min_imdb_rating > 0)
            or (min_imdb_votes is not None and min_imdb_votes > 0)
            or (title_type is not None)
        )
    )

    excluded_tmdb_ids: set[int] = set()
    excluded_imdb_ids: set[str] = set()
    if user_id and exclude_statuses:
        excluded_tmdb_ids, excluded_imdb_ids = await fetch_excluded_screen_ids(
            session, user_id, kind, exclude_statuses
        )

    if use_imdb_discovery:
        return await execute_imdb_discovery(
            session,
            kind=kind,
            show_adult=show_adult,
            title_type=title_type,
            query=query,
            year_from=year_from,
            year_to=year_to,
            hide_unreleased=hide_unreleased,
            genre=genre,
            excluded_genre=excluded_genre,
            min_imdb_rating=min_imdb_rating,
            min_imdb_votes=min_imdb_votes,
            runtime_min=runtime_min,
            runtime_max=runtime_max,
            sort_by=sort_by,
            cursor=cursor,
            user_id=user_id,
            excluded_tmdb_ids=excluded_tmdb_ids,
            excluded_imdb_ids=excluded_imdb_ids,
            tmdb_client=tmdb_client,
            deadline_seconds=deadline_seconds,
        )

    start_page, start_idx = decode_live_cursor(cursor)
    import app.screen.service as screen_service

    client = tmdb_client or screen_service.get_tmdb_client()
    overrides = await screen_service.get_overrides_map(session, kind)
    semaphore = asyncio.Semaphore(MAX_EXTERNAL_CONCURRENCY)

    def remaining_time() -> float:
        return deadline_seconds - (time.monotonic() - start_monotonic)

    has_imdb_threshold = (
        min_imdb_rating is not None and min_imdb_rating > 0
    ) or (min_imdb_votes is not None and min_imdb_votes > 0)
    page_imdb_lookup: dict[str, tuple[float, int]] = {}
    page_title_year_lookup: dict[int, tuple[str, float, int]] = {}

    kept_raw: list[tuple[dict[str, Any], str | None]] = []
    seen_tmdb_ids: set[int] = set()
    current_page = start_page
    current_idx = start_idx
    pages_fetched = 0
    next_cursor: str | None = None

    language_set: set[str] | None = (
        {
            lang_code.strip().lower()
            for lang_code in ([language] if isinstance(language, str) else language)
            if lang_code and lang_code.strip()
        }
        if language
        else None
    )
    excluded_language_set: set[str] = (
        {
            lang_code.strip().lower()
            for lang_code in (
                [excluded_language]
                if isinstance(excluded_language, str)
                else excluded_language
            )
            if lang_code and lang_code.strip()
        }
        if excluded_language
        else set()
    )

    discover_params = (
        _build_tmdb_discover_params(
            kind,
            genre=genre,
            excluded_genre=excluded_genre,
            language=language,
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

    mixed = (
        MixedPool(client, kind, discover_params, cursor)
        if discover_params is not None and sort_by == MIX_SORT and not (query and query.strip())
        else None
    )
    cursor_at = mixed.cursor if mixed else encode_live_cursor

    today_iso = datetime.now(UTC).date().isoformat()

    while len(kept_raw) < LIVE_PAGE_SIZE and pages_fetched < MAX_UPSTREAM_PAGES_PER_REQUEST:
        rem = remaining_time()
        if rem <= 0:
            next_cursor = cursor_at(current_page, current_idx)
            break

        try:
            upstream_data = await asyncio.wait_for(
                mixed.fetch_block(current_page)
                if mixed
                else client.fetch_upstream_list_page(
                    kind,
                    query=query,
                    mode=mode,
                    page=current_page,
                    discover_params=discover_params,
                ),
                timeout=rem,
            )
        except TimeoutError:
            next_cursor = cursor_at(current_page, current_idx)
            break

        pages_fetched += 1
        results: list[dict[str, Any]] = upstream_data.get("results") or []
        total_pages = min(int(upstream_data.get("total_pages") or 1), TMDB_MAX_PAGE)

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
            if tmdb_id in excluded_tmdb_ids or tmdb_id in seen_tmdb_ids:
                continue
            orig_lang = str(item.get("original_language") or "").strip().lower()
            if orig_lang:
                if orig_lang in excluded_language_set:
                    continue
                if language_set is not None and orig_lang not in language_set:
                    continue
            elif language_set is not None:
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
        resolved_map = await screen_service.get_cached_tmdb_externals_map(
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
                imdb_id = clean_imdb_id(ext_ids.get("imdb_id") or details.get("imdb_id"))
                _, has_anime_kw = extract_keywords_from_details(details)
                return imdb_id, has_anime_kw

        http_tasks: dict[int, asyncio.Task[tuple[str | None, bool]]] = {
            tid: asyncio.create_task(_fetch_external_http(tid, details_map)) for tid in missing_ids
        }

        timed_out_in_page = False
        page_completed = True
        newly_resolved: list[tuple[int, str | None, bool]] = []
        batch_kept: list[tuple[int, dict[str, Any], str | None]] = []

        try:
            for idx_in_page, item in slice_items:
                tmdb_id = item.get("id")
                if not isinstance(tmdb_id, int):
                    current_idx = idx_in_page + 1
                    continue

                if tmdb_id in excluded_tmdb_ids or tmdb_id in seen_tmdb_ids:
                    current_idx = idx_in_page + 1
                    continue

                orig_lang = str(item.get("original_language") or "").strip().lower()
                if orig_lang:
                    if orig_lang in excluded_language_set:
                        current_idx = idx_in_page + 1
                        continue
                    if language_set is not None and orig_lang not in language_set:
                        current_idx = idx_in_page + 1
                        continue
                elif language_set is not None:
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
                        next_cursor = cursor_at(current_page, idx_in_page)
                        page_completed = False
                        break
                    task = http_tasks[tmdb_id]
                    try:
                        imdb_id, has_anime_kw = await asyncio.wait_for(
                            asyncio.shield(task), timeout=rem
                        )
                    except TimeoutError:
                        timed_out_in_page = True
                        next_cursor = cursor_at(current_page, idx_in_page)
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

                seen_tmdb_ids.add(tmdb_id)
                if has_imdb_threshold:
                    batch_kept.append((idx_in_page, item, imdb_id))
                else:
                    kept_raw.append((item, imdb_id))
                    if len(kept_raw) >= LIVE_PAGE_SIZE:
                        if current_idx < len(results):
                            next_cursor = cursor_at(current_page, current_idx)
                        elif current_page < total_pages:
                            next_cursor = cursor_at(current_page + 1, 0)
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
                await batch_upsert_tmdb_externals(session, kind, newly_resolved)
                await session.commit()

        if has_imdb_threshold and batch_kept:
            batch_imdb_ids = [
                iid for _, _, iid in batch_kept if iid and iid not in page_imdb_lookup
            ]
            if batch_imdb_ids:
                try:
                    fetched_imdb = await screen_service.get_imdb_ratings_by_tconsts(
                        session, batch_imdb_ids
                    )
                    page_imdb_lookup.update(fetched_imdb)
                except Exception as exc:
                    logger.warning("Failed get_imdb_ratings_by_tconsts: %s", exc)

            unmatched_batch = [
                it for _, it, iid in batch_kept if not iid or iid not in page_imdb_lookup
            ]
            if unmatched_batch:
                try:
                    fetched_ty = await match_imdb_ratings_by_title_and_year(
                        session, kind, unmatched_batch
                    )
                    page_title_year_lookup.update(fetched_ty)
                except Exception as exc:
                    logger.warning("Failed match_imdb_ratings_by_title_and_year: %s", exc)

            for b_idx, b_item, b_imdb_id in batch_kept:
                b_tid = int(b_item["id"])
                b_info = page_imdb_lookup.get(b_imdb_id) if b_imdb_id else None
                if b_info is None and b_tid in page_title_year_lookup:
                    fb_tc, fb_r, fb_v = page_title_year_lookup[b_tid]
                    b_imdb_id = b_imdb_id or fb_tc
                    b_info = (fb_r, fb_v)
                b_rat = b_info[0] if b_info else None
                b_vts = b_info[1] if b_info else None
                if min_imdb_rating is not None and (
                    b_rat is None or b_rat < min_imdb_rating
                ):
                    continue
                if min_imdb_votes is not None and (
                    b_vts is None or b_vts < min_imdb_votes
                ):
                    continue
                kept_raw.append((b_item, b_imdb_id))
                if len(kept_raw) >= LIVE_PAGE_SIZE:
                    if not timed_out_in_page:
                        next_idx = b_idx + 1
                        if next_idx < len(results):
                            next_cursor = cursor_at(current_page, next_idx)
                        elif current_page < total_pages:
                            next_cursor = cursor_at(current_page + 1, 0)
                        else:
                            next_cursor = None
                        page_completed = False
                    break

        if timed_out_in_page or len(kept_raw) >= LIVE_PAGE_SIZE:
            break

        if page_completed:
            if current_page >= total_pages:
                next_cursor = None
                break
            current_page += 1
            current_idx = 0
            if pages_fetched >= MAX_UPSTREAM_PAGES_PER_REQUEST:
                next_cursor = cursor_at(current_page, 0)
                break

    imdb_ids = [
        imdb_id for _, imdb_id in kept_raw if imdb_id and imdb_id not in page_imdb_lookup
    ]
    imdb_lookup: dict[str, tuple[float, int]] = dict(page_imdb_lookup)
    if imdb_ids:
        try:
            fetched_rem = await screen_service.get_imdb_ratings_by_tconsts(session, imdb_ids)
            imdb_lookup.update(fetched_rem)
        except Exception as exc:
            logger.warning("Failed get_imdb_ratings_by_tconsts: %s", exc)

    unmatched_raw_items = [
        it
        for it, iid in kept_raw
        if (not iid or iid not in imdb_lookup)
        and int(it["id"]) not in page_title_year_lookup
    ]
    title_year_lookup: dict[int, tuple[str, float, int]] = dict(page_title_year_lookup)
    if unmatched_raw_items:
        try:
            fetched_rem_ty = await match_imdb_ratings_by_title_and_year(
                session, kind, unmatched_raw_items
            )
            title_year_lookup.update(fetched_rem_ty)
        except Exception as exc:
            logger.warning("Failed match_imdb_ratings_by_title_and_year: %s", exc)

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
                release_year=parse_year(date_str),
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
        try:
            status_res = await fetch_user_library_status_maps(
                session, user_id, tmdb_ids=tmdb_ids, tmdb_kind=kind
            )
            status_map = status_res.get("by_tmdb_id", {})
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
