"""Tracking rules for books, board games and video games (PRD §13).

They are tracked as whole titles: no seasons, episodes or "next" item. Their history is a
list of finished reads, plays or playthroughs, stored as watch events.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.boardgames import service as boardgames
from app.books import service as books
from app.catalog.service import Media
from app.games import service as games
from app.tracking.exceptions import InvalidPositionError, TrackingNotFoundError
from app.tracking.models import LibraryEntry, WatchEvent
from app.tracking.schemas import LibraryEntryUpsertRequest

#: Marking Read or Completed again within this time doesn't log a second finish
REPEAT_FINISH_AFTER = timedelta(hours=24)


async def ensure_title_stored(session: AsyncSession, media: Media) -> None:
    """Make sure the details of a tracked title are in the database."""
    if media.kind == "book":
        await books.ensure_stored(session, media)
    elif media.kind == "game":
        await games.ensure_stored(session, media)
    elif not await boardgames.get_summaries_by_media_ids(session, [media.id]):
        raise TrackingNotFoundError("This board game isn't in the catalogue. You can add it.")


async def get_title_summaries(
    session: AsyncSession, media_rows: Sequence[Media]
) -> dict[uuid.UUID, dict[str, Any]]:
    """Return title, year and cover by media_id for all three kinds."""
    ids: dict[str, list[uuid.UUID]] = {"book": [], "boardgame": [], "game": []}
    for media in media_rows:
        if media.kind in ids:
            ids[media.kind].append(media.id)
    return {
        **await books.get_summaries_by_media_ids(session, ids["book"]),
        **await boardgames.get_summaries_by_media_ids(session, ids["boardgame"]),
        **await games.get_summaries_by_media_ids(session, ids["game"]),
    }


async def is_title_unreleased(session: AsyncSession, media: Media) -> bool:
    """Only video games can be tracked before their release (S-13)."""
    return media.kind == "game" and await games.is_game_unreleased(session, media.id)


async def _get_or_create_entry(
    session: AsyncSession, user_id: uuid.UUID, media: Media, status: str, now: datetime
) -> tuple[LibraryEntry, bool]:
    """Return (locked entry, created). `status` is only used for a new entry.

    The lock makes a second request for the same title wait (a double tap), so it sees what
    the first one saved instead of failing or logging a second finish.
    """
    inserted = await session.execute(
        pg_insert(LibraryEntry)
        .values(
            user_id=user_id,
            media_id=media.id,
            status=status,
            is_followed=False,
            status_updated_at=now,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=[LibraryEntry.user_id, LibraryEntry.media_id])
        .returning(LibraryEntry.id)
    )
    created = inserted.first() is not None
    entry = (
        await session.execute(
            select(LibraryEntry)
            .where(LibraryEntry.user_id == user_id, LibraryEntry.media_id == media.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    return entry, created


def _set_status(entry: LibraryEntry, status: str, now: datetime) -> None:
    if entry.status != status:
        entry.status = status
        entry.status_updated_at = now
    entry.updated_at = now


async def ensure_title_entry(
    session: AsyncSession, user_id: uuid.UUID, media: Media, now: datetime
) -> LibraryEntry:
    """Return the library entry, creating it as Read/Played/Completed when missing (T-14)."""
    entry, _ = await _get_or_create_entry(session, user_id, media, "completed", now)
    return entry


async def apply_logged_finish(
    session: AsyncSession, user_id: uuid.UUID, media: Media, now: datetime
) -> None:
    """Update the status when a read, play or playthrough is logged (S-5)."""
    entry = await ensure_title_entry(session, user_id, media, now)
    if media.kind == "boardgame" and entry.status == "watching":
        entry.updated_at = now
    else:
        _set_status(entry, "completed", now)
    await session.flush()


async def _log_finish_if_new(
    session: AsyncSession,
    user_id: uuid.UUID,
    media: Media,
    previous_status: str | None,
    now: datetime,
) -> None:
    """Log a finish dated now for a title marked Read or Completed (S-4)."""
    last_logged = await session.scalar(
        select(WatchEvent.created_at)
        .where(WatchEvent.user_id == user_id, WatchEvent.media_id == media.id)
        .order_by(WatchEvent.created_at.desc())
        .limit(1)
    )
    is_repeat = previous_status == "watching" and (
        last_logged is not None and last_logged < now - REPEAT_FINISH_AFTER
    )
    if last_logged is None or is_repeat:
        session.add(
            WatchEvent(
                user_id=user_id,
                media_id=media.id,
                watched_at=now,
                play_index=1,
                source="app",
                created_at=now,
            )
        )


async def save_title_entry(
    session: AsyncSession, user_id: uuid.UUID, media: Media, req: LibraryEntryUpsertRequest
) -> LibraryEntry:
    """Create or update the library entry of a book, board game or video game."""
    now = datetime.now(UTC)
    is_game = media.kind == "game"
    if req.is_followed and not is_game:
        raise InvalidPositionError("Books and board games can't be followed.")
    if not is_game and (req.hours_played is not None or req.platform is not None):
        raise InvalidPositionError("Only video games have hours played and a platform.")
    unreleased = await is_title_unreleased(session, media)
    if unreleased and req.status not in (None, "plan_to_watch"):
        raise InvalidPositionError("Unreleased titles can only be marked as plan_to_watch.")

    entry, created = await _get_or_create_entry(
        session, user_id, media, req.status or "plan_to_watch", now
    )
    previous_status = None if created else entry.status
    if req.status is not None:
        _set_status(entry, req.status, now)
    entry.updated_at = now

    if req.is_followed is not None:
        entry.is_followed = req.is_followed
    elif unreleased and entry.status == "plan_to_watch" and previous_status != "plan_to_watch":
        entry.is_followed = True  # shows the release date in the calendar (S-13)

    if "notes" in req.model_fields_set:
        entry.notes = req.notes
        entry.notes_updated_at = now
    if "hours_played" in req.model_fields_set:
        entry.hours_played = req.hours_played
    if "platform" in req.model_fields_set:
        entry.platform = (req.platform or "").strip() or None

    # Being "Played" doesn't say when a board game was played, so nothing is logged for it
    if req.status == "completed" and media.kind != "boardgame":
        await _log_finish_if_new(session, user_id, media, previous_status, now)
    await session.flush()
    await session.refresh(entry)  # the database sets updated_at itself on a new entry
    return entry
