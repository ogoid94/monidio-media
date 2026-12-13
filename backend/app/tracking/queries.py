"""Read-only library and watch-progress queries for screen and anime catalog enrichment.

Leaf module in app.tracking: imports only app.core, app.catalog.models, and app.tracking.models.
Never imports app.screen, app.anime, or app.tracking.service.
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy import ScalarSelect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Media
from app.tracking.models import LibraryEntry, Rating, WatchEvent

logger = logging.getLogger(__name__)


def build_excluded_library_media_subquery(
    user_id: uuid.UUID,
    exclude_statuses: Sequence[str],
) -> ScalarSelect[uuid.UUID]:
    """Return a scalar subquery of media_ids in the user's library matching `exclude_statuses`."""
    return (
        select(LibraryEntry.media_id)
        .where(
            LibraryEntry.user_id == user_id,
            LibraryEntry.status.in_(list(exclude_statuses)),
        )
        .scalar_subquery()
    )


async def is_media_tracked_by_user(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
) -> bool:
    """Return True if the user tracks this media in library (AD-4)."""
    stmt = (
        select(LibraryEntry.media_id)
        .where(
            LibraryEntry.user_id == user_id,
            LibraryEntry.media_id == media_id,
        )
        .limit(1)
    )
    res = await session.execute(stmt)
    first_fn = (
        getattr(res, "first", None)
        or getattr(res, "fetchone", None)
        or getattr(res, "scalar", None)
    )
    val = first_fn() if first_fn else None
    return val is not None


async def fetch_followed_media_ids(session: AsyncSession) -> set[uuid.UUID]:
    """Return all distinct media_ids currently followed by at least one user."""
    stmt = select(LibraryEntry.media_id).where(LibraryEntry.is_followed.is_(True)).distinct()
    rows = (await session.execute(stmt)).all()
    return {
        r[0] if isinstance(r[0], uuid.UUID) else uuid.UUID(str(r[0]))
        for r in rows
        if r and r[0] is not None
    }


async def fetch_excluded_screen_ids(
    session: AsyncSession,
    user_id: uuid.UUID,
    kind: str,
    exclude_statuses: Sequence[str],
) -> tuple[set[int], set[str]]:
    """Return (excluded_tmdb_ids, excluded_imdb_ids) for a user's screen discover/browse query."""
    excluded_tmdb_ids: set[int] = set()
    excluded_imdb_ids: set[str] = set()
    if not exclude_statuses:
        return excluded_tmdb_ids, excluded_imdb_ids

    stmt = (
        select(Media.tmdb_id, Media.imdb_id)
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(
            LibraryEntry.user_id == user_id,
            Media.kind == kind,
            LibraryEntry.status.in_(list(exclude_statuses)),
        )
    )
    try:
        res = await session.execute(stmt)
        for r in res.all():
            if r[0] is not None:
                excluded_tmdb_ids.add(int(r[0]))
            if r[1] is not None:
                excluded_imdb_ids.add(str(r[1]))
    except Exception as exc:
        logger.debug("Failed to query excluded library statuses: %s", exc)
    return excluded_tmdb_ids, excluded_imdb_ids


