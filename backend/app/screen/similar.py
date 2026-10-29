"""Similar and recommended title enrichment for screen details."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.anibridge import get_anibridge_mapped_show_ids
from app.screen.imdb_enrichment import (
    _match_imdb_ratings_by_title_and_year,
    _parse_year,
    get_imdb_ratings_by_tconsts,
)
from app.screen.live_params import (
    _map_genre_names,
    is_raw_item_unreleased,
    is_talk_show,
)
from app.screen.person import _get_user_screen_library_status_map
from app.screen.schemas import ScreenCardItem
from app.screen.segregation import (
    _get_cached_tmdb_externals_map,
    filter_anime,
    is_an_seg_2_fallback_anime,
)

logger = logging.getLogger(__name__)

MAX_SIMILAR_ITEMS = 12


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
