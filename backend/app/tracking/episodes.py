"""Tracking episode validation, unreleased checks, and keyset cursor helpers."""

from __future__ import annotations

import contextlib
import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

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
# Unreleased Media & Airing Series Checks
# ---------------------------------------------------------------------------
_UNRELEASED_TV_STATUSES = frozenset({"planned", "in production", "rumored", "pilot"})
_ONGOING_TV_STATUSES = frozenset(
    {"returning series", "in production", "planned", "pilot", "rumored"}
)
_ONGOING_ANIME_STATUSES = frozenset({"RELEASING", "NOT_YET_RELEASED", "HIATUS"})


def _row_to_dict(result: Any) -> dict[str, Any] | None:
    """Extract a dictionary mapping from a result object safely."""
    if result is None:
        return None
    if hasattr(result, "mappings"):
        with contextlib.suppress(Exception):
            m = result.mappings()
            first_m = m.first() if hasattr(m, "first") else None
            if first_m is not None:
                return dict(first_m)
    if hasattr(result, "first"):
        with contextlib.suppress(Exception):
            first_row = result.first()
            if first_row is not None:
                if isinstance(first_row, dict):
                    return first_row
                if hasattr(first_row, "_mapping"):
                    return dict(first_row._mapping)
                if hasattr(first_row, "__dict__"):
                    return {k: v for k, v in first_row.__dict__.items() if not k.startswith("_")}
    if hasattr(result, "scalar_one_or_none"):
        with contextlib.suppress(Exception):
            s = result.scalar_one_or_none()
            if s is not None and hasattr(s, "__dict__"):
                return {k: v for k, v in s.__dict__.items() if not k.startswith("_")}
    return None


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

        show_status_res = (
            await session.execute(
                select(Show.status).where(Show.media_id == media.id)
            )
        ).scalar_one_or_none()
        show_status = (
            str(
                show_status_res.status
                if isinstance(show_status_res, Show)
                else (show_status_res or "")
            )
            .strip()
            .lower()
        )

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
        aired_val = 0
        if isinstance(aired_ep_count, (int, float)) or (
            isinstance(aired_ep_count, str) and aired_ep_count.isdigit()
        ):
            aired_val = int(aired_ep_count)
        elif isinstance(aired_ep_count, (tuple, list)) and aired_ep_count:
            aired_val = int(aired_ep_count[0]) if isinstance(aired_ep_count[0], (int, float)) else 0

        if aired_val > 0:
            return False
        if show_status in _UNRELEASED_TV_STATUSES:
            return True
        return first_air is None or first_air > today

    if media.kind == "anime":
        res = await session.execute(
            text(
                "SELECT status, start_date, season_year "
                "FROM anime_entries WHERE media_id = :mid"
            ),
            {"mid": media.id},
        )
        row = _row_to_dict(res)
        if not row:
            return False
        status_upper = str(row.get("status") or "").strip().upper()
        if status_upper in ("NOT_YET_RELEASED", "NOT_YET_AIRED"):
            return True
        start_date = str(row["start_date"]).strip() if row.get("start_date") else ""
        if start_date:
            if len(start_date) >= 10 and start_date[:10] > today_iso:
                return True
            if len(start_date) == 7 and start_date > today_iso[:7]:
                return True
            if len(start_date) == 4 and start_date.isdigit() and int(start_date) > today.year:
                return True
        elif row.get("season_year") is not None and int(row["season_year"]) > today.year:
            return True
        return False

    return False


