"""Movie, show, and season detail queries enriched with IMDb ratings and TMDB metadata."""

from __future__ import annotations

import logging
import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.anibridge import (
    get_anibridge_anilist_id_for_tmdb,
)
from app.catalog.service import get_or_create as catalog_get_or_create
from app.screen.client import TmdbApiClient, get_tmdb_client
from app.screen.imdb_enrichment import (
    _match_imdb_ratings_by_title_and_year,
    _parse_year,
    get_episode_imdb_ratings,
    get_imdb_ratings_by_tconsts,
)
from app.screen.live_params import (
    extract_youtube_trailer_url,
)
from app.screen.mdblist import MdblistClient, get_mdblist_client
from app.screen.models import ImdbEpisode, ImdbRating
from app.screen.schemas import (
    CastMemberItem,
    CollectionMovieItem,
    CrewMemberItem,
    EpisodeItem,
    MovieCollectionItem,
    MovieDetailResponse,
    ProductionCompanyItem,
    SeasonDetailResponse,
    SeasonSummaryItem,
    ShowDetailResponse,
)
from app.screen.segregation import (
    _clean_imdb_id,
    _get_cached_tmdb_externals_map,
    _upsert_tmdb_external,
    extract_credit_stingers,
    extract_keywords_from_details,
    filter_anime,
    get_overrides_map,
)
from app.screen.similar import (
    _extract_and_enrich_similar_items,
)

logger = logging.getLogger(__name__)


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


async def get_movie_detail(
    session: AsyncSession,
    tmdb_id: int,
    *,
    user_id: uuid.UUID | None = None,
    tmdb_client: TmdbApiClient | None = None,
    include_mdblist: bool = True,
    mdblist_client: MdblistClient | None = None,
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
    await session.commit()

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
            parts_raw: list[dict[str, Any]] = []
            for p in col_data.get("parts") or []:
                if isinstance(p, dict) and isinstance(p.get("id"), int):
                    p_tid = int(p["id"])
                    p_ov = overrides.get(p_tid)
                    if filter_anime(p, override_action=p_ov, has_anime_keyword=False):
                        parts_raw.append(p)

            col_candidate_ids = [int(p["id"]) for p in parts_raw]
            col_ext_map = (
                await _get_cached_tmdb_externals_map(session, "movie", col_candidate_ids)
                if col_candidate_ids
                else {}
            )
            col_imdb_ids: list[str] = []
            part_imdb_id_map: dict[int, str] = {}
            for p in parts_raw:
                pid = int(p["id"])
                if pid in col_ext_map:
                    cached_imdb, _ = col_ext_map[pid]
                    if cached_imdb:
                        col_imdb_ids.append(cached_imdb)
                        part_imdb_id_map[pid] = cached_imdb

            col_imdb_lookup = (
                await get_imdb_ratings_by_tconsts(session, col_imdb_ids)
                if col_imdb_ids
                else {}
            )
            unmatched_parts = [
                p
                for p in parts_raw
                if p["id"] not in part_imdb_id_map
                or part_imdb_id_map[p["id"]] not in col_imdb_lookup
            ]
            col_title_year_lookup = (
                await _match_imdb_ratings_by_title_and_year(session, "movie", unmatched_parts)
                if unmatched_parts
                else {}
            )

            parts: list[CollectionMovieItem] = []
            for p in parts_raw:
                p_tid = int(p["id"])
                p_date = p.get("release_date") or None
                part_imdb_score: float | None = None
                if p_tid in part_imdb_id_map and part_imdb_id_map[p_tid] in col_imdb_lookup:
                    part_imdb_score = col_imdb_lookup[part_imdb_id_map[p_tid]][0]
                elif p_tid in col_title_year_lookup:
                    part_imdb_score = col_title_year_lookup[p_tid][1]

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
                        imdb_rating=part_imdb_score,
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
                overview=None,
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

    external_ratings = (
        await (mdblist_client or get_mdblist_client()).fetch_ratings("movie", tmdb_id)
        if include_mdblist
        else []
    )

    return MovieDetailResponse(
        media_id=media_row.id,
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        title=str(details.get("title") or "Untitled"),
        original_title=details.get("original_title"),
        tagline=details.get("tagline"),
        overview=details.get("overview"),
        release_date=rel_date,
        release_year=rel_year,
        runtime=details.get("runtime"),
        status=details.get("status"),
        budget=details.get("budget"),
        revenue=details.get("revenue"),
        genres=genres,
        countries=countries,
        production_companies=prod_companies,
        production_countries=prod_countries,
        spoken_languages=spoken_langs,
        has_during_credits=has_during_credits,
        has_after_credits=has_after_credits,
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
        external_ratings=external_ratings,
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
    include_mdblist: bool = True,
    mdblist_client: MdblistClient | None = None,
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
    await session.commit()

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

    external_ratings = (
        await (mdblist_client or get_mdblist_client()).fetch_ratings("tv", tmdb_id)
        if include_mdblist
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
        external_ratings=external_ratings,
        trailer_url=extract_youtube_trailer_url(details),
        seasons=seasons,
        cast=cast_items,
        creators=creators,
        similar=similar_cards,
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
        session,
        tmdb_id,
        tmdb_client=tmdb_client,
        include_similar=False,
        include_mdblist=False,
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
