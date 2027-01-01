"""Read-only library and watch-progress queries for screen and anime catalog enrichment.

Leaf module in app.tracking: imports only app.core, app.catalog.models, and app.tracking.models.
Never imports app.screen, app.anime, or app.tracking.service.
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy import ColumnElement, ScalarSelect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.kinds import TitleKind
from app.catalog.models import Media
from app.tracking.models import LibraryEntry, List, ListItem, Rating, WatchEvent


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
    return (await session.execute(stmt)).first() is not None


def is_tracked(media_id: Any) -> ColumnElement[bool]:
    """Condition: any user has the title in the library, a list, the ratings or the history."""
    return sa.or_(
        *(
            sa.exists().where(table.media_id == media_id)
            for table in (LibraryEntry, ListItem, Rating, WatchEvent)
        )
    )


async def fetch_followed_media_ids(session: AsyncSession) -> set[uuid.UUID]:
    """Return all distinct media_ids currently followed by at least one user."""
    stmt = select(LibraryEntry.media_id).where(LibraryEntry.is_followed.is_(True)).distinct()
    return set((await session.execute(stmt)).scalars().all())


async def fetch_excluded_screen_ids(
    session: AsyncSession,
    user_id: uuid.UUID,
    kind: str,
    exclude_statuses: Sequence[str],
) -> tuple[set[int], set[str]]:
    """Return (excluded_tmdb_ids, excluded_imdb_ids) for a user's screen discover/browse query."""
    if not exclude_statuses:
        return set(), set()

    stmt = (
        select(Media.tmdb_id, Media.imdb_id)
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(
            LibraryEntry.user_id == user_id,
            Media.kind == kind,
            LibraryEntry.status.in_(list(exclude_statuses)),
        )
    )
    rows = (await session.execute(stmt)).all()
    return {tmdb_id for tmdb_id, _ in rows if tmdb_id}, {imdb_id for _, imdb_id in rows if imdb_id}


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

    if user_id is not None and media_ids:
        stmt = select(LibraryEntry.media_id, LibraryEntry.status).where(
            LibraryEntry.user_id == user_id,
            LibraryEntry.media_id.in_(list(media_ids)),
        )
        by_media_id = {mid: st for mid, st in (await session.execute(stmt)).all()}

    if user_id is not None and (tmdb_ids or imdb_ids):
        stmt_screen = (
            select(Media.tmdb_id, Media.imdb_id, LibraryEntry.status)
            .join(LibraryEntry, LibraryEntry.media_id == Media.id)
            .where(
                LibraryEntry.user_id == user_id,
                sa.or_(
                    Media.tmdb_id.in_(list(tmdb_ids or [])),
                    Media.imdb_id.in_(list(imdb_ids or [])),
                ),
            )
        )
        if tmdb_kind:
            stmt_screen = stmt_screen.where(Media.kind == tmdb_kind)
        for tmdb_id, imdb_id, status in (await session.execute(stmt_screen)).all():
            if tmdb_id is not None:
                by_tmdb_id[tmdb_id] = status
            if imdb_id is not None:
                by_imdb_id[imdb_id] = status

    return {
        "by_media_id": by_media_id,
        "by_tmdb_id": by_tmdb_id,
        "by_imdb_id": by_imdb_id,
    }


async def fetch_statuses_by_external_id(
    session: AsyncSession,
    user_id: uuid.UUID,
    kind: TitleKind,
    external_ids: Sequence[str],
) -> dict[str, str]:
    """Return {external_id: library status} for books, board games or video games."""
    if not external_ids:
        return {}
    column = {
        "book": Media.openlibrary_id,
        "boardgame": Media.bgg_id,
        "game": Media.igdb_id,
    }[kind]
    values = external_ids if kind == "book" else [int(i) for i in external_ids]
    rows = await session.execute(
        select(column, LibraryEntry.status)
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(LibraryEntry.user_id == user_id, column.in_(values))
    )
    return {str(external_id): status for external_id, status in rows}


async def fetch_library_game_ids(
    session: AsyncSession, user_id: uuid.UUID, statuses: Sequence[str]
) -> list[int]:
    """Return the IGDB IDs of the user's video games with one of the statuses."""
    if not statuses:
        return []
    rows = await session.scalars(
        select(Media.igdb_id)
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(
            LibraryEntry.user_id == user_id,
            Media.kind == "game",
            LibraryEntry.status.in_(statuses),
        )
        .order_by(Media.igdb_id)
    )
    return [igdb_id for igdb_id in rows if igdb_id is not None]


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


_SEED_RATING_WEIGHTS: dict[int, float] = {
    10: 3.0,
    9: 2.4,
    8: 1.8,
    7: 1.2,
    6: 0.8,
}
_WATCHING_WEIGHT = 0.8
#: A show being watched counts as a like once this many episodes are seen
_MIN_WATCHING_EPISODES = 3
#: A title watched today weighs this much more; the extra halves every half-life
_RECENCY_BOOST = 0.5
_RECENCY_HALF_LIFE_DAYS = 180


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
    last_watched: date | None