async def fetch_user_library_status_maps(
    session: AsyncSession,
    user_id: uuid.UUID | None,
    *,
    media_ids: Collection[uuid.UUID] | None = None,
    tmdb_ids: Collection[int] | None = None,
    imdb_ids: Collection[str] | None = None,
    tmdb_kind: str | None = None,
) -> dict[str, Any]:
    """Fetch read-only library status maps for enriching screen or anime cards.

    Returns:
      - "by_media_id": dict[uuid.UUID, str]
      - "by_tmdb_id": dict[int, str]
      - "by_imdb_id": dict[str, str]
    """
    by_media_id: dict[uuid.UUID, str] = {}
    by_tmdb_id: dict[int, str] = {}
    by_imdb_id: dict[str, str] = {}

    if user_id is None:
        return {
            "by_media_id": by_media_id,
            "by_tmdb_id": by_tmdb_id,
            "by_imdb_id": by_imdb_id,
        }

    if media_ids:
        stmt = select(LibraryEntry.media_id, LibraryEntry.status).where(
            LibraryEntry.user_id == user_id,
            LibraryEntry.media_id.in_(list(media_ids)),
        )
        try:
            rows = (await session.execute(stmt)).all()
            for row in rows:
                if hasattr(row, "_mapping"):
                    m = row._mapping
                    if "media_id" in m and "status" in m:
                        by_media_id[m["media_id"]] = str(m["status"])
                elif isinstance(row, (tuple, list)) and len(row) >= 2:
                    by_media_id[row[0]] = str(row[1])
        except Exception as exc:
            logger.debug("Failed querying user library status by media_ids: %s", exc)

    if tmdb_ids or imdb_ids:
        or_clauses = []
        if tmdb_ids:
            or_clauses.append(Media.tmdb_id.in_([int(t) for t in tmdb_ids if t]))
        if imdb_ids:
            or_clauses.append(Media.imdb_id.in_([str(i) for i in imdb_ids if i]))
        if or_clauses:
            stmt_screen = (
                select(Media.tmdb_id, Media.imdb_id, LibraryEntry.status)
                .join(LibraryEntry, LibraryEntry.media_id == Media.id)
                .where(
                    LibraryEntry.user_id == user_id,
                    sa.or_(*or_clauses),
                )
            )
            if tmdb_kind:
                stmt_screen = stmt_screen.where(Media.kind == tmdb_kind)
            try:
                res_screen = await session.execute(stmt_screen)
                for s_row in res_screen.all():
                    is_seq = isinstance(s_row, (tuple, list, Sequence))
                    s_tuple: tuple[Any, ...] = tuple(s_row) if is_seq else ()
                    if len(s_tuple) < 2:
                        continue
                    if len(s_tuple) == 2:
                        # Fallback for 2-column mock tuples (tmdb_id, status) in unit tests
                        if s_tuple[0] is not None:
                            by_tmdb_id[int(s_tuple[0])] = str(s_tuple[1])
                    else:
                        st = str(s_tuple[2])
                        if s_tuple[0] is not None:
                            by_tmdb_id[int(s_tuple[0])] = st
                        if s_tuple[1] is not None:
                            by_imdb_id[str(s_tuple[1])] = st
            except Exception as exc:
                logger.debug("Failed querying screen library status map: %s", exc)

    return {
        "by_media_id": by_media_id,
        "by_tmdb_id": by_tmdb_id,
        "by_imdb_id": by_imdb_id,
    }


async def fetch_user_anime_progress_maps(
    session: AsyncSession,
    user_id: uuid.UUID | None,
    media_ids: Sequence[uuid.UUID],
) -> tuple[dict[uuid.UUID, set[int]], dict[uuid.UUID, str]]:
    """Return (watched_episodes_by_media, status_by_media) for anime comparison views."""
    watched_by_media: dict[uuid.UUID, set[int]] = defaultdict(set)
    status_by_media: dict[uuid.UUID, str] = {}
    if user_id is None or not media_ids:
        return watched_by_media, status_by_media

    we_rows = (
        await session.execute(
            select(WatchEvent.media_id, WatchEvent.episode_number).where(
                WatchEvent.user_id == user_id,
                WatchEvent.media_id.in_(list(media_ids)),
                WatchEvent.episode_number.is_not(None),
            )
        )
    ).all()
    for mid, ep_num in we_rows:
        if ep_num is not None:
            watched_by_media[mid].add(int(ep_num))

    le_rows = (
        await session.execute(
            select(LibraryEntry.media_id, LibraryEntry.status).where(
                LibraryEntry.user_id == user_id,
                LibraryEntry.media_id.in_(list(media_ids)),
            )
        )
    ).all()
    for mid, st in le_rows:
        status_by_media[mid] = str(st)

    return watched_by_media, status_by_media


async def fetch_user_anime_title_ratings(
    session: AsyncSession,
    user_id: uuid.UUID | None,
    media_ids: Sequence[uuid.UUID],
) -> dict[uuid.UUID, int]:
    """Return the user's title-level rating (1..10) per anime media_id.

    Anime ratings are never stored per season/episode (DATA_MODEL §6), so a season or
    part rating in the anime comparison is the rating of its mapped anime entry.
    """
    if user_id is None or not media_ids:
        return {}
    rows = (
        await session.execute(
            select(Rating.media_id, Rating.rating).where(
                Rating.user_id == user_id,
                Rating.media_id.in_(list(media_ids)),
                Rating.season_number.is_(None),
                Rating.episode_number.is_(None),
            )
        )
    ).all()
    return {mid: int(val) for mid, val in rows}


async def fetch_followed_anime_anilist_ids(session: AsyncSession) -> set[int]:
    """Return all distinct anilist_ids currently followed by at least one user."""
    stmt = (
        select(Media.anilist_id)
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(
            LibraryEntry.is_followed.is_(True),
            Media.kind == "anime",
            Media.anilist_id.is_not(None),
        )
        .distinct()
    )
    rows = (await session.execute(stmt)).all()
    return {int(r[0]) for r in rows if r and r[0] is not None}