async def is_series_still_airing(session: AsyncSession, media: Media) -> bool:
    """Return True if a TV show or anime is still ongoing/releasing or has unaired episodes."""
    if await is_media_unreleased(session, media):
        return True

    today = datetime.now(UTC).date()
    today_iso = today.isoformat()

    if media.kind == "tv":
        show_status_res = (
            await session.execute(
                select(Show.status).where(Show.media_id == media.id)
            )
        ).scalar_one_or_none()
        show_status = (
            str(
                show_status_res.status
                if isinstance(show_status_res, Show)
                else (show_status_res or "")
            )
            .strip()
            .lower()
        )
        if show_status in _ONGOING_TV_STATUSES:
            return True

        next_air_res = (
            await session.execute(
                select(Show.next_episode_air_date).where(Show.media_id == media.id)
            )
        ).scalar_one_or_none()
        next_air = (
            next_air_res.next_episode_air_date
            if isinstance(next_air_res, Show)
            else next_air_res
        )
        if isinstance(next_air, datetime):
            if next_air.date() > today:
                return True
        elif isinstance(next_air, date) and next_air > today:
            return True

        season_air_dates = (
            await session.execute(
                select(Season.air_date, Season.episode_count).where(
                    Season.show_media_id == media.id,
                    Season.season_number > 0,
                )
            )
        ).all()
        for s_row in season_air_dates:
            s_air = (
                s_row[0] if isinstance(s_row, tuple) else getattr(s_row, "air_date", None)
            )
            s_cnt = (
                s_row[1]
                if isinstance(s_row, tuple) and len(s_row) > 1
                else getattr(s_row, "episode_count", None)
            )
            if isinstance(s_air, datetime):
                if s_air.date() > today:
                    return True
            elif isinstance(s_air, date) and s_air > today:
                return True
            if s_air is None and (s_cnt is None or int(s_cnt) > 0):
                return True

        ep_res = (
            await session.execute(
                select(Episode.air_date).where(
                    Episode.show_media_id == media.id,
                    Episode.season_number > 0,
                )
            )
        ).all()
        if not ep_res:
            return True
        ep_dates: list[date | None] = []
        for item in ep_res:
            if isinstance(item, tuple):
                ep_dates.append(item[-1])
            elif hasattr(item, "_mapping") and "air_date" in item._mapping:
                ep_dates.append(item._mapping["air_date"])
            elif isinstance(item, dict) and "air_date" in item:
                ep_dates.append(item["air_date"])
            elif hasattr(item, "air_date"):
                ep_dates.append(item.air_date)
            elif isinstance(item, (date, datetime)):
                ep_dates.append(item.date() if isinstance(item, datetime) else item)
            else:
                ep_dates.append(None)

        def _is_future_or_tba(d: Any) -> bool:
            if d is None:
                return True
            if isinstance(d, datetime):
                return d.date() > today
            if isinstance(d, date):
                return d > today
            return False

        return any(_is_future_or_tba(d) for d in ep_dates)

    if media.kind == "anime":
        res = await session.execute(
            text(
                """
                SELECT status, episodes, next_airing_episode, end_date
                FROM anime_entries
                WHERE media_id = :mid
                """
            ),
            {"mid": media.id},
        )
        anime_row = _row_to_dict(res)
        if not anime_row:
            return False
        status_upper = str(anime_row.get("status") or "").strip().upper()
        if status_upper in _ONGOING_ANIME_STATUSES:
            return True
        if anime_row.get("next_airing_episode") is not None:
            return True
        episodes = anime_row.get("episodes")
        if (episodes is None or int(episodes) <= 0) and status_upper != "FINISHED":
            return True
        end_date = str(anime_row["end_date"]).strip() if anime_row.get("end_date") else ""
        return bool(len(end_date) >= 10 and end_date[:10] > today_iso)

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
    elif media.kind == "anime" and media.anilist_id is not None:
        try:
            from app.catalog.anibridge import AniBridgeMapping

            ab_tid = (
                await session.execute(
                    select(AniBridgeMapping.target_id).where(
                        AniBridgeMapping.source_provider == "anilist",
                        AniBridgeMapping.source_id == media.anilist_id,
                        AniBridgeMapping.target_provider == "tmdb",
                    )
                )
            ).scalars().first()
            if ab_tid is None:
                ab_tid = (
                    await session.execute(
                        select(AniBridgeMapping.source_id).where(
                            AniBridgeMapping.target_provider == "anilist",
                            AniBridgeMapping.target_id == media.anilist_id,
                            AniBridgeMapping.source_provider == "tmdb",
                        )
                    )
                ).scalars().first()
            if ab_tid is not None:
                stored = await session.execute(
                    select(Show.media_id).where(Show.tmdb_id == int(ab_tid))
                )
                if stored.scalar_one_or_none() is None:
                    await ensure_stored(
                        session,
                        "tv",
                        int(ab_tid),
                        reject_anime=False,
                    )
        except Exception as exc:
            logger.debug("Optional anime TMDB ensure_stored skipped: %s", exc)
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


async def assert_episode_released(
    session: AsyncSession,
    media: Media,
    season_number: int | None,
    episode_number: int | None,
) -> None:
    """Reject watch events for individual episodes that have not aired yet (T-4)."""
    if episode_number is None:
        return
    if media.kind == "anime" and season_number is None:
        aired = await get_aired_anime_episode_count(session, media.id)
        if aired is not None and episode_number > aired:
            raise InvalidPositionError("Cannot log watch events for an unreleased episode.")
    elif media.kind == "tv" and season_number is not None and season_number > 0:
        air_date = (
            await session.execute(
                select(Episode.air_date).where(
                    Episode.show_media_id == media.id,
                    Episode.season_number == season_number,
                    Episode.episode_number == episode_number,
                )
            )
        ).scalar_one_or_none()
        if air_date is not None and air_date > datetime.now(UTC).date():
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
