"""Tracking episode validation, unreleased checks, and keyset cursor helpers."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Collection, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.kinds import TITLE_KINDS
from app.catalog.service import Media, get_media_by_id
from app.core.pagination import decode_cursor, encode_cursor
from app.screen.models import Episode, Movie, Season, Show
from app.screen.service import (
    ensure_stored,
    get_stored_aired_episode_positions,
    is_screen_media_stored,
)
from app.tracking.exceptions import InvalidPositionError, TrackingNotFoundError
from app.tracking.models import WatchEvent
from app.tracking.titles import ensure_title_stored, is_title_unreleased

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Keyset Pagination Cursor Helpers
# ---------------------------------------------------------------------------
def encode_tracking_cursor(sort_val: str | int | None, unique_id: str) -> str:
    """Encode a keyset pagination cursor for tracking collections."""
    return encode_cursor({"v": sort_val, "id": unique_id})


def decode_tracking_cursor(cursor: str) -> tuple[Any, str]:
    """Decode a keyset pagination cursor into (sort_val, unique_id)."""
    try:
        data = decode_cursor(cursor, required_keys=("id",))
        return data.get("v"), str(data["id"])
    except Exception as exc:
        raise ValueError(f"Invalid pagination cursor: {cursor}") from exc


# ---------------------------------------------------------------------------
# Position Validation (DATA_MODEL §6 & PRD T-4)
# ---------------------------------------------------------------------------
def validate_position(
    kind: str,
    season_number: int | None,
    episode_number: int | None,
    *,
    target_type: Literal["watch_event", "rating"],
) -> None:
    """Validate (season_number, episode_number) according to DATA_MODEL §6.

    - movie: season_number IS NULL and episode_number IS NULL.
    - anime: season_number must be None. episode_number may be None (title level / movie)
      or >= 1 (native AniList episode).
    - book, boardgame, game: both must be None.
    - tv:
      - rating: (NULL, NULL) show rating, (n, NULL) season rating, or (n, m) episode rating.
        (NULL, m) is forbidden on TV.
      - watch_event: requires both season_number >= 0 and episode_number >= 1.
    """
    if kind == "movie":
        if season_number is not None or episode_number is not None:
            raise InvalidPositionError(
                "Movies do not accept season_number or episode_number."
            )
        return

    if kind == "anime":
        if season_number is not None:
            raise InvalidPositionError(
                "Anime positions do not accept season_number (must be None)."
            )
        if episode_number is not None and episode_number < 1:
            raise InvalidPositionError("Anime episode_number must be >= 1.")
        return

    if kind == "tv":
        if target_type == "watch_event":
            if season_number is None or episode_number is None:
                raise InvalidPositionError(
                    "TV watch events require both season_number and episode_number."
                )
            if season_number < 0 or episode_number < 1:
                raise InvalidPositionError(
                    "TV watch events require season_number >= 0 and episode_number >= 1."
                )
            return

        # target_type == "rating": allow (None, None), (n, None), or (n, m); forbid (None, m)
        if season_number is None and episode_number is not None:
            raise InvalidPositionError(
                "TV episode ratings require season_number alongside episode_number."
            )
        if season_number is not None and season_number < 0:
            raise InvalidPositionError("TV season_number must be >= 0.")
        if episode_number is not None and episode_number < 1:
            raise InvalidPositionError("TV episode_number must be >= 1.")
        return

    if kind in TITLE_KINDS:
        if season_number is not None or episode_number is not None:
            raise InvalidPositionError(
                "Books, board games and video games have no seasons or episodes."
            )
        return

    raise InvalidPositionError(f"Unsupported media kind: {kind!r}")


# ---------------------------------------------------------------------------
# Unreleased Media & Airing Series Checks
# ---------------------------------------------------------------------------
_UNRELEASED_TV_STATUSES = frozenset({"planned", "in production", "rumored", "pilot"})
_ONGOING_TV_STATUSES = frozenset(
    {"returning series", "in production", "planned", "pilot", "rumored"}
)
_ONGOING_ANIME_STATUSES = frozenset({"RELEASING", "NOT_YET_RELEASED", "HIATUS"})

# Aired episodes of `anime_entries ae` (NULL when unknown). AniList is synced once a day, so
# the "next" episode counts as aired as soon as its airing time has passed. Put into queries
# with `.replace(":aired", ...)`.
AIRED_ANIME_EPISODES_SQL = """
    CASE
        WHEN ae.status IN ('RELEASING', 'NOT_YET_RELEASED') AND ae.next_airing_episode IS NOT NULL
            THEN LEAST(
                GREATEST(0, ae.next_airing_episode
                    - CASE WHEN ae.next_airing_at <= now() THEN 0 ELSE 1 END),
                NULLIF(ae.episodes, 0)
            )
        WHEN ae.status = 'NOT_YET_RELEASED' THEN 0
        ELSE ae.episodes
    END
