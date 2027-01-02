"""Person and actor credit queries with IMDb ratings and anime segregation."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from typing import Any, Literal, cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.anibridge import get_anibridge_mapped_show_ids
from app.screen.client import TmdbApiClient, TmdbNotFoundError, get_tmdb_client
from app.screen.imdb_enrichment import (
    get_imdb_ratings_by_tconsts,
    match_imdb_ratings_by_title_and_year,
    parse_year,
)
from app.screen.live_params import _map_genre_names
from app.screen.schemas import ActorCreditItem, PersonDetailResponse
from app.screen.segregation import (
    clean_imdb_id,
    filter_anime,
    get_cached_tmdb_externals_map,
    get_overrides_map,
    is_an_seg_2_fallback_anime,
    is_talk_show,
)
from app.tracking.queries import fetch_user_library_status_maps

logger = logging.getLogger(__name__)

_SELF_ROLES = {"self", "himself", "herself", "themselves", "archive footage", "guest"}


async def _get_user_screen_library_status_map(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    tmdb_ids: Sequence[int],
    user_id: uuid.UUID | None,
) -> dict[int, str]:
    """Return {tmdb_id: library_status} for tracked titles of the given kind."""
    if not user_id or not tmdb_ids:
        return {}
    res = await fetch_user_library_status_maps(
        session, user_id, tmdb_ids=tmdb_ids, tmdb_kind=kind
    )
    return cast(dict[int, str], res.get("by_tmdb_id") or {})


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
    imdb_id = clean_imdb_id(ext_ids.get("imdb_id") or details.get("imdb_id"))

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

    mapped_anime = await get_anibridge_mapped_show_ids(
        session, [cid for (k, cid) in dedup_credits if k == "tv"]
    )
    for cid in mapped_anime:
        if tv_overrides.get(cid) != "force_show":
            dedup_credits.pop(("tv", cid), None)

    movie_ids = [cid for (k, cid) in dedup_credits if k == "movie"]
    tv_ids = [cid for (k, cid) in dedup_credits if k == "tv"]

    movie_ext_map = await get_cached_tmdb_externals_map(session, "movie", movie_ids)
    tv_ext_map = await get_cached_tmdb_externals_map(session, "tv", tv_ids)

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
        await match_imdb_ratings_by_title_and_year(session, "movie", unmatched_movie_items)
        if unmatched_movie_items
        else {}
    )
    tv_title_year_map = (
        await match_imdb_ratings_by_title_and_year(session, "tv", unmatched_tv_items)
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
                release_year=parse_year(date_str),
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
