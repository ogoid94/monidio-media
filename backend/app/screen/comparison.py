"""TMDB show, season, and episode comparison bundle for AniBridge."""

from __future__ import annotations

import asyncio
import logging
from datetime import date
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.screen.client import TmdbApiClient, get_tmdb_client
from app.screen.live_params import extract_youtube_trailer_url
from app.screen.models import ImdbEpisode, ImdbRating, Show, TmdbExternal

logger = logging.getLogger(__name__)


async def fetch_tmdb_episode_dates(
    client: TmdbApiClient,
    tmdb_id: int,
    *,
    from_date: date,
) -> dict[tuple[int, int], tuple[str, str | None]]:
    """Return {(season, episode): (air_date, name)} of a TMDB show, without the database.

    A show that ended before `from_date` is skipped without loading its seasons.
    """
    show = await client.fetch_details("tv", tmdb_id, append_to_response="external_ids,videos")
    last_air_date = show.get("last_air_date")
    if (
        last_air_date
        and last_air_date < from_date.isoformat()
        and not show.get("next_episode_to_air")
    ):
        return {}
    seasons = [
        s["season_number"] for s in show.get("seasons") or [] if s.get("season_number") is not None
    ]
    details = await asyncio.gather(
        *(client.fetch_season_details(tmdb_id, number) for number in seasons),
        return_exceptions=True,
    )
    return {
        (number, ep["episode_number"]): (ep["air_date"], ep.get("name"))
        for number, detail in zip(seasons, details, strict=True)
        if not isinstance(detail, BaseException)
        for ep in detail.get("episodes") or []
        if ep.get("air_date") and ep.get("episode_number")
    }


