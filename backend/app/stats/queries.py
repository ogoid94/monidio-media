"""Database query routines for statistics aggregation."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncSession


async def fetch_user_timezone(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> str | None:
    """Retrieve the configured timezone for user_id."""
    tz_row = (
        await session.execute(
            text("SELECT timezone FROM user_settings WHERE user_id = :uid"),
            {"uid": user_id},
        )
    ).first()
    if tz_row is not None and tz_row[0]:
        return str(tz_row[0])
    return None


async def fetch_watch_events_with_metadata(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> Sequence[RowMapping]:
    """Load all WatchEvents with resolved duration and title/release metadata."""
    stmt = text(
        """
        WITH show_avg_runtime AS (
            SELECT
                show_media_id,
                ROUND(AVG(runtime))::int AS avg_runtime
            FROM episodes
            WHERE runtime IS NOT NULL AND runtime > 0
              AND show_media_id IN (SELECT media_id FROM watch_events WHERE user_id = :uid)
            GROUP BY show_media_id
        )
        SELECT
            we.id AS event_id,
            we.media_id,
            we.season_number,
            we.episode_number,
            we.watched_at,
            m.kind,
            m.tmdb_id,
            m.anilist_id,
            COALESCE(
                mv.title,
                sh.name,
                ae.title_english,
                ae.title_romaji,
                ae.title_native,
                m.title,
                'Untitled'
            ) AS display_title,
            COALESCE(mv.poster_path, sh.poster_path, ae.cover_image) AS poster_path,
            COALESCE(
                EXTRACT(YEAR FROM mv.release_date)::int,
                EXTRACT(YEAR FROM sh.first_air_date)::int,
                ae.season_year,
                m.release_year
            ) AS release_year,
            CASE
                WHEN m.kind = 'movie' THEN COALESCE(mv.runtime, 0)
                WHEN m.kind = 'tv' THEN COALESCE(ep.runtime, sar.avg_runtime, 0)
                WHEN m.kind = 'anime' THEN COALESCE(ae.duration_min, 0)
                ELSE 0
            END AS duration_min,
            COALESCE(mv.genres, sh.genres, ae.genres) AS genres,
            ae.studios AS studios,
            sh.networks AS networks,
            CASE
                WHEN m.kind = 'movie' THEN mv.countries
                WHEN m.kind = 'tv' THEN sh.origin_country
                WHEN m.kind = 'anime' AND ae.country_of_origin IS NOT NULL
                    THEN ARRAY[ae.country_of_origin]::text[]
                ELSE NULL
            END AS countries
        FROM watch_events we
        JOIN media m ON m.id = we.media_id
        LEFT JOIN movies mv ON mv.media_id = m.id
        LEFT JOIN shows sh ON sh.media_id = m.id
        LEFT JOIN episodes ep
            ON ep.show_media_id = m.id
           AND ep.season_number = we.season_number
           AND ep.episode_number = we.episode_number
        LEFT JOIN show_avg_runtime sar ON sar.show_media_id = m.id
        LEFT JOIN anime_entries ae ON ae.media_id = m.id
        WHERE we.user_id = :uid AND m.kind IN ('movie', 'tv', 'anime')
        ORDER BY we.watched_at ASC NULLS FIRST, we.created_at ASC
        """
    )
    return (await session.execute(stmt, {"uid": user_id})).mappings().all()


async def fetch_ratings_with_provider_scores(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> Sequence[RowMapping]:
    """Load user ratings alongside TMDB, IMDb, MAL, and AniList external scores."""
    stmt = text(
        """
        SELECT
            r.media_id,
            r.season_number,
            r.episode_number,
            r.rating,
            r.rated_at,
            m.kind,
            mv.vote_average AS movie_tmdb_score,
            sh.vote_average AS show_tmdb_score,
            ep.vote_average AS ep_tmdb_score,
            ir_title.rating AS title_imdb_score,
            ir_ep.rating AS ep_imdb_score,
            ae.anilist_average_score AS anilist_score,
            ms.score AS mal_score
        FROM ratings r
        JOIN media m ON m.id = r.media_id
        LEFT JOIN movies mv ON mv.media_id = m.id
        LEFT JOIN shows sh ON sh.media_id = m.id
        LEFT JOIN episodes ep
            ON ep.show_media_id = m.id
           AND ep.season_number = r.season_number
           AND ep.episode_number = r.episode_number
        LEFT JOIN imdb_ratings ir_title
            ON ir_title.tconst = COALESCE(mv.imdb_id, sh.imdb_id, m.imdb_id)
        -- IMDb can list an episode number twice: a rating still counts once
        LEFT JOIN LATERAL (
            SELECT ir.rating
            FROM imdb_episodes ie
            JOIN imdb_ratings ir ON ir.tconst = ie.tconst
            WHERE ie.parent_tconst = COALESCE(sh.imdb_id, m.imdb_id)
              AND ie.season = r.season_number
              AND ie.episode = r.episode_number
            ORDER BY ir.votes DESC, ie.tconst
            LIMIT 1
        ) ir_ep ON TRUE
        LEFT JOIN anime_entries ae ON ae.media_id = m.id
        LEFT JOIN mal_stats ms ON ms.mal_id = COALESCE(ae.mal_id, m.mal_id)
        WHERE r.user_id = :uid AND m.kind IN ('movie', 'tv', 'anime')
        """
    )
    return (await session.execute(stmt, {"uid": user_id})).mappings().all()


async def fetch_screen_credits_for_stats(
    session: AsyncSession,
    media_ids: Sequence[uuid.UUID],
) -> Sequence[RowMapping]:
    """Retrieve credits JSON payloads for the given screen media IDs."""
    if not media_ids:
        return []
    stmt = text(
        """
        SELECT media_id, credits FROM movies WHERE media_id = ANY(:mids)
        UNION ALL
        SELECT media_id, credits FROM shows WHERE media_id = ANY(:mids)
        """
    )
    return (await session.execute(stmt, {"mids": list(media_ids)})).mappings().all()


async def fetch_library_completion_counts(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> Sequence[RowMapping]:
    """Retrieve library counts grouped by media kind and status."""
    stmt = text(
        """
        SELECT m.kind, le.status, COUNT(*)::int AS cnt
        FROM library_entries le
        JOIN media m ON m.id = le.media_id
        WHERE le.user_id = :uid AND m.kind IN ('movie', 'tv', 'anime')
        GROUP BY m.kind, le.status
        """
    )
    return (await session.execute(stmt, {"uid": user_id})).mappings().all()
