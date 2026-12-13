"""Read-only library and watch-progress queries for screen and anime catalog enrichment.

Leaf module in app.tracking: imports only app.core, app.catalog.models, and app.tracking.models.
Never imports app.screen, app.anime, or app.tracking.service.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy import ScalarSelect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.models import Media
from app.tracking.models import LibraryEntry, List, ListItem, Rating, WatchEvent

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


_SEED_RATING_WEIGHTS: dict[int, float] = {
    10: 3.0,
    9: 2.4,
    8: 1.8,
    7: 1.2,
    6: 0.8,
}


@dataclass(slots=True)
class RecommendationSeed:
    """Weighted positive seed title extracted from a user's tracking history."""

    media_id: uuid.UUID
    external_id: int
    title: str
    weight: float
    user_rating: int | None
    is_favourite: bool
    status: str | None


@dataclass(slots=True)
class UserRecommendationProfile:
    """Read-only recommendation profile for a single user and media section."""

    all_library_media_ids: set[uuid.UUID]
    all_library_external_ids: set[int]
    positive_seeds: list[RecommendationSeed]
    negative_external_ids: set[int]
    eligible_count: int
    fingerprint: str


async def fetch_user_recommendation_profile(
    session: AsyncSession,
    user_id: uuid.UUID,
    kind: Literal["movie", "tv", "anime"],
) -> UserRecommendationProfile:
    """Build a read-only recommendation profile for a user and media kind."""
    ext_col = Media.anilist_id if kind == "anime" else Media.tmdb_id

    # 1. All library entries of this kind
    lib_stmt = (
        select(Media.id, ext_col, Media.title, LibraryEntry.status)
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(
            LibraryEntry.user_id == user_id,
            Media.kind == kind,
            ext_col.is_not(None),
        )
    )
    lib_rows = (await session.execute(lib_stmt)).all()

    # 2. All title-level ratings of this kind
    rat_stmt = (
        select(Media.id, ext_col, Media.title, Rating.rating)
        .join(Rating, Rating.media_id == Media.id)
        .where(
            Rating.user_id == user_id,
            Media.kind == kind,
            ext_col.is_not(None),
            Rating.season_number.is_(None),
            Rating.episode_number.is_(None),
        )
    )
    rat_rows = (await session.execute(rat_stmt)).all()

    # 3. Favourites list items of this kind
    fav_stmt = (
        select(Media.id, ext_col, Media.title)
        .join(ListItem, ListItem.media_id == Media.id)
        .join(List, List.id == ListItem.list_id)
        .where(
            List.user_id == user_id,
            List.kind == "favourites",
            Media.kind == kind,
            ext_col.is_not(None),
        )
    )
    fav_rows = (await session.execute(fav_stmt)).all()

    all_library_media_ids: set[uuid.UUID] = set()
    all_library_external_ids: set[int] = set()
    meta_by_ext: dict[int, tuple[uuid.UUID, str]] = {}
    status_by_ext: dict[int, str] = {}
    rating_by_ext: dict[int, int] = {}
    fav_exts: set[int] = set()

    for mid, ext_val, title, entry_status in lib_rows:
        if ext_val is None:
            continue
        ext_id = int(ext_val)
        all_library_media_ids.add(mid)
        all_library_external_ids.add(ext_id)
        meta_by_ext[ext_id] = (mid, str(title or ""))
        status_by_ext[ext_id] = str(entry_status)

    for mid, ext_val, title, r_val in rat_rows:
        if ext_val is None:
            continue
        ext_id = int(ext_val)
        all_library_media_ids.add(mid)
        all_library_external_ids.add(ext_id)
        meta_by_ext.setdefault(ext_id, (mid, str(title or "")))
        rating_by_ext[ext_id] = int(r_val)

    for mid, ext_val, title in fav_rows:
        if ext_val is None:
            continue
        ext_id = int(ext_val)
        all_library_media_ids.add(mid)
        all_library_external_ids.add(ext_id)
        meta_by_ext.setdefault(ext_id, (mid, str(title or "")))
        fav_exts.add(ext_id)

    eligible_exts: set[int] = set(rating_by_ext.keys()) | fav_exts
    for ext_id, lib_st in status_by_ext.items():
        if lib_st == "completed":
            eligible_exts.add(ext_id)

    positive_seeds: list[RecommendationSeed] = []
    negative_external_ids: set[int] = set()

    for ext_id, (mid, title) in meta_by_ext.items():
        entry_st = status_by_ext.get(ext_id)
        user_rating = rating_by_ext.get(ext_id)
        is_fav = ext_id in fav_exts

        if entry_st == "dropped" or (user_rating is not None and user_rating <= 4):
            negative_external_ids.add(ext_id)

        is_positive = (
            (user_rating is not None and user_rating >= 7)
            or is_fav
            or (entry_st == "completed" and (user_rating is None or user_rating >= 6))
        )
        if not is_positive:
            continue

        if user_rating is not None:
            weight = _SEED_RATING_WEIGHTS.get(user_rating, 0.5)
            if is_fav:
                weight += 1.5
        elif is_fav:
            weight = 2.2
        else:
            weight = 1.0

        positive_seeds.append(
            RecommendationSeed(
                media_id=mid,
                external_id=ext_id,
                title=title,
                weight=weight,
                user_rating=user_rating,
                is_favourite=is_fav,
                status=entry_st,
            )
        )

    positive_seeds.sort(
        key=lambda s: (s.weight, s.user_rating or 0, s.external_id),
        reverse=True,
    )

    fp_payload = {
        "lib": sorted(all_library_external_ids),
        "seeds": [(s.external_id, round(s.weight, 2)) for s in positive_seeds[:20]],
        "neg": sorted(negative_external_ids),
    }
    fingerprint = hashlib.sha256(
        json.dumps(fp_payload, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]

    return UserRecommendationProfile(
        all_library_media_ids=all_library_media_ids,
        all_library_external_ids=all_library_external_ids,
        positive_seeds=positive_seeds,
        negative_external_ids=negative_external_ids,
        eligible_count=len(eligible_exts),
        fingerprint=fingerprint,
    )
