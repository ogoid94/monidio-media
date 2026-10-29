"""Tracking episode validation, unreleased checks, and keyset cursor helpers."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.service import Media, get_media_by_id
from app.core.pagination import decode_cursor, encode_cursor
from app.screen.models import Episode, Movie, Show
from app.screen.service import (
    ensure_stored,
    get_stored_aired_episode_positions,
    is_screen_media_stored,
)
from app.tracking.exceptions import InvalidPositionError, TrackingNotFoundError
from app.tracking.models import WatchEvent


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

    raise InvalidPositionError(f"Unsupported media kind: {kind!r}")


# ---------------------------------------------------------------------------
# Unreleased Media Check
# ---------------------------------------------------------------------------
async def is_media_unreleased(session: AsyncSession, media: Media) -> bool:
    """Return True if the movie, TV show, or anime has not been released/aired yet."""
    today = datetime.now(UTC).date()
    today_iso = today.isoformat()

    if media.kind == "movie":
        rel_date = (
            await session.execute(
                select(Movie.release_date).where(Movie.media_id == media.id)
            )
        ).scalar_one_or_none()
        if isinstance(rel_date, Movie):
            rel_date = rel_date.release_date
        return rel_date is None or rel_date > today

    if media.kind == "tv":
        first_air = (
            await session.execute(
                select(Show.first_air_date).where(Show.media_id == media.id)
            )
        ).scalar_one_or_none()
        if isinstance(first_air, Show):
            first_air = first_air.first_air_date
        aired_ep_count = (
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
        if int(aired_ep_count or 0) > 0:
            return False
        return first_air is None or first_air > today

    if media.kind == "anime":
        row = (
            await session.execute(
                text(
                    "SELECT status, start_date FROM anime_entries WHERE media_id = :mid"
                ),
                {"mid": media.id},
            )
        ).mappings().first()
        if not row:
            return False
        if row["status"] == "NOT_YET_RELEASED":
            return True
        start_date = row["start_date"]
        return bool(
            start_date and len(str(start_date)) >= 10 and str(start_date)[:10] > today_iso
        )

    return False


# ---------------------------------------------------------------------------
# Internal Helpers: Media Storage and Episode Counting
# ---------------------------------------------------------------------------
async def resolve_and_ensure_stored(
    session: AsyncSession,
    media_id: uuid.UUID,
) -> Media:
    """Verify media_id exists and ensure Movie/TV details are stored in Postgres (R1, R3)."""
    media = await get_media_by_id(session, media_id)
    if media is None:
        raise TrackingNotFoundError(f"Media {media_id} not found.")

    if media.kind in ("movie", "tv") and media.tmdb_id is not None:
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


async def get_aired_anime_episode_count(
    session: AsyncSession,
    media_id: uuid.UUID,
) -> int | None:
    """Return the number of aired episodes for an anime media_id."""
    row = (
        await session.execute(
            text(
                """
                SELECT episodes, next_airing_episode, status
                FROM anime_entries
                WHERE media_id = :mid
                """
            ),
            {"mid": media_id},
        )
    ).mappings().first()
    if not row:
        return None
    status = str(row.get("status") or "").upper()
    if status == "NOT_YET_RELEASED":
        return 0
    episodes = int(row["episodes"]) if row.get("episodes") is not None else None
    next_ep = row.get("next_airing_episode")
    if status == "RELEASING" and next_ep is not None:
        aired = max(0, int(next_ep) - 1)
        return min(aired, episodes) if (episodes is not None and episodes > 0) else aired
    return episodes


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
