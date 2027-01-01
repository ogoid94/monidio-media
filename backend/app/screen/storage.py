"""Screen storage boundary: ensure_stored, presence checks, and summary lookups."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.exceptions import AnimeSegregationError
from app.catalog.service import get_or_create as catalog_get_or_create
from app.screen.client import (
    TmdbApiClient,
    TmdbApiError,
    TmdbNotFoundError,
    get_tmdb_client,
)
from app.screen.models import Episode, Movie, Season, Show, TmdbExternal
from app.screen.segregation import (
    clean_imdb_id,
    extract_keywords_from_details,
    get_cached_tmdb_externals_map,
    get_overrides_map,
    is_anime_title,
    upsert_tmdb_external,
)

logger = logging.getLogger(__name__)

MAX_LOOKUP_FAILURES_IN_A_ROW = 3


def _parse_iso_date(val: str | None) -> date | None:
    if not val:
        return None
    try:
        return date.fromisoformat(val[:10])
    except ValueError:
        return None


async def ensure_stored(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    tmdb_id: int,
    *,
    tmdb_client: TmdbApiClient | None = None,
    force_refresh: bool = False,
    reject_anime: bool = False,
    now: datetime | None = None,
) -> uuid.UUID:
    """Fetch full TMDB details and store/update Movie or Show (+ Seasons/Episodes) in Postgres."""
    if not force_refresh:
        if kind == "movie":
            existing_movie_id = (
                await session.execute(
                    select(Movie.media_id).where(Movie.tmdb_id == tmdb_id)
                )
            ).scalar_one_or_none()
            if existing_movie_id is not None:
                mid = getattr(existing_movie_id, "media_id", existing_movie_id)
                if reject_anime:
                    existing_movie_row = (
                        await session.execute(
                            select(Movie).where(Movie.media_id == mid)
                        )
                    ).scalar_one_or_none()
                    if isinstance(existing_movie_row, Movie):
                        overrides = await get_overrides_map(session, kind)
                        ov_action = overrides.get(tmdb_id)
                        has_anime_kw = any(
                            str(k).strip().lower() == "anime"
                            for k in (existing_movie_row.keywords or [])
                        )
                        stored_dict: dict[str, Any] = {
                            "genres": existing_movie_row.genres or [],
                            "original_language": existing_movie_row.original_language,
                            "origin_country": existing_movie_row.countries or [],
                        }
                        if is_anime_title(
                            stored_dict,
                            override_action=ov_action,
                            has_anime_keyword=has_anime_kw,
                        ):
                            raise AnimeSegregationError(
                                f"Cannot store {kind} #{tmdb_id}: item is identified as anime and "
                                "belongs in the Anime catalog."
                            )
                return mid
        else:
            existing_show_id = (
                await session.execute(
                    select(Show.media_id).where(Show.tmdb_id == tmdb_id)
                )
            ).scalar_one_or_none()
            if existing_show_id is not None:
                mid = getattr(existing_show_id, "media_id", existing_show_id)
                if reject_anime:
                    existing_show_row = (
                        await session.execute(
                            select(Show).where(Show.media_id == mid)
                        )
                    ).scalar_one_or_none()
                    if isinstance(existing_show_row, Show):
                        overrides = await get_overrides_map(session, kind)
                        ov_action = overrides.get(tmdb_id)
                        has_anime_kw = any(
                            str(k).strip().lower() == "anime"
                            for k in (existing_show_row.keywords or [])
                        )
                        stored_dict = {
                            "genres": existing_show_row.genres or [],
                            "original_language": existing_show_row.original_language,
                            "origin_country": existing_show_row.origin_country or [],
                        }
                        if is_anime_title(
                            stored_dict,
                            override_action=ov_action,
                            has_anime_keyword=has_anime_kw,
                        ):
                            raise AnimeSegregationError(
                                f"Cannot store {kind} #{tmdb_id}: item is identified as anime and "
                                "belongs in the Anime catalog."
                            )
                return mid

    client = tmdb_client or get_tmdb_client()
    details = await client.fetch_details(
        kind,
        tmdb_id,
        append_to_response="credits,keywords,external_ids",
        use_cache=not force_refresh,
    )

    ext_ids = details.get("external_ids") or {}
    imdb_id = clean_imdb_id(ext_ids.get("imdb_id") or details.get("imdb_id"))

    keywords_list, has_anime_kw = extract_keywords_from_details(details)

    overrides = await get_overrides_map(session, kind)
    ov_action = overrides.get(tmdb_id)

    if ov_action == "force_hide" or (
        reject_anime
        and is_anime_title(
            details, override_action=ov_action, has_anime_keyword=has_anime_kw
        )
    ):
        await upsert_tmdb_external(
            session,
            kind=kind,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            has_anime_keyword=has_anime_kw,
        )
        raise AnimeSegregationError(
            f"Cannot store {kind} #{tmdb_id}: item is identified as anime and "
            "belongs in the Anime catalog."
        )

    genres_list = [
        str(g["name"]).strip()
        for g in (details.get("genres") or [])
        if isinstance(g, dict) and g.get("name")
    ]
    credits_raw = details.get("credits") or {}
    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)

    if kind == "movie":
        title = str(details.get("title") or "Untitled")
        rel_date = _parse_iso_date(details.get("release_date"))
        rel_year = rel_date.year if rel_date else None
        countries = [
            str(c.get("iso_3166_1")).strip()
            for c in (details.get("production_countries") or [])
            if isinstance(c, dict) and c.get("iso_3166_1")
        ]

        media = await catalog_get_or_create(
            session,
            kind="movie",
            tmdb_id=tmdb_id,
            title=title,
            release_year=rel_year,
            imdb_id=imdb_id,
        )
        media_id = media.id

        vote_avg = (
            Decimal(str(details["vote_average"]))
            if details.get("vote_average") is not None
            else None
        )
        existing_movie = (
            await session.execute(select(Movie).where(Movie.media_id == media_id))
        ).scalar_one_or_none()

        if existing_movie is not None:
            existing_movie.imdb_id = imdb_id
            existing_movie.title = title
            existing_movie.original_language = details.get("original_language")
            existing_movie.overview = details.get("overview")
            existing_movie.release_date = rel_date
            existing_movie.runtime = details.get("runtime")
            existing_movie.genres = genres_list
            existing_movie.keywords = keywords_list
            existing_movie.countries = countries
            existing_movie.poster_path = details.get("poster_path")
            existing_movie.backdrop_path = details.get("backdrop_path")
            existing_movie.vote_average = vote_avg
            existing_movie.vote_count = details.get("vote_count")
            existing_movie.credits = credits_raw
            existing_movie.fetched_at = current_time
        else:
            session.add(
                Movie(
                    media_id=media_id,
                    tmdb_id=tmdb_id,
                    imdb_id=imdb_id,
                    title=title,
                    original_language=details.get("original_language"),
                    overview=details.get("overview"),
                    release_date=rel_date,
                    runtime=details.get("runtime"),
                    genres=genres_list,
                    keywords=keywords_list,
                    countries=countries,
                    poster_path=details.get("poster_path"),
                    backdrop_path=details.get("backdrop_path"),
                    vote_average=vote_avg,
                    vote_count=details.get("vote_count"),
                    credits=credits_raw,
                    fetched_at=current_time,
                )
            )

        await upsert_tmdb_external(
            session,
            kind="movie",
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            has_anime_keyword=has_anime_kw,
        )
        await session.flush()
        return media_id

    # TV Show
    name = str(details.get("name") or "Untitled")
    first_air = _parse_iso_date(details.get("first_air_date"))
    last_air = _parse_iso_date(details.get("last_air_date"))
    rel_year = first_air.year if first_air else None
    tvdb_id = ext_ids.get("tvdb_id")
    origin_country = [str(c) for c in (details.get("origin_country") or []) if c]
    networks = [
        str(n["name"]).strip()
        for n in (details.get("networks") or [])
        if isinstance(n, dict) and n.get("name")
    ]
    next_ep_info = details.get("next_episode_to_air") or {}
    next_air_date = _parse_iso_date(
        next_ep_info.get("air_date") if isinstance(next_ep_info, dict) else None
    )

    media = await catalog_get_or_create(
        session,
        kind="tv",
        tmdb_id=tmdb_id,
        title=name,
        release_year=rel_year,
        imdb_id=imdb_id,
    )
    media_id = media.id

    vote_avg = (
        Decimal(str(details["vote_average"]))
        if details.get("vote_average") is not None
        else None
    )
    existing_show = (
        await session.execute(select(Show).where(Show.media_id == media_id))
    ).scalar_one_or_none()

    if existing_show is not None:
        existing_show.imdb_id = imdb_id
        existing_show.tvdb_id = int(tvdb_id) if isinstance(tvdb_id, int) else None
        existing_show.name = name
        existing_show.original_language = details.get("original_language")
        existing_show.origin_country = origin_country
        existing_show.overview = details.get("overview")
        existing_show.first_air_date = first_air
        existing_show.last_air_date = last_air
        existing_show.status = details.get("status")
        existing_show.networks = networks
        existing_show.genres = genres_list
        existing_show.keywords = keywords_list
        existing_show.poster_path = details.get("poster_path")
        existing_show.backdrop_path = details.get("backdrop_path")
        existing_show.vote_average = vote_avg
        existing_show.vote_count = details.get("vote_count")
        existing_show.credits = credits_raw
        existing_show.next_episode_air_date = next_air_date
        existing_show.fetched_at = current_time
        show_row = existing_show
    else:
        show_row = Show(
            media_id=media_id,
            tmdb_id=tmdb_id,
            imdb_id=imdb_id,
            tvdb_id=int(tvdb_id) if isinstance(tvdb_id, int) else None,
            name=name,
            original_language=details.get("original_language"),
            origin_country=origin_country,
            overview=details.get("overview"),
            first_air_date=first_air,
            last_air_date=last_air,
            status=details.get("status"),
            networks=networks,
            genres=genres_list,
            keywords=keywords_list,
            poster_path=details.get("poster_path"),
            backdrop_path=details.get("backdrop_path"),
            vote_average=vote_avg,
            vote_count=details.get("vote_count"),
            credits=credits_raw,
            next_episode_air_date=next_air_date,
            fetched_at=current_time,
        )
        session.add(show_row)

    # Show/Season/Episode have no ORM relationship(), so the unit of work does not know the
    # show row must be inserted first. Flush it explicitly before adding children; otherwise
    # an autoflush can emit the episode INSERTs first (episodes_show_media_id_fkey violation).
    await session.flush()

    seasons_raw = [
        s
        for s in (details.get("seasons") or [])
        if isinstance(s, dict) and s.get("season_number") is not None
    ]
    positive_season_nums = [
        int(s["season_number"]) for s in seasons_raw if int(s["season_number"]) > 0
    ]
    season_details: list[tuple[int, dict[str, Any] | None]] = []
    if positive_season_nums:
        season_sem = asyncio.Semaphore(5)

        async def _fetch_season(s_num: int) -> tuple[int, dict[str, Any] | None]:
            async with season_sem:
                try:
                    return s_num, await client.fetch_season_details(
                        tmdb_id, s_num, use_cache=not force_refresh
                    )
                except Exception as exc:
                    logger.warning(
                        "Could not fetch season %s for show tmdb_id=%s: %s",
                        s_num,
                        tmdb_id,
                        exc,
                    )
                    return s_num, None

        season_details = await asyncio.gather(
            *(_fetch_season(s_num) for s_num in positive_season_nums)
        )

    # Keep the stored episodes of seasons that could not be fetched, and mark the show
    # stale so the next nightly refresh retries it.
    failed_seasons = [s_num for s_num, s_detail in season_details if s_detail is None]
    if failed_seasons:
        show_row.fetched_at = current_time - timedelta(days=7)
    await session.execute(
        delete(Episode).where(
            Episode.show_media_id == media_id,
            Episode.season_number.not_in(failed_seasons),
        )
    )
    await session.execute(delete(Season).where(Season.show_media_id == media_id))

    for s_data in seasons_raw:
        s_num = int(s_data["season_number"])
        season_obj = Season(
            show_media_id=media_id,
            season_number=s_num,
            name=s_data.get("name"),
            air_date=_parse_iso_date(s_data.get("air_date")),
            episode_count=s_data.get("episode_count"),
            poster_path=s_data.get("poster_path"),
        )
        session.add(season_obj)

    for s_num, s_detail in season_details:
        if not s_detail:
            continue
        for ep_data in s_detail.get("episodes") or []:
            if not isinstance(ep_data, dict) or ep_data.get("episode_number") is None:
                continue
            ep_obj = Episode(
                show_media_id=media_id,
                season_number=s_num,
                episode_number=int(ep_data["episode_number"]),
                name=ep_data.get("name"),
                air_date=_parse_iso_date(ep_data.get("air_date")),
                runtime=ep_data.get("runtime"),
                vote_average=(
                    Decimal(str(ep_data["vote_average"]))
                    if ep_data.get("vote_average") is not None
                    else None
                ),
            )
            session.add(ep_obj)

    await upsert_tmdb_external(
        session,
        kind="tv",
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        has_anime_keyword=has_anime_kw,
    )
    await session.flush()
    return media_id


async def is_screen_media_stored(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    media_id: uuid.UUID,
) -> bool:
    """Return True if the Movie or Show row is already stored in Postgres."""
    if kind == "movie":
        stmt = select(Movie.media_id).where(Movie.media_id == media_id)
    else:
        stmt = select(Show.media_id).where(Show.media_id == media_id)
    return (await session.execute(stmt)).scalar_one_or_none() is not None


async def get_screen_summaries_by_media_ids(
    session: AsyncSession,
    media_ids: Sequence[uuid.UUID],
) -> dict[uuid.UUID, dict[str, Any]]:
    """Return stored Movie/Show metadata and regular episode counts keyed by media_id."""
    if not media_ids:
        return {}

    out: dict[uuid.UUID, dict[str, Any]] = {}
    movies = (
        await session.execute(
            select(
                Movie.media_id,
                Movie.tmdb_id,
                Movie.imdb_id,
                Movie.title,
                Movie.release_date,
                Movie.poster_path,
                Movie.backdrop_path,
            ).where(Movie.media_id.in_(media_ids))
        )
    ).all()
    for m in movies:
        out[m.media_id] = {
            "tmdb_id": m.tmdb_id,
            "imdb_id": m.imdb_id,
            "title": m.title,
            "release_year": m.release_date.year if m.release_date else None,
            "poster_path": m.poster_path,
            "backdrop_path": m.backdrop_path,
            "total_episodes": None,
        }

    shows = (
        await session.execute(
            select(
                Show.media_id,
                Show.tmdb_id,
                Show.imdb_id,
                Show.name,
                Show.first_air_date,
                Show.poster_path,
                Show.backdrop_path,
            ).where(Show.media_id.in_(media_ids))
        )
    ).all()
    show_ids = [s.media_id for s in shows]
    episode_counts: dict[uuid.UUID, int] = {}
    if show_ids:
        count_rows = await session.execute(
            select(Episode.show_media_id, func.count())
            .where(Episode.show_media_id.in_(show_ids), Episode.season_number > 0)
            .group_by(Episode.show_media_id)
        )
        episode_counts = {sid: int(count) for sid, count in count_rows.all()}

    for s in shows:
        out[s.media_id] = {
            "tmdb_id": s.tmdb_id,
            "imdb_id": s.imdb_id,
            "title": s.name,
            "release_year": s.first_air_date.year if s.first_air_date else None,
            "poster_path": s.poster_path,
            "backdrop_path": s.backdrop_path,
            "total_episodes": episode_counts.get(s.media_id),
        }

    return out


async def find_tmdb_by_external_id(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    *,
    imdb_id: str | None = None,
    tvdb_id: int | None = None,
    tmdb_client: TmdbApiClient | None = None,
) -> int | None:
    """Resolve a TMDB ID of matching kind via local cache or TMDB /find (INGESTION §3 & §5)."""
    if imdb_id:
        clean_imdb = imdb_id.strip()
        if kind == "movie":
            local_tid = (
                await session.execute(
                    select(Movie.tmdb_id).where(Movie.imdb_id == clean_imdb).limit(1)
                )
            ).scalar_one_or_none()
        else:
            local_tid = (
                await session.execute(
                    select(Show.tmdb_id).where(Show.imdb_id == clean_imdb).limit(1)
                )
            ).scalar_one_or_none()
        if local_tid is not None:
            return int(local_tid)

        ext_tid = (
            await session.execute(
                select(TmdbExternal.tmdb_id)
                .where(TmdbExternal.kind == kind, TmdbExternal.imdb_id == clean_imdb)
                .limit(1)
            )
        ).scalar_one_or_none()
        if ext_tid is not None:
            return int(ext_tid)

    if tvdb_id is not None and kind == "tv":
        local_tvdb_tid = (
            await session.execute(
                select(Show.tmdb_id).where(Show.tvdb_id == tvdb_id).limit(1)
            )
        ).scalar_one_or_none()
        if local_tvdb_tid is not None:
            return int(local_tvdb_tid)

    client = tmdb_client or get_tmdb_client()
    result_key = "movie_results" if kind == "movie" else "tv_results"

    if imdb_id:
        find_data = await client.find_by_external_id(
            imdb_id.strip(), external_source="imdb_id"
        )
        matches = find_data.get(result_key) or []
        if matches and isinstance(matches[0], dict) and isinstance(matches[0].get("id"), int):
            return int(matches[0]["id"])

    if tvdb_id is not None and kind == "tv":
        find_data = await client.find_by_external_id(
            tvdb_id, external_source="tvdb_id"
        )
        matches = find_data.get("tv_results") or []
        if matches and isinstance(matches[0], dict) and isinstance(matches[0].get("id"), int):
            return int(matches[0]["id"])

    return None


async def fetch_imdb_ids(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    tmdb_ids: Sequence[int],
    *,
    tmdb_client: TmdbApiClient | None = None,
) -> tuple[dict[int, str], set[int]]:
    """Return the IMDb IDs of titles that aren't stored (anime), asking TMDB if necessary.

    The second value holds the titles that TMDB gave no answer for, to try again later.
    """
    known = await get_cached_tmdb_externals_map(session, kind, list(tmdb_ids))
    failed: set[int] = set()
    failures = 0
    client = tmdb_client or get_tmdb_client()
    for tmdb_id in dict.fromkeys(tmdb_ids):
        if tmdb_id in known:
            continue
        if failures >= MAX_LOOKUP_FAILURES_IN_A_ROW:
            failed.add(tmdb_id)
            continue
        try:
            details = await client.fetch_details(
                kind, tmdb_id, append_to_response="credits,keywords,external_ids"
            )
        except TmdbNotFoundError:
            continue
        except TmdbApiError as exc:
            logger.warning("No IMDb ID for %s %d: %s", kind, tmdb_id, exc)
            failures += 1
            failed.add(tmdb_id)
            continue
        failures = 0
        external_ids = details.get("external_ids") or {}
        imdb_id = clean_imdb_id(external_ids.get("imdb_id") or details.get("imdb_id"))
        _, is_anime = extract_keywords_from_details(details)
        await upsert_tmdb_external(
            session, kind=kind, tmdb_id=tmdb_id, imdb_id=imdb_id, has_anime_keyword=is_anime
        )
        known[tmdb_id] = (imdb_id, is_anime)
    return {tmdb_id: imdb_id for tmdb_id, (imdb_id, _) in known.items() if imdb_id}, failed


async def get_stored_episode_positions(
    session: AsyncSession, show_media_id: uuid.UUID
) -> set[tuple[int, int]]:
    """Return {(season_number, episode_number)} of a stored show, specials included."""
    rows = await session.execute(
        select(Episode.season_number, Episode.episode_number).where(
            Episode.show_media_id == show_media_id
        )
    )
    return {(season, episode) for season, episode in rows}


async def get_stored_aired_episode_positions(
    session: AsyncSession,
    show_media_id: uuid.UUID,
    *,
    as_of: date | None = None,
) -> set[tuple[int, int]]:
    """Return {(season_number, episode_number)} for aired regular episodes of a stored TV show."""
    cutoff = as_of or datetime.now(UTC).date()
    rows = (
        await session.execute(
            select(Episode.season_number, Episode.episode_number, Episode.air_date).where(
                Episode.show_media_id == show_media_id,
                Episode.season_number > 0,
            )
        )
    ).all()
    aired: set[tuple[int, int]] = set()
    for s_num, e_num, air_dt in rows:
        if air_dt is not None and air_dt <= cutoff:
            aired.add((int(s_num), int(e_num)))
    return aired
