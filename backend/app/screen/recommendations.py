"""Lightweight hybrid seed + taste profile recommendation engine for Movies and TV Shows."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.anibridge import get_anibridge_mapped_show_ids
from app.core.cache import for_you_recs_cache
from app.screen.client import (
    TMDB_MOVIE_GENRES,
    TMDB_TV_GENRES,
    TmdbApiClient,
    TmdbApiError,
    get_tmdb_client,
)
from app.screen.imdb_enrichment import (
    get_imdb_ratings_by_tconsts,
    match_imdb_ratings_by_title_and_year,
    parse_year,
)
from app.screen.live_params import (
    _map_genre_names,
    is_raw_item_unreleased,
)
from app.screen.models import Movie, Show
from app.screen.schemas import ScreenRecommendationItem, ScreenRecommendationsResponse
from app.screen.segregation import (
    batch_upsert_tmdb_externals,
    clean_imdb_id,
    extract_keywords_from_details,
    filter_anime,
    get_cached_tmdb_externals_map,
    get_overrides_map,
    is_an_seg_2_fallback_anime,
    is_talk_show,
)
from app.tracking.queries import fetch_user_recommendation_profile, pick_lookup_seeds

logger = logging.getLogger(__name__)

MIN_REQUIRED_HISTORY = 3
MAX_UPSTREAM_SEEDS = 8
SEED_CONCURRENCY = 5
EXTERNAL_CONCURRENCY = 6
DEFAULT_DEADLINE_SECONDS = 4.5


def _invert_genre_map(kind: Literal["movie", "tv"]) -> dict[str, int]:
    src = TMDB_MOVIE_GENRES if kind == "movie" else TMDB_TV_GENRES
    return {name.lower(): gid for gid, name in src.items()}


async def get_screen_recommendations(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    *,
    user_id: uuid.UUID,
    limit: int = 20,
    tmdb_client: TmdbApiClient | None = None,
    deadline_seconds: float = DEFAULT_DEADLINE_SECONDS,
) -> ScreenRecommendationsResponse:
    """Compute hybrid seed + taste profile recommendations for Movies or TV Shows."""
    start_monotonic = time.monotonic()
    profile = await fetch_user_recommendation_profile(session, user_id, kind)

    if profile.eligible_count < MIN_REQUIRED_HISTORY or not profile.positive_seeds:
        return ScreenRecommendationsResponse(
            items=[],
            insufficient_history=True,
            min_required=MIN_REQUIRED_HISTORY,
            current_count=profile.eligible_count,
        )

    cache_key = f"{kind}:{user_id}:{profile.fingerprint}:{limit}"
    cached = for_you_recs_cache.get(cache_key)
    if isinstance(cached, ScreenRecommendationsResponse):
        return cached

    client = tmdb_client or get_tmdb_client()
    pos_seeds = profile.positive_seeds
    neg_ids = sorted(profile.negative_external_ids)
    seed_weight_by_id: dict[int, float] = {s.external_id: s.weight for s in pos_seeds}
    seed_title_by_id: dict[int, str] = {s.external_id: s.title for s in pos_seeds}
    profile_ids = list(dict.fromkeys([*(s.external_id for s in pos_seeds), *neg_ids]))

    # 1. Build genre taste profile from stored Movie / Show metadata
    if kind == "movie":
        stored_rows = (
            await session.execute(
                select(Movie.tmdb_id, Movie.title, Movie.genres).where(
                    Movie.tmdb_id.in_(profile_ids)
                )
            )
        ).all()
    else:
        stored_rows = (
            await session.execute(
                select(Show.tmdb_id, Show.name, Show.genres).where(
                    Show.tmdb_id.in_(profile_ids)
                )
            )
        ).all()

    genre_weights: dict[str, float] = defaultdict(float)
    neg_id_set = set(neg_ids)
    for tid, title_val, genres in stored_rows:
        tid_int = int(tid)
        if tid_int in seed_title_by_id and title_val:
            seed_title_by_id[tid_int] = str(title_val)
        delta = seed_weight_by_id.get(tid_int, 0.0)
        if tid_int in neg_id_set and delta == 0.0:
            delta = -0.5
        if delta != 0.0:
            for g in genres or []:
                genre_weights[str(g)] += delta

    # 2. Fetch TMDB recommendations for the seeds of the day with bounded concurrency + deadline
    upstream_seeds = pick_lookup_seeds(pos_seeds, MAX_UPSTREAM_SEEDS, profile.day)
    seed_sem = asyncio.Semaphore(SEED_CONCURRENCY)

    async def _fetch_seed_recs(seed_id: int) -> tuple[int, list[dict[str, Any]]]:
        async with seed_sem:
            try:
                remaining = deadline_seconds - (time.monotonic() - start_monotonic)
                if remaining <= 0.1:
                    return seed_id, []
                payload = await asyncio.wait_for(
                    client.fetch_recommendations(kind, seed_id, page=1),
                    timeout=min(2.5, max(0.2, remaining)),
                )
                results = payload.get("results") or []
                return seed_id, [r for r in results if isinstance(r, dict)]
            except (TmdbApiError, TimeoutError, Exception) as exc:
                logger.warning(
                    "TMDB recommendations failed for %s seed %s: %s", kind, seed_id, exc
                )
                return seed_id, []

    seed_results = await asyncio.gather(
        *(_fetch_seed_recs(s.external_id) for s in upstream_seeds)
    )

    raw_by_id: dict[int, dict[str, Any]] = {}
    seed_scores: dict[int, float] = defaultdict(float)
    seed_contribs: dict[int, dict[str, float]] = defaultdict(dict)

    for src_id, results in seed_results:
        s_weight = seed_weight_by_id.get(src_id, 1.0)
        s_title = seed_title_by_id.get(src_id) or f"#{src_id}"
        for item in results:
            cid = item.get("id")
            if not isinstance(cid, int) or cid <= 0:
                continue
            if cid in profile.all_library_external_ids or bool(item.get("adult")):
                continue
            if kind == "tv" and is_talk_show(item):
                continue
            raw_by_id.setdefault(cid, item)
            seed_scores[cid] += s_weight
            seed_contribs[cid][s_title] = seed_contribs[cid].get(s_title, 0.0) + s_weight

    # 3. Fallback discover supplement if seed recommendations are sparse
    if len(raw_by_id) < limit:
        genre_lookup = _invert_genre_map(kind)
        top_genre_ids: list[str] = []
        for g_name, w in sorted(genre_weights.items(), key=lambda kv: kv[1], reverse=True):
            if w <= 0:
                continue
            gid = genre_lookup.get(g_name.lower())
            if gid is not None:
                top_genre_ids.append(str(gid))
            if len(top_genre_ids) >= 3:
                break

        discover_params: dict[str, Any] = {
            "sort_by": "vote_average.desc",
            "vote_count.gte": 200,
        }
        if top_genre_ids:
            discover_params["with_genres"] = "|".join(top_genre_ids)

        remaining = deadline_seconds - (time.monotonic() - start_monotonic)
        if remaining > 0.2:
            try:
                disc_payload = await asyncio.wait_for(
                    client.fetch_upstream_list_page(
                        kind,
                        mode="discover",
                        page=1,
                        discover_params=discover_params,
                    ),
                    timeout=min(2.5, max(0.2, remaining)),
                )
                for item in disc_payload.get("results") or []:
                    if not isinstance(item, dict):
                        continue
                    cid = item.get("id")
                    if not isinstance(cid, int) or cid <= 0:
                        continue
                    if cid in profile.all_library_external_ids or bool(item.get("adult")):
                        continue
                    if kind == "tv" and is_talk_show(item):
                        continue
                    raw_by_id.setdefault(cid, item)
            except (TmdbApiError, TimeoutError, Exception) as exc:
                logger.warning("TMDB discover fallback failed for %s: %s", kind, exc)

    if not raw_by_id:
        empty_resp = ScreenRecommendationsResponse(
            items=[],
            insufficient_history=False,
            min_required=MIN_REQUIRED_HISTORY,
            current_count=profile.eligible_count,
        )
        for_you_recs_cache.set(cache_key, empty_resp)
        return empty_resp

    # 4. Anime segregation (overrides, AniBridge, AN-SEG-2, cached tmdb_external)
    overrides = await get_overrides_map(session, kind)
    all_cids = list(raw_by_id.keys())
    anibridge_ids: set[int] = set()
    if kind == "tv" and all_cids:
        anibridge_ids = await get_anibridge_mapped_show_ids(session, all_cids)

    prelim_filtered: list[dict[str, Any]] = []
    for cid in all_cids:
        item = raw_by_id[cid]
        ov = overrides.get(cid)
        is_mapped = cid in anibridge_ids
        if not filter_anime(
            item,
            override_action=ov,
            has_anime_keyword=False,
            is_anibridge_mapped=is_mapped,
        ):
            continue
        if ov != "force_show" and is_an_seg_2_fallback_anime(item):
            continue
        prelim_filtered.append(item)

    if not prelim_filtered:
        empty_resp = ScreenRecommendationsResponse(
            items=[],
            insufficient_history=False,
            min_required=MIN_REQUIRED_HISTORY,
            current_count=profile.eligible_count,
        )
        for_you_recs_cache.set(cache_key, empty_resp)
        return empty_resp

    prelim_ids = [int(it["id"]) for it in prelim_filtered]
    ext_map = await get_cached_tmdb_externals_map(session, kind, prelim_ids)

    # Filter out already-known anime keyword entries from tmdb_external cache
    after_cached_ext: list[dict[str, Any]] = []
    for item in prelim_filtered:
        cid = int(item["id"])
        ov = overrides.get(cid)
        if cid in ext_map:
            _, cached_anime_kw = ext_map[cid]
            if cached_anime_kw and ov != "force_show":
                continue
        after_cached_ext.append(item)

    # 5. Preliminary hybrid ranking before resolving missing tmdb_external rows
    def _prelim_score(item: dict[str, Any]) -> float:
        cid = int(item["id"])
        s_sc = seed_scores.get(cid, 0.0)
        gids = [int(g) for g in (item.get("genre_ids") or []) if isinstance(g, int)]
        g_names = _map_genre_names(kind, gids)
        g_sc = sum(genre_weights.get(g, 0.0) for g in g_names)
        va = float(item.get("vote_average") or 0.0)
        vc = float(item.get("vote_count") or 0.0)
        q_sc = (va / 10.0) * (vc / (vc + 100.0)) if vc > 0 else 0.0
        return s_sc + 0.35 * max(0.0, g_sc) + q_sc

    after_cached_ext.sort(key=_prelim_score, reverse=True)
    top_candidates = after_cached_ext[: limit + 10]

    # Resolve missing tmdb_external entries within remaining deadline (AN-SEG-1)
    missing_ext_ids = [
        int(it["id"])
        for it in top_candidates
        if int(it["id"]) not in ext_map and overrides.get(int(it["id"])) != "force_show"
    ]
    if missing_ext_ids and (deadline_seconds - (time.monotonic() - start_monotonic)) > 0.2:
        ext_sem = asyncio.Semaphore(EXTERNAL_CONCURRENCY)

        async def _resolve_ext(cid: int) -> tuple[int, str | None, bool] | None:
            async with ext_sem:
                remaining = deadline_seconds - (time.monotonic() - start_monotonic)
                if remaining <= 0.1:
                    return None
                try:
                    details = await asyncio.wait_for(
                        client.fetch_details(
                            kind,
                            cid,
                            append_to_response="external_ids,keywords",
                        ),
                        timeout=min(2.0, max(0.2, remaining)),
                    )
                    ext_ids = details.get("external_ids") or {}
                    imdb_id = clean_imdb_id(ext_ids.get("imdb_id"))
                    _, has_anime_kw = extract_keywords_from_details(details)
                    return cid, imdb_id, has_anime_kw
                except (TmdbApiError, TimeoutError, Exception) as exc:
                    logger.debug("External details check skipped for %s %s: %s", kind, cid, exc)
                    return None

        resolved_list = await asyncio.gather(*(_resolve_ext(cid) for cid in missing_ext_ids))
        to_upsert = [r for r in resolved_list if r is not None]
        if to_upsert:
            await batch_upsert_tmdb_externals(session, kind, to_upsert)
            for cid, imdb_id, has_anime_kw in to_upsert:
                ext_map[cid] = (imdb_id, has_anime_kw)

    # Only titles whose keywords are known, so that no anime slips through (AN-SEG-1)
    final_raw: list[dict[str, Any]] = []
    has_unchecked = False
    for rank, item in enumerate(after_cached_ext):
        cid = int(item["id"])
        if overrides.get(cid) != "force_show":
            if cid not in ext_map:
                has_unchecked = has_unchecked or rank < len(top_candidates)
                continue
            if ext_map[cid][1]:
                continue
        final_raw.append(item)

    if not final_raw:
        empty_resp = ScreenRecommendationsResponse(
            items=[],
            insufficient_history=False,
            min_required=MIN_REQUIRED_HISTORY,
            current_count=profile.eligible_count,
        )
        if not has_unchecked:
            for_you_recs_cache.set(cache_key, empty_resp)
        return empty_resp

    # 6. Full normalized hybrid scoring
    raw_seed_map: dict[int, float] = {}
    raw_genre_map: dict[int, float] = {}
    matched_genres_map: dict[int, list[tuple[str, float]]] = {}

    for item in final_raw:
        cid = int(item["id"])
        raw_seed_map[cid] = seed_scores.get(cid, 0.0)
        gids = [int(g) for g in (item.get("genre_ids") or []) if isinstance(g, int)]
        g_names = _map_genre_names(kind, gids)
        g_score = 0.0
        matches: list[tuple[str, float]] = []
        for g_name in g_names:
            gw = genre_weights.get(g_name, 0.0)
            if gw > 0:
                g_score += gw
                matches.append((g_name, gw))
            elif gw < 0:
                g_score += 0.5 * gw
        raw_genre_map[cid] = max(0.0, g_score)
        matches.sort(key=lambda pair: pair[1], reverse=True)
        matched_genres_map[cid] = matches

    max_seed = max(raw_seed_map.values(), default=0.0)
    max_genre = max(raw_genre_map.values(), default=0.0)

    scored_entries: list[tuple[float, float, int, dict[str, Any], str]] = []
    for item in final_raw:
        cid = int(item["id"])
        norm_seed = (raw_seed_map[cid] / max_seed) if max_seed > 0 else 0.0
        norm_genre = (raw_genre_map[cid] / max_genre) if max_genre > 0 else 0.0
        va = float(item.get("vote_average") or 0.0)
        vc = float(item.get("vote_count") or 0.0)
        quality = (va / 10.0) * (vc / (vc + 100.0)) if vc > 0 else 0.0
        quality = min(1.0, max(0.0, quality))

        final_score = 0.55 * norm_seed + 0.30 * norm_genre + 0.15 * quality

        contribs = seed_contribs.get(cid)
        if contribs:
            top_seed_titles = [
                st for st, _ in sorted(contribs.items(), key=lambda kv: kv[1], reverse=True)[:2]
            ]
            if len(top_seed_titles) == 1:
                reason = f"Because you liked {top_seed_titles[0]}"
            else:
                reason = f"Because you liked {top_seed_titles[0]} & {top_seed_titles[1]}"
        else:
            top_g = [g for g, _ in matched_genres_map.get(cid, [])[:2]]
            reason = f"Matches your taste: {', '.join(top_g)}" if top_g else "Matches your taste"

        scored_entries.append(
            (final_score, float(item.get("popularity") or 0.0), cid, item, reason)
        )

    scored_entries.sort(key=lambda e: (-e[0], -e[1], e[2]))
    top_entries = scored_entries[:limit]

    # 7. Enrich top items with IMDb ratings
    top_imdb_ids = [
        ext_map[cid][0]
        for _, _, cid, _, _ in top_entries
        if cid in ext_map and ext_map[cid][0]
    ]
    imdb_lookup = (
        await get_imdb_ratings_by_tconsts(session, [iid for iid in top_imdb_ids if iid])
        if top_imdb_ids
        else {}
    )

    unmatched_items = [
        item
        for _, _, cid, item, _ in top_entries
        if cid not in ext_map or not ext_map[cid][0] or ext_map[cid][0] not in imdb_lookup
    ]
    title_year_lookup = (
        await match_imdb_ratings_by_title_and_year(session, kind, unmatched_items)
        if unmatched_items
        else {}
    )

    today_iso = datetime.now(UTC).date().isoformat()
    cards: list[ScreenRecommendationItem] = []
    for _, _, cid, item, reason in top_entries:
        title = str(item.get("title") if kind == "movie" else item.get("name") or "Untitled")
        date_str = item.get("release_date") if kind == "movie" else item.get("first_air_date")
        genre_ids = [int(g) for g in (item.get("genre_ids") or []) if isinstance(g, int)]

        imdb_id = ext_map[cid][0] if cid in ext_map else None
        imdb_info = imdb_lookup.get(imdb_id) if imdb_id else None
        if imdb_info is None and cid in title_year_lookup:
            fb_tconst, fb_rat, fb_vts = title_year_lookup[cid]
            imdb_id = imdb_id or fb_tconst
            imdb_info = (fb_rat, fb_vts)

        cards.append(
            ScreenRecommendationItem(
                kind=kind,
                tmdb_id=cid,
                imdb_id=imdb_id,
                title=title,
                release_year=parse_year(date_str if isinstance(date_str, str) else None),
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
                in_library=False,
                library_status=None,
                reason=reason,
            )
        )

    response = ScreenRecommendationsResponse(
        items=cards,
        insufficient_history=False,
        min_required=MIN_REQUIRED_HISTORY,
        current_count=profile.eligible_count,
    )
    if not has_unchecked:  # otherwise the next visit checks the rest
        for_you_recs_cache.set(cache_key, response)
    return response
