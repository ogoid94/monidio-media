"""Tracking watch events, bulk logging, unwatch, and full tracking state queries."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import and_, delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.service import Media
from app.core.errors import ConflictError
from app.screen.models import Episode
from app.screen.service import get_stored_aired_episode_positions
from app.tracking.episodes import (
    _row_to_dict,
    assert_episode_released,
    decode_tracking_cursor,
    encode_tracking_cursor,
    get_aired_anime_episode_count,
    is_media_unreleased,
    is_series_still_airing,
    resolve_and_ensure_stored,
    validate_position,
)
from app.tracking.exceptions import InvalidPositionError, TrackingNotFoundError
from app.tracking.library import (
    ensure_auto_library_entry,
    fetch_media_metadata_map,
    title_matches,
)
from app.tracking.models import LibraryEntry, WatchEvent
from app.tracking.schemas import (
    WatchEventBulkCreateRequest,
    WatchEventBulkEpisodeItem,
    WatchEventCreateRequest,
    WatchEventResponse,
    WatchEventsPageResponse,
    WatchEventUnwatchRequest,
    WatchEventUpdateRequest,
)


async def _flush_watch_event(session: AsyncSession) -> None:
    """Flush a new or edited watch event, reporting an exact duplicate as 409."""
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("This watch is already logged at that date and time.") from exc


async def _next_undated_play_index(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    season_number: int | None,
    episode_number: int | None,
    source: str,
) -> int:
    """Return the next free play_index for undated events at one position."""
    stmt = select(func.coalesce(func.max(WatchEvent.play_index), 0)).where(
        WatchEvent.user_id == user_id,
        WatchEvent.media_id == media_id,
        WatchEvent.season_number.is_not_distinct_from(season_number),
        WatchEvent.episode_number.is_not_distinct_from(episode_number),
        WatchEvent.watched_at.is_(None),
        WatchEvent.source == source,
    )
    return int((await session.execute(stmt)).scalar_one() or 0) + 1


async def _sync_library_status_after_watch_change(
    session: AsyncSession,
    user_id: uuid.UUID,
    media: Media,
    now: datetime,
) -> None:
    """Sync library entry status and auto-follow based on watch events and series air status."""
    entry = (
        await session.execute(
            select(LibraryEntry).where(
                LibraryEntry.user_id == user_id,
                LibraryEntry.media_id == media.id,
            )
        )
    ).scalar_one_or_none()

    if media.kind == "movie":
        watch_cnt = int(
            (
                await session.execute(
                    select(func.count(WatchEvent.id)).where(
                        WatchEvent.user_id == user_id,
                        WatchEvent.media_id == media.id,
                    )
                )
            ).scalar_one()
            or 0
        )
        if watch_cnt > 0:
            if entry is None:
                session.add(
                    LibraryEntry(
                        user_id=user_id,
                        media_id=media.id,
                        status="completed",
                        is_followed=True,
                        status_updated_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )
            else:
                entry.status = "completed"
                entry.is_followed = True
                entry.status_updated_at = now
                entry.updated_at = now
        elif entry is not None and entry.status in ("completed", "watching"):
            if not (entry.notes and entry.notes.strip()):
                await session.delete(entry)
            else:
                entry.status = "plan_to_watch"
                entry.status_updated_at = now
                entry.updated_at = now
        await session.flush()
        return

    # TV or Anime
    still_airing = await is_series_still_airing(session, media)

    if media.kind == "tv":
        aired_positions = await get_stored_aired_episode_positions(session, media.id)
        watched_tv_rows = (
            await session.execute(
                select(WatchEvent.season_number, WatchEvent.episode_number).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == media.id,
                    WatchEvent.season_number > 0,
                    WatchEvent.episode_number.is_not(None),
                )
            )
        ).all()
        watched_tv_set = {
            (int(s), int(e)) for s, e in watched_tv_rows if s is not None and e is not None
        }
        has_watches = len(watched_tv_set) > 0
        all_completed = (
            not still_airing
            and bool(aired_positions)
            and aired_positions.issubset(watched_tv_set)
        )
    else:
        # Anime
        res = await session.execute(
            text("SELECT episodes, format FROM anime_entries WHERE media_id = :mid"),
            {"mid": media.id},
        )
        row = _row_to_dict(res)
        total_eps = int(row["episodes"]) if row and row.get("episodes") is not None else None
        is_movie_fmt = bool(row and str(row.get("format") or "").upper() == "MOVIE")

        watched_anime_eps = (
            await session.scalars(
                select(WatchEvent.episode_number).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == media.id,
                    WatchEvent.season_number.is_(None),
                )
            )
        ).all()
        has_watches = len(watched_anime_eps) > 0
        watched_eps = {int(e) for e in watched_anime_eps if e is not None}

        if (is_movie_fmt and has_watches and not still_airing) or (
            not still_airing
            and total_eps is not None
            and total_eps > 0
            and len(watched_eps) >= total_eps
        ):
            all_completed = True
        else:
            all_completed = False

    if all_completed:
        if entry is None:
            session.add(
                LibraryEntry(
                    user_id=user_id,
                    media_id=media.id,
                    status="completed",
                    is_followed=True,
                    status_updated_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            if entry.status not in ("watching", "completed"):
                entry.is_followed = True
            entry.status = "completed"
            entry.status_updated_at = now
            entry.updated_at = now
    elif has_watches:
        if entry is None:
            session.add(
                LibraryEntry(
                    user_id=user_id,
                    media_id=media.id,
                    status="watching",
                    is_followed=True,
                    status_updated_at=now,
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            if entry.status == "plan_to_watch":
                entry.is_followed = True
            if entry.status in ("completed", "plan_to_watch"):
                entry.status = "watching"
                entry.status_updated_at = now
            entry.updated_at = now
    elif entry is not None and entry.status in ("completed", "watching"):
        if not (entry.notes and entry.notes.strip()):
            await session.delete(entry)
        else:
            entry.status = "plan_to_watch"
            entry.status_updated_at = now
            entry.updated_at = now

    await session.flush()


async def _sync_completion_and_follow_after_watch(
    session: AsyncSession,
    user_id: uuid.UUID,
    media: Media,
    entry: LibraryEntry | None = None,
    now: datetime | None = None,
) -> None:
    """Backwards-compatible wrapper around _sync_library_status_after_watch_change."""
    await _sync_library_status_after_watch_change(
        session, user_id, media, now or datetime.now(UTC)
    )


def _resume_if_dropped(entry: LibraryEntry, now: datetime) -> None:
    """Move a Dropped title back to Watching when a new watch is logged (T-14)."""
    if entry.status == "dropped":
        entry.status = "watching"
        entry.status_updated_at = now
        entry.updated_at = now


async def record_watch_event(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: WatchEventCreateRequest,
) -> WatchEventResponse:
    """Record a watch event and auto-create library entry if missing."""
    now = datetime.now(UTC)
    media = await resolve_and_ensure_stored(session, req.media_id)
    if await is_media_unreleased(session, media):
        raise InvalidPositionError("Cannot log watch events for an unreleased title.")

    validate_position(
        media.kind,
        req.season_number,
        req.episode_number,
        target_type="watch_event",
    )
    await assert_episode_released(session, media, req.season_number, req.episode_number)

    is_movie_watch = (media.kind == "movie") or (
        media.kind == "anime" and req.season_number is None and req.episode_number is None
    )
    entry = await ensure_auto_library_entry(
        session, user_id, media, now, mark_completed=is_movie_watch
    )
    _resume_if_dropped(entry, now)

    if req.unknown_date:
        play_index = await _next_undated_play_index(
            session, user_id, media.id, req.season_number, req.episode_number, "app"
        )
        watched_at = None
    else:
        watched_at = req.watched_at if req.watched_at is not None else now
        play_index = 1
        if req.watched_at is None:
            collision = await session.execute(
                select(WatchEvent.id).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == media.id,
                    WatchEvent.season_number.is_not_distinct_from(req.season_number),
                    WatchEvent.episode_number.is_not_distinct_from(req.episode_number),
                    WatchEvent.watched_at == watched_at,
                )
            )
            if collision.first() is not None:
                watched_at = watched_at + timedelta(milliseconds=1)

    event = WatchEvent(
        user_id=user_id,
        media_id=media.id,
        season_number=req.season_number,
        episode_number=req.episode_number,
        watched_at=watched_at,
        play_index=play_index,
        source="app",
        created_at=now,
    )
    session.add(event)
    await _flush_watch_event(session)

    await _sync_completion_and_follow_after_watch(session, user_id, media, entry, now)
    await session.flush()

    meta_map = await fetch_media_metadata_map(session, [media.id])
    meta = meta_map.get(media.id, {})
    return WatchEventResponse(
        id=event.id,
        user_id=event.user_id,
        media_id=event.media_id,
        kind=media.kind,
        tmdb_id=media.tmdb_id,
        anilist_id=media.anilist_id,
        title=meta.get("title") or media.title or "Untitled",
        poster_path=meta.get("poster_path"),
        season_number=event.season_number,
        episode_number=event.episode_number,
        watched_at=event.watched_at,
        play_index=event.play_index,
        source=event.source,
        created_at=event.created_at,
    )


async def bulk_record_watch_events(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: WatchEventBulkCreateRequest,
) -> int:
    """Atomically record multiple episode watch events without race conditions."""
    now = datetime.now(UTC)
    touched_media: dict[uuid.UUID, tuple[Media, LibraryEntry]] = {}
    count = 0

    for idx, item in enumerate(req.items):
        if item.media_id not in touched_media:
            media = await resolve_and_ensure_stored(session, item.media_id)
            if await is_media_unreleased(session, media):
                raise InvalidPositionError("Cannot log watch events for an unreleased title.")
            entry = await ensure_auto_library_entry(session, user_id, media, now)
            _resume_if_dropped(entry, now)
            touched_media[item.media_id] = (media, entry)
        else:
            media, entry = touched_media[item.media_id]

        validate_position(
            media.kind,
            item.season_number,
            item.episode_number,
            target_type="watch_event",
        )
        await assert_episode_released(session, media, item.season_number, item.episode_number)

        event = WatchEvent(
            user_id=user_id,
            media_id=media.id,
            season_number=item.season_number,
            episode_number=item.episode_number,
            watched_at=now + timedelta(milliseconds=idx),
            play_index=1,
            source="app",
            created_at=now,
        )
        session.add(event)
        count += 1

    await session.flush()

    for media, entry in touched_media.values():
        await _sync_completion_and_follow_after_watch(session, user_id, media, entry, now)

    if count > 0:
        await session.flush()

    return count


async def unwatch_media_positions(
    session: AsyncSession,
    user_id: uuid.UUID,
    payload: WatchEventUnwatchRequest,
) -> int:
    """Remove watch events for an episode, list of episodes, season, or whole title."""
    media = await session.get(Media, payload.media_id)
    if media is None:
        raise TrackingNotFoundError(f"Media {payload.media_id} not found.")

    conditions = [
        WatchEvent.user_id == user_id,
        WatchEvent.media_id == payload.media_id,
    ]

    if payload.episode_numbers:
        conditions.append(WatchEvent.season_number.is_not_distinct_from(payload.season_number))
        conditions.append(WatchEvent.episode_number.in_(payload.episode_numbers))
    elif payload.episode_number is not None:
        conditions.append(WatchEvent.season_number.is_not_distinct_from(payload.season_number))
        conditions.append(WatchEvent.episode_number == payload.episode_number)
    elif payload.season_number is not None:
        conditions.append(WatchEvent.season_number == payload.season_number)

    res = await session.execute(delete(WatchEvent).where(*conditions))
    removed = int(getattr(res, "rowcount", 0) or 0)

    if removed > 0:
        await _sync_library_status_after_watch_change(
            session, user_id, media, datetime.now(UTC)
        )

    return removed


async def record_full_title_watch(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
) -> int:
    """Complete all unwatched aired episodes for a TV show or Anime, or log a full rewatch pass."""
    media = await session.get(Media, media_id)
    if media is None:
        raise TrackingNotFoundError(f"Media {media_id} not found.")
    if await is_media_unreleased(session, media):
        raise InvalidPositionError("Cannot log watch events for an unreleased title.")

    today = datetime.now(UTC).date()
    positions: list[tuple[int | None, int]] = []

    if media.kind == "tv":
        ep_rows = (
            await session.execute(
                select(Episode.season_number, Episode.episode_number)
                .where(
                    Episode.show_media_id == media_id,
                    Episode.season_number > 0,
                    Episode.air_date.is_not(None),
                    Episode.air_date <= today,
                )
                .order_by(Episode.season_number.asc(), Episode.episode_number.asc())
            )
        ).all()
        positions = [(int(s), int(e)) for s, e in ep_rows]
    elif media.kind == "anime":
        aired_eps = await get_aired_anime_episode_count(session, media_id)
        if aired_eps and aired_eps > 0:
            positions = [(None, ep_num) for ep_num in range(1, aired_eps + 1)]
    else:
        await record_watch_event(
            session, user_id, WatchEventCreateRequest(media_id=media_id)
        )
        return 1

    if not positions:
        return 0

    watched_rows = (
        await session.execute(
            select(WatchEvent.season_number, WatchEvent.episode_number).where(
                WatchEvent.user_id == user_id,
                WatchEvent.media_id == media_id,
            )
        )
    ).all()
    watched_set = {(s, e) for s, e in watched_rows if e is not None}

    unwatched = [pos for pos in positions if pos not in watched_set]
    target_positions = unwatched if unwatched else positions

    bulk_items = [
        WatchEventBulkEpisodeItem(
            media_id=media_id,
            season_number=s_num,
            episode_number=e_num,
        )
        for s_num, e_num in target_positions
    ]
    created = 0
    for i in range(0, len(bulk_items), 500):
        chunk = bulk_items[i : i + 500]
        created += await bulk_record_watch_events(
            session, user_id, WatchEventBulkCreateRequest(items=chunk)
        )

    await _sync_library_status_after_watch_change(session, user_id, media, datetime.now(UTC))

    return created


async def update_watch_event_date(
    session: AsyncSession,
    user_id: uuid.UUID,
    event_id: uuid.UUID,
    req: WatchEventUpdateRequest,
) -> WatchEventResponse:
    """Update watched_at on an existing watch event owned by user_id (PRD T-6)."""
    stmt = select(WatchEvent).where(
        WatchEvent.id == event_id,
        WatchEvent.user_id == user_id,
    )
    event = (await session.execute(stmt)).scalar_one_or_none()
    if event is None:
        raise TrackingNotFoundError(f"Watch event {event_id} not found.")

    if req.watched_at is not None:
        event.play_index = 1
    elif event.watched_at is not None:
        event.play_index = await _next_undated_play_index(
            session,
            user_id,
            event.media_id,
            event.season_number,
            event.episode_number,
            event.source,
        )
    event.watched_at = req.watched_at
    await _flush_watch_event(session)

    meta_map = await fetch_media_metadata_map(session, [event.media_id])
    meta = meta_map.get(event.media_id, {})
    return WatchEventResponse(
        id=event.id,
        user_id=event.user_id,
        media_id=event.media_id,
        kind=meta.get("kind", "movie"),
        tmdb_id=meta.get("tmdb_id"),
        anilist_id=meta.get("anilist_id"),
        title=meta.get("title") or "Untitled",
        poster_path=meta.get("poster_path"),
        season_number=event.season_number,
        episode_number=event.episode_number,
        watched_at=event.watched_at,
        play_index=event.play_index,
        source=event.source,
        created_at=event.created_at,
    )


async def delete_watch_event(
    session: AsyncSession,
    user_id: uuid.UUID,
    event_id: uuid.UUID,
) -> None:
    """Delete a watch event owned by user_id."""
    stmt = select(WatchEvent).where(
        WatchEvent.id == event_id,
        WatchEvent.user_id == user_id,
    )
    event = (await session.execute(stmt)).scalar_one_or_none()
    if event is None:
        raise TrackingNotFoundError(f"Watch event {event_id} not found.")

    media_id = event.media_id
    await session.delete(event)
    await session.flush()

    media = await session.get(Media, media_id)
    if media is not None:
        await _sync_library_status_after_watch_change(
            session, user_id, media, datetime.now(UTC)
        )


async def list_watch_events(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    media_id: uuid.UUID | None = None,
    kind: Literal["movie", "tv", "anime"] | None = None,
    q: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> WatchEventsPageResponse:
    """Keyset-paginated watch history ordered by (watched_at DESC NULLS LAST, id DESC)."""
    stmt = select(WatchEvent).where(WatchEvent.user_id == user_id)
    if media_id is not None:
        stmt = stmt.where(WatchEvent.media_id == media_id)
    if kind is not None or (q and q.strip()):
        stmt = stmt.join(Media, Media.id == WatchEvent.media_id)
        if kind is not None:
            stmt = stmt.where(Media.kind == kind)
        if q and q.strip():
            stmt = stmt.where(title_matches(q))

    if cursor:
        raw_ts, raw_id = decode_tracking_cursor(cursor)
        cursor_id = uuid.UUID(raw_id)
        if raw_ts is not None:
            cursor_ts = datetime.fromisoformat(str(raw_ts))
            stmt = stmt.where(
                or_(
                    WatchEvent.watched_at.is_(None),
                    WatchEvent.watched_at < cursor_ts,
                    and_(
                        WatchEvent.watched_at == cursor_ts,
                        WatchEvent.id < cursor_id,
                    ),
                )
            )
        else:
            stmt = stmt.where(
                and_(
                    WatchEvent.watched_at.is_(None),
                    WatchEvent.id < cursor_id,
                )
            )

    stmt = stmt.order_by(
        WatchEvent.watched_at.desc().nulls_last(),
        WatchEvent.id.desc(),
    ).limit(limit + 1)

    rows = list((await session.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    kept = rows[:limit]
    meta_map = await fetch_media_metadata_map(session, [e.media_id for e in kept])

    items = [
        WatchEventResponse(
            id=ev.id,
            user_id=ev.user_id,
            media_id=ev.media_id,
            kind=meta_map.get(ev.media_id, {}).get("kind", "movie"),
            tmdb_id=meta_map.get(ev.media_id, {}).get("tmdb_id"),
            anilist_id=meta_map.get(ev.media_id, {}).get("anilist_id"),
            title=meta_map.get(ev.media_id, {}).get("title", "Untitled"),
            poster_path=meta_map.get(ev.media_id, {}).get("poster_path"),
            season_number=ev.season_number,
            episode_number=ev.episode_number,
            watched_at=ev.watched_at,
            play_index=ev.play_index,
            source=ev.source,
            created_at=ev.created_at,
        )
        for ev in kept
    ]

    next_cursor = (
        encode_tracking_cursor(
            kept[-1].watched_at.isoformat() if kept[-1].watched_at else None,
            str(kept[-1].id),
        )
        if has_more and kept
        else None
    )
    return WatchEventsPageResponse(items=items, next_cursor=next_cursor)