async def get_tmdb_show_seasons_for_comparison(
    session: AsyncSession,
    tmdb_id: int,
    *,
    tmdb_client: TmdbApiClient | None = None,
) -> dict[str, Any] | None:
    """Fetch read-only TMDB show, season, and episode metadata for AniBridge comparison.

    Does not apply anime exclusion (AN-SEG-1) and does not persist rows to `shows`.
    Enriches show, season, and episode ratings from TMDB and local IMDb tables.
    """
    client = tmdb_client or get_tmdb_client()
    raw_show: dict[str, Any] | None = None
    try:
        raw_show = await client.fetch_details(
            "tv",
            tmdb_id,
            append_to_response="external_ids,videos",
        )
    except Exception as exc:
        logger.warning(
            "TMDB TV comparison lookup failed for tmdb_id=%d: %s",
            tmdb_id,
            exc,
        )
        raw_show = None

    stored_show = (
        await session.execute(select(Show).where(Show.tmdb_id == tmdb_id))
    ).scalar_one_or_none()

    if not isinstance(raw_show, dict) and stored_show is None:
        return None

    # 1. Extract show-level fields & external_ids
    if isinstance(raw_show, dict):
        name = str(
            raw_show.get("name")
            or (stored_show.name if stored_show else f"TMDB #{tmdb_id}")
        )
        poster_path = (
            str(raw_show["poster_path"])
            if isinstance(raw_show.get("poster_path"), str)
            else (stored_show.poster_path if stored_show else None)
        )
        backdrop_path = (
            str(raw_show["backdrop_path"])
            if isinstance(raw_show.get("backdrop_path"), str)
            else (stored_show.backdrop_path if stored_show else None)
        )
        first_air_date = (
            str(raw_show["first_air_date"])
            if raw_show.get("first_air_date")
            else (
                stored_show.first_air_date.isoformat()
                if stored_show and stored_show.first_air_date
                else None
            )
        )
        raw_vote_avg = raw_show.get("vote_average")
        tmdb_vote_average: float | None = (
            round(float(raw_vote_avg), 1)
            if isinstance(raw_vote_avg, (int, float, Decimal)) and float(raw_vote_avg) > 0
            else (
                round(float(stored_show.vote_average), 1)
                if stored_show and stored_show.vote_average is not None
                else None
            )
        )
        raw_vote_cnt = raw_show.get("vote_count")
        tmdb_vote_count: int | None = (
            int(raw_vote_cnt)
            if isinstance(raw_vote_cnt, int) and raw_vote_cnt >= 0
            else (stored_show.vote_count if stored_show else None)
        )
        ext_ids_raw = raw_show.get("external_ids")
        ext_ids: dict[str, Any] = (
            cast(dict[str, Any], ext_ids_raw)
            if isinstance(ext_ids_raw, dict)
            else {}
        )
        raw_imdb_id = ext_ids.get("imdb_id") or raw_show.get("imdb_id")
        imdb_id: str | None = (
            str(raw_imdb_id).strip()
            if isinstance(raw_imdb_id, str) and str(raw_imdb_id).strip()
            else (stored_show.imdb_id if stored_show else None)
        )
    else:
        assert stored_show is not None
        name = stored_show.name
        poster_path = stored_show.poster_path
        backdrop_path = stored_show.backdrop_path
        first_air_date = (
            stored_show.first_air_date.isoformat()
            if stored_show.first_air_date
            else None
        )
        tmdb_vote_average = (
            round(float(stored_show.vote_average), 1)
            if stored_show.vote_average is not None
            else None
        )
        tmdb_vote_count = stored_show.vote_count
        imdb_id = stored_show.imdb_id

    if not imdb_id:
        ext_row = (
            await session.execute(
                select(TmdbExternal.imdb_id).where(
                    TmdbExternal.kind == "tv",
                    TmdbExternal.tmdb_id == tmdb_id,
                )
            )
        ).scalar_one_or_none()
        if ext_row:
            imdb_id = str(ext_row)

    # 2. Show-level IMDb rating & single batch join for all episode IMDb ratings
    show_imdb_rating: float | None = None
    show_imdb_votes: int | None = None
    episode_imdb_map: dict[tuple[int, int], tuple[float, int]] = {}
    season_imdb_scores: dict[int, list[float]] = {}

    if imdb_id:
        show_imdb_row = (
            await session.execute(
                select(ImdbRating.rating, ImdbRating.votes).where(
                    ImdbRating.tconst == imdb_id
                )
            )
        ).first()
        if show_imdb_row is not None:
            show_imdb_rating = round(float(show_imdb_row[0]), 1)
            show_imdb_votes = int(show_imdb_row[1])

        ep_imdb_rows = (
            await session.execute(
                select(
                    ImdbEpisode.season,
                    ImdbEpisode.episode,
                    ImdbRating.rating,
                    ImdbRating.votes,
                )
                .join(ImdbRating, ImdbRating.tconst == ImdbEpisode.tconst)
                .where(
                    ImdbEpisode.parent_tconst == imdb_id,
                    ImdbRating.votes >= 100,
                )
            )
        ).all()
        for s_no, ep_no, ep_rating, ep_votes in ep_imdb_rows:
            s_int = int(s_no)
            e_int = int(ep_no)
            r_float = round(float(ep_rating), 1)
            v_int = int(ep_votes)
            episode_imdb_map[(s_int, e_int)] = (r_float, v_int)
            season_imdb_scores.setdefault(s_int, []).append(r_float)

    # 3. Fetch seasons & attach season/episode ratings
    raw_seasons_val = raw_show.get("seasons") if isinstance(raw_show, dict) else None
    raw_seasons: list[Any] = (
        raw_seasons_val
        if isinstance(raw_seasons_val, list)
        else []
    )

    valid_season_numbers = [
        int(s["season_number"])
        for s in raw_seasons
        if (
            isinstance(s, dict)
            and s.get("season_number") is not None
            and int(s["season_number"]) >= 0
        )
    ]

    season_details_map: dict[int, dict[str, Any] | None] = {}
    if valid_season_numbers:
        sem = asyncio.Semaphore(5)

        async def _fetch_one_season(num: int) -> tuple[int, dict[str, Any] | None]:
            async with sem:
                try:
                    detail = await client.fetch_season_details(tmdb_id, num)
                    return num, detail
                except Exception:
                    return num, None

        results = await asyncio.gather(*(_fetch_one_season(num) for num in valid_season_numbers))
        season_details_map = dict(results)

    seasons_out: list[dict[str, Any]] = []
    for s_summary in raw_seasons:
        if not isinstance(s_summary, dict) or s_summary.get("season_number") is None:
            continue
        s_num = int(s_summary["season_number"])
        if s_num < 0:
            continue

        s_name = str(
            s_summary.get("name")
            or (f"Season {s_num}" if s_num > 0 else "Specials")
        )
        s_air_date = (
            str(s_summary["air_date"]) if s_summary.get("air_date") else None
        )
        s_ep_count = int(s_summary.get("episode_count") or 0)
        s_poster = (
            str(s_summary["poster_path"])
            if isinstance(s_summary.get("poster_path"), str)
            else None
        )
        raw_s_vote = s_summary.get("vote_average")
        season_tmdb_vote_avg: float | None = (
            round(float(raw_s_vote), 1)
            if isinstance(raw_s_vote, (int, float, Decimal)) and float(raw_s_vote) > 0
            else None
        )

        # Retrieve pre-fetched season episode list from TMDB client
        s_detail = season_details_map.get(s_num)

        raw_eps: list[Any] = []
        if isinstance(s_detail, dict) and isinstance(s_detail.get("episodes"), list):
            raw_eps = cast(list[Any], s_detail["episodes"])
        elif isinstance(s_summary.get("episodes"), list):
            raw_eps = cast(list[Any], s_summary["episodes"])

        episodes_out: list[dict[str, Any]] = []
        ep_tmdb_votes: list[float] = []
        for ep_obj in raw_eps:
            if not isinstance(ep_obj, dict) or ep_obj.get("episode_number") is None:
                continue
            ep_num = int(ep_obj["episode_number"])
            if ep_num < 1:
                continue
            raw_ep_vote = ep_obj.get("vote_average")
            ep_vote_avg: float | None = (
                round(float(raw_ep_vote), 1)
                if isinstance(raw_ep_vote, (int, float, Decimal)) and float(raw_ep_vote) > 0
                else None
            )
            if ep_vote_avg is not None:
                ep_tmdb_votes.append(ep_vote_avg)

            imdb_ep_pair = episode_imdb_map.get((s_num, ep_num))
            ep_imdb_rating = imdb_ep_pair[0] if imdb_ep_pair else None
            ep_imdb_votes = imdb_ep_pair[1] if imdb_ep_pair else None

            episodes_out.append(
                {
                    "episode_number": ep_num,
                    "name": str(ep_obj.get("name") or f"Episode {ep_num}"),
                    "overview": (
                        str(ep_obj["overview"])
                        if isinstance(ep_obj.get("overview"), str) and ep_obj["overview"].strip()
                        else None
                    ),
                    "air_date": (
                        str(ep_obj["air_date"]) if ep_obj.get("air_date") else None
                    ),
                    "runtime": (
                        int(ep_obj["runtime"])
                        if isinstance(ep_obj.get("runtime"), int) and ep_obj["runtime"] > 0
                        else None
                    ),
                    "still_path": (
                        str(ep_obj["still_path"])
                        if isinstance(ep_obj.get("still_path"), str)
                        else None
                    ),
                    "vote_average": ep_vote_avg,
                    "tmdb_vote_average": ep_vote_avg,
                    "imdb_rating": ep_imdb_rating,
                    "imdb_votes": ep_imdb_votes,
                }
            )

        if season_tmdb_vote_avg is None and ep_tmdb_votes:
            season_tmdb_vote_avg = round(sum(ep_tmdb_votes) / len(ep_tmdb_votes), 1)

        s_imdb_list = season_imdb_scores.get(s_num, [])
        season_imdb_rating: float | None = (
            round(sum(s_imdb_list) / len(s_imdb_list), 1) if s_imdb_list else None
        )

        seasons_out.append(
            {
                "season_number": s_num,
                "name": s_name,
                "air_date": s_air_date,
                "episode_count": max(s_ep_count, len(episodes_out)),
                "poster_path": s_poster,
                "tmdb_vote_average": season_tmdb_vote_avg,
                "imdb_rating": season_imdb_rating,
                "episodes": episodes_out,
            }
        )

    seasons_out.sort(key=lambda s: int(s["season_number"]))

    return {
        "tmdb_id": tmdb_id,
        "name": name,
        "poster_path": poster_path,
        "backdrop_path": backdrop_path,
        "first_air_date": first_air_date,
        "trailer_url": (
            extract_youtube_trailer_url(raw_show) if isinstance(raw_show, dict) else None
        ),
        "tmdb_url": f"https://www.themoviedb.org/tv/{tmdb_id}",
        "tmdb_vote_average": tmdb_vote_average,
        "tmdb_vote_count": tmdb_vote_count,
        "imdb_id": imdb_id,
        "imdb_rating": show_imdb_rating,
        "imdb_votes": show_imdb_votes,
        "imdb_url": f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else None,
        "seasons": seasons_out,
    }