@dataclass(slots=True)
class UserRecommendationProfile:
    """Read-only recommendation profile for a single user and media section."""

    all_library_media_ids: set[uuid.UUID]
    all_library_external_ids: set[int]
    positive_seeds: list[RecommendationSeed]
    negative_external_ids: set[int]
    eligible_count: int
    #: Changes with the profile and once a day, so it can key a cache
    fingerprint: str
    day: date


def _recency_factor(last_watched: date | None, day: date) -> float:
    """Return 1.5 for a title watched today, falling towards 1.0; 1.0 when the date is unknown."""
    if last_watched is None:
        return 1.0
    age_days = max(0, (day - last_watched).days)
    return 1.0 + _RECENCY_BOOST * math.pow(0.5, age_days / _RECENCY_HALF_LIFE_DAYS)


def pick_lookup_seeds(
    seeds: Sequence[RecommendationSeed], count: int, day: date
) -> list[RecommendationSeed]:
    """Pick the likes whose similar titles are looked up on `day`.

    A weighted draw that stays the same for the whole day. Cubing the weight keeps the
    best-liked titles ahead when a library has far more unscored ones.
    """

    def draw(seed: RecommendationSeed) -> float:
        digest = hashlib.sha256(f"{day.isoformat()}:{seed.external_id}".encode()).digest()
        uniform = (int.from_bytes(digest[:8], "big") + 1) / (2**64 + 1)
        return math.log(uniform) / seed.weight**3

    return sorted(seeds, key=draw, reverse=True)[:count]


async def fetch_user_recommendation_profile(
    session: AsyncSession,
    user_id: uuid.UUID,
    kind: Literal["movie", "tv", "anime"],
    *,
    day: date | None = None,
) -> UserRecommendationProfile:
    """Build a read-only recommendation profile for a user and media kind."""
    day = day or datetime.now(UTC).date()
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

    # 4. Average season score per show, used when the show itself has none (specials left out)
    season_scores: dict[int, int] = {}
    if kind == "tv":
        season_stmt = (
            select(ext_col, sa.func.avg(Rating.rating))
            .join(Rating, Rating.media_id == Media.id)
            .where(
                Rating.user_id == user_id,
                Media.kind == kind,
                ext_col.is_not(None),
                Rating.season_number > 0,
                Rating.episode_number.is_(None),
            )
            .group_by(ext_col)
        )
        for ext_val, average in (await session.execute(season_stmt)).all():
            if ext_val is None:
                continue
            season_scores[int(ext_val)] = math.floor(float(average) + 0.5)

    # 5. Last watch date and number of different episodes seen
    watch_stmt = (
        select(
            ext_col,
            sa.func.max(WatchEvent.watched_at),
            sa.func.count(
                sa.distinct(sa.tuple_(WatchEvent.season_number, WatchEvent.episode_number))
            ).filter(WatchEvent.episode_number.is_not(None)),
        )
        .join(WatchEvent, WatchEvent.media_id == Media.id)
        .where(WatchEvent.user_id == user_id, Media.kind == kind, ext_col.is_not(None))
        .group_by(ext_col)
    )
    last_watched_by_ext: dict[int, date] = {}
    episodes_by_ext: dict[int, int] = {}
    for ext_val, last_watched_at, episodes in (await session.execute(watch_stmt)).all():
        if ext_val is None:
            continue
        episodes_by_ext[int(ext_val)] = int(episodes)
        if last_watched_at is not None:
            last_watched_by_ext[int(ext_val)] = last_watched_at.astimezone(UTC).date()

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

    for ext_id, season_score in season_scores.items():
        if ext_id in meta_by_ext:
            rating_by_ext.setdefault(ext_id, season_score)

    watching_exts = {
        ext_id
        for ext_id, lib_st in status_by_ext.items()
        if lib_st == "watching" and episodes_by_ext.get(ext_id, 0) >= _MIN_WATCHING_EPISODES
    }
    completed_exts = {ext_id for ext_id, lib_st in status_by_ext.items() if lib_st == "completed"}
    eligible_exts = set(rating_by_ext) | fav_exts | completed_exts | watching_exts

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
            or (
                (ext_id in completed_exts or ext_id in watching_exts)
                and (user_rating is None or user_rating >= 6)
            )
        )
        if not is_positive:
            continue

        if user_rating is not None:
            weight = _SEED_RATING_WEIGHTS.get(user_rating, 0.5)
            if is_fav:
                weight += 1.5
        elif is_fav:
            weight = 2.2
        elif ext_id in watching_exts:
            weight = _WATCHING_WEIGHT
        else:
            weight = 1.0
        last_watched = last_watched_by_ext.get(ext_id)

        positive_seeds.append(
            RecommendationSeed(
                media_id=mid,
                external_id=ext_id,
                title=title,
                weight=weight * _recency_factor(last_watched, day),
                user_rating=user_rating,
                is_favourite=is_fav,
                status=entry_st,
                last_watched=last_watched,
            )
        )

    positive_seeds.sort(
        key=lambda s: (s.weight, s.last_watched or date.min, s.external_id),
        reverse=True,
    )

    fp_payload = {
        "day": day.isoformat(),
        "lib": sorted(all_library_external_ids),
        "seeds": [(s.external_id, round(s.weight, 2)) for s in positive_seeds],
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
        day=day,
    )
