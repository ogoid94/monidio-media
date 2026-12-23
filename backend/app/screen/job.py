"""Background job for refreshing stored TMDB movies and shows."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.anibridge import AniBridgeMapping
from app.catalog.service import Media
from app.screen.client import TmdbApiClient
from app.screen.models import Movie, Show
from app.tracking.queries import fetch_followed_anime_anilist_ids, fetch_followed_media_ids

logger = logging.getLogger(__name__)


async def run_tmdb_refresh_library(
    job_id: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    tmdb_client: TmdbApiClient | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Refresh stored Movies and TV Shows per ARCHITECTURE §6.

    - Followed shows, shows with status in ('Returning Series', 'In Production'),
      followed movies, and movies with a future release_date -> refreshed daily.
    - All other stored movies and shows -> refreshed when fetched_at is older than 7 days.
    - Uses one details call per title with append_to_response=credits,keywords,external_ids
      (plus season details for refreshed shows).
    - Movies and shows without stored details (after a backup restore) -> fetched again.
    """
    from app.core.db import async_session_maker

    maker = session_factory or async_session_maker
    current_time = now or datetime.now(UTC)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=UTC)
    today_date = current_time.date()
    stale_cutoff = current_time - timedelta(days=7)

    async with maker() as session:
        followed_media_ids = await fetch_followed_media_ids(session)
        followed_aids = await fetch_followed_anime_anilist_ids(session)

        mapped_anime_tmdb_ids: set[int] = set()
        if followed_aids:
            ab_stmt = select(
                AniBridgeMapping.source_id,
                AniBridgeMapping.target_id,
                AniBridgeMapping.source_provider,
                AniBridgeMapping.target_provider,
            ).where(
                or_(
                    and_(
                        AniBridgeMapping.source_provider == "anilist",
                        AniBridgeMapping.source_id.in_(sorted(followed_aids)),
                        AniBridgeMapping.target_provider == "tmdb",
                    ),
                    and_(
                        AniBridgeMapping.target_provider == "anilist",
                        AniBridgeMapping.target_id.in_(sorted(followed_aids)),
                        AniBridgeMapping.source_provider == "tmdb",
                    ),
                )
            )
            ab_rows = (await session.execute(ab_stmt)).all()
            for s_id, t_id, s_prov, t_prov in ab_rows:
                if s_prov == "anilist" and t_prov == "tmdb":
                    mapped_anime_tmdb_ids.add(int(t_id))
                elif t_prov == "anilist" and s_prov == "tmdb":
                    mapped_anime_tmdb_ids.add(int(s_id))

        movie_rows = (
            await session.execute(
                select(
                    Movie.media_id,
                    Movie.tmdb_id,
                    Movie.release_date,
                    Movie.fetched_at,
                )
            )
        ).all()

        show_rows = (
            await session.execute(
                select(
                    Show.media_id,
                    Show.tmdb_id,
                    Show.status,
                    Show.fetched_at,
                )
            )
        ).all()

        # Backups exclude movies/shows data, so after a restore only the media rows exist
        missing_rows = (
            await session.execute(
                select(Media.kind, Media.tmdb_id)
                .outerjoin(Movie, Movie.media_id == Media.id)
                .outerjoin(Show, Show.media_id == Media.id)
                .where(
                    Media.kind.in_(("movie", "tv")),
                    Movie.media_id.is_(None),
                    Show.media_id.is_(None),
                )
            )
        ).all()

    movies_to_refresh: list[int] = [tid for kind, tid in missing_rows if tid and kind == "movie"]
    for m_mid, m_tmdb_id, m_rel_date, m_fetched in movie_rows:
        fetched_utc = (
            m_fetched.replace(tzinfo=UTC)
            if m_fetched.tzinfo is None
            else m_fetched.astimezone(UTC)
        )
        is_daily = (
            m_mid in followed_media_ids
            or (m_rel_date is not None and m_rel_date >= today_date)
        )
        if is_daily or fetched_utc < stale_cutoff:
            movies_to_refresh.append(int(m_tmdb_id))

    shows_to_refresh: list[int] = [tid for kind, tid in missing_rows if tid and kind == "tv"]
    for s_mid, s_tmdb_id, s_status, s_fetched in show_rows:
        fetched_utc = (
            s_fetched.replace(tzinfo=UTC)
            if s_fetched.tzinfo is None
            else s_fetched.astimezone(UTC)
        )
        is_daily = (
            s_mid in followed_media_ids
            or int(s_tmdb_id) in mapped_anime_tmdb_ids
            or (s_status in ("Returning Series", "In Production"))
        )
        if is_daily or fetched_utc < stale_cutoff:
            shows_to_refresh.append(int(s_tmdb_id))

    stored_tmdb_ids = {int(r[1]) for r in show_rows}
    for m_tid in mapped_anime_tmdb_ids:
        if m_tid not in stored_tmdb_ids and m_tid not in shows_to_refresh:
            shows_to_refresh.append(m_tid)

    movies_refreshed = 0
    shows_refreshed = 0
    errors = 0

    for tmdb_id in movies_to_refresh:
        try:
            async with maker() as session:
                import app.screen.service as screen_service

                await screen_service.ensure_stored(
                    session,
                    "movie",
                    tmdb_id,
                    tmdb_client=tmdb_client,
                    force_refresh=True,
                    now=current_time,
                )
                if hasattr(session, "commit"):
                    await session.commit()
                movies_refreshed += 1
        except Exception as exc:
            logger.warning("Failed to refresh movie tmdb_id=%s: %s", tmdb_id, exc)
            errors += 1

    for tmdb_id in shows_to_refresh:
        try:
            async with maker() as session:
                import app.screen.service as screen_service

                await screen_service.ensure_stored(
                    session,
                    "tv",
                    tmdb_id,
                    tmdb_client=tmdb_client,
                    force_refresh=True,
                    reject_anime=False,
                    now=current_time,
                )
                if hasattr(session, "commit"):
                    await session.commit()
                shows_refreshed += 1
        except Exception as exc:
            logger.warning("Failed to refresh show tmdb_id=%s: %s", tmdb_id, exc)
            errors += 1

    return {
        "movies_refreshed": movies_refreshed,
        "shows_refreshed": shows_refreshed,
        "errors": errors,
    }