"""


async def _get_show_airing(session: AsyncSession, media_id: uuid.UUID) -> Any:
    """Return the stored (first_air_date, status, next_episode_air_date) row of a show."""
    return (
        await session.execute(
            select(Show.first_air_date, Show.status, Show.next_episode_air_date).where(
                Show.media_id == media_id
            )
        )
    ).first()


async def _get_anime_airing(session: AsyncSession, media_id: uuid.UUID) -> Any:
    """Return the airing columns of an anime entry as a mapping."""
    return (
        await session.execute(
            text(
                """
                SELECT status, start_date, end_date, season_year, episodes, next_airing_episode,
                       next_airing_at <= now() AS next_has_aired
                FROM anime_entries
                WHERE media_id = :mid
                """
            ),
            {"mid": media_id},
        )
    ).mappings().first()


def _is_future_partial_date(value: str, today: date) -> bool:
    """Compare a stored YYYY, YYYY-MM or YYYY-MM-DD string with today."""
    if len(value) < 10 and len(value) not in (4, 7):
        return False
    return value[:10] > today.isoformat()[: len(value)]


async def is_media_unreleased(session: AsyncSession, media: Media) -> bool:
    """Return True if the title has not been released/aired yet."""
    if media.kind in TITLE_KINDS:
        return await is_title_unreleased(session, media)

    today = datetime.now(UTC).date()

    if media.kind == "movie":
        rel_date = (
            await session.execute(select(Movie.release_date).where(Movie.media_id == media.id))
        ).scalar_one_or_none()
        return rel_date is None or rel_date > today

    if media.kind == "tv":
        aired_episodes = (
            await session.execute(
                select(func.count())
                .select_from(Episode)
                .where(
                    Episode.show_media_id == media.id,
                    Episode.season_number > 0,
                    Episode.air_date.is_not(None),
                    Episode.air_date <= today,
                )
            )
        ).scalar_one()
        if aired_episodes:
            return False
        show = await _get_show_airing(session, media.id)
        if show is None:
            return True
        first_air, show_status, _ = show
        if (show_status or "").strip().lower() in _UNRELEASED_TV_STATUSES:
            return True
        return first_air is None or first_air > today

    row = await _get_anime_airing(session, media.id)
    if not row or row.get("next_has_aired"):
        return False
    if str(row.get("status") or "").upper() in ("NOT_YET_RELEASED", "NOT_YET_AIRED"):
        return True
    start_date = str(row.get("start_date") or "").strip()
    if start_date:
        return _is_future_partial_date(start_date, today)
    return row.get("season_year") is not None and int(row["season_year"]) > today.year


async def is_series_still_airing(session: AsyncSession, media: Media) -> bool:
    """Return True if a TV show or anime is still ongoing/releasing or has unaired episodes."""
    if await is_media_unreleased(session, media):
        return True

    today = datetime.now(UTC).date()

    if media.kind == "tv":
        show = await _get_show_airing(session, media.id)
        if show is not None:
            _, show_status, next_air = show
            if (show_status or "").strip().lower() in _ONGOING_TV_STATUSES:
                return True
            if next_air is not None and next_air > today:
                return True

        seasons = (
            await session.execute(
                select(Season.air_date, Season.episode_count).where(
                    Season.show_media_id == media.id,
                    Season.season_number > 0,
                )
            )
        ).all()
        for air_date, episode_count in seasons:
            if air_date is None and (episode_count is None or episode_count > 0):
                return True
            if air_date is not None and air_date > today:
                return True

        episode_dates = (
            await session.execute(
                select(Episode.air_date).where(
                    Episode.show_media_id == media.id,
                    Episode.season_number > 0,
                )
            )
        ).scalars().all()
        return not episode_dates or any(d is None or d > today for d in episode_dates)

    if media.kind == "anime":
        row = await _get_anime_airing(session, media.id)
        if not row:
            return False
        status = str(row.get("status") or "").strip().upper()
        if status in _ONGOING_ANIME_STATUSES or row.get("next_airing_episode") is not None:
            return True
        if not row.get("episodes") and status != "FINISHED":
            return True
        end_date = str(row.get("end_date") or "").strip()
        return len(end_date) >= 10 and end_date[:10] > today.isoformat()

    return False


async def is_anime_complete(
    session: AsyncSession, media: Media, watched_episodes: Collection[int | None]
) -> bool:
    """Return True if these watches (episode numbers) finish an anime entry that has ended."""
    if not watched_episodes or await is_series_still_airing(session, media):
        return False
    row = (
        await session.execute(
            text("SELECT episodes, format FROM anime_entries WHERE media_id = :mid"),
            {"mid": media.id},
        )
    ).mappings().first()
    if row is None:
        return False
    if str(row["format"] or "").upper() == "MOVIE":
        return True
    return bool(row["episodes"]) and len(set(watched_episodes) - {None}) >= row["episodes"]


# ---------------------------------------------------------------------------
# Internal Helpers: Media Storage and Episode Counting
# ---------------------------------------------------------------------------
async def resolve_and_ensure_stored(
    session: AsyncSession,
    media_id: uuid.UUID,
) -> Media:
    """Verify media_id exists and ensure its details are stored in Postgres (R1, R3)."""
    media = await get_media_by_id(session, media_id)
    if media is None:
        raise TrackingNotFoundError(f"Media {media_id} not found.")

    if media.kind in TITLE_KINDS:
        await ensure_title_stored(session, media)
    elif media.kind in ("movie", "tv") and media.tmdb_id is not None:
        already_stored = await is_screen_media_stored(
            session,
            media.kind,  # type: ignore[arg-type]
            media.id,
        )
        if not already_stored:
            await ensure_stored(
                session,
                media.kind,  # type: ignore[arg-type]
                media.tmdb_id,
            )
    return media


async def get_aired_anime_episode_counts(
    session: AsyncSession,
    media_ids: Sequence[uuid.UUID],
) -> dict[uuid.UUID, int | None]:
    """Return the number of aired episodes per anime media_id (None when unknown)."""
    if not media_ids:
        return {}
    rows = (
        await session.execute(
            text(
                """
                SELECT ae.media_id, :aired AS aired
                FROM anime_entries ae
                WHERE ae.media_id = ANY(:mids)
                """.replace(":aired", AIRED_ANIME_EPISODES_SQL)
            ),
            {"mids": list(media_ids)},
        )
    ).mappings().all()
    return {row["media_id"]: row["aired"] for row in rows}


async def get_aired_anime_episode_count(
    session: AsyncSession,
    media_id: uuid.UUID,
) -> int | None:
    """Return the number of aired episodes for one anime (None when unknown)."""
    return (await get_aired_anime_episode_counts(session, [media_id])).get(media_id)


async def is_episode_released(
    session: AsyncSession,
    media: Media,
    season_number: int | None,
    episode_number: int | None,
) -> bool:
    """Return False for an individual episode that has not aired yet."""
    if episode_number is None:
        return True
    if media.kind == "anime" and season_number is None:
        aired = await get_aired_anime_episode_count(session, media.id)
        return aired is None or episode_number <= aired
    if media.kind == "tv" and season_number is not None and season_number > 0:
        air_date = (
            await session.execute(
                select(Episode.air_date).where(
                    Episode.show_media_id == media.id,
                    Episode.season_number == season_number,
                    Episode.episode_number == episode_number,
                )
            )
        ).scalar_one_or_none()
        return air_date is None or air_date <= datetime.now(UTC).date()
    return True


async def assert_episode_released(
    session: AsyncSession,
    media: Media,
    season_number: int | None,
    episode_number: int | None,
) -> None:
    """Reject watch events for individual episodes that have not aired yet (T-4)."""
    if not await is_episode_released(session, media, season_number, episode_number):
        raise InvalidPositionError("Cannot log watch events for an unreleased episode.")


async def mark_all_regular_episodes_watched(
    session: AsyncSession,
    user_id: uuid.UUID,
    media: Media,
    now: datetime,
) -> None:
    """Mark all regular (non-special) aired episodes as watched when marked Completed."""
    if media.kind == "tv":
        aired_positions = await get_stored_aired_episode_positions(session, media.id)
        if not aired_positions:
            return
        existing_rows = (
            await session.execute(
                select(WatchEvent.season_number, WatchEvent.episode_number).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == media.id,
                    WatchEvent.season_number > 0,
                    WatchEvent.episode_number.is_not(None),
                )
            )
        ).all()
        watched_set = {
            (int(s), int(e)) for s, e in existing_rows if s is not None and e is not None
        }
        missing = sorted(aired_positions - watched_set)
        for idx, (s_num, e_num) in enumerate(missing):
            session.add(
                WatchEvent(
                    user_id=user_id,
                    media_id=media.id,
                    season_number=s_num,
                    episode_number=e_num,
                    watched_at=now + timedelta(milliseconds=idx),
                    play_index=1,
                    source="app",
                    created_at=now,
                )
            )
        if missing:
            await session.flush()

    elif media.kind == "anime":
        aired_eps = await get_aired_anime_episode_count(session, media.id)
        if not aired_eps or aired_eps <= 0:
            return
        existing_anime_rows = (
            await session.execute(
                select(WatchEvent.episode_number).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == media.id,
                    WatchEvent.season_number.is_(None),
                    WatchEvent.episode_number.is_not(None),
                )
            )
        ).all()
        watched_eps = {int(e) for (e,) in existing_anime_rows if e is not None}
        missing_eps = [ep for ep in range(1, aired_eps + 1) if ep not in watched_eps]
        for idx, ep_num in enumerate(missing_eps):
            session.add(
                WatchEvent(
                    user_id=user_id,
                    media_id=media.id,
                    season_number=None,
                    episode_number=ep_num,
                    watched_at=now + timedelta(milliseconds=idx),
                    play_index=1,
                    source="app",
                    created_at=now,
                )
            )
        if missing_eps:
            await session.flush()
