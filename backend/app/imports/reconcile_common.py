"""Shared reconciliation primitives, ±1h deduplication, and advisory locking for imports."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.kinds import TITLE_KINDS
from app.catalog.service import get_media_by_id
from app.core.datetime_utils import ensure_utc as _ensure_utc
from app.imports.models import UserSourceSync
from app.imports.schemas import (
    ImportCounts,
    ImportDecisionEntry,
    ImportReport,
    ImportSourceLiteral,
)
from app.screen.service import get_stored_aired_episode_positions
from app.tracking.episodes import is_anime_complete, is_media_unreleased, is_series_still_airing
from app.tracking.models import LibraryEntry, Rating, WatchEvent

logger = logging.getLogger(__name__)

type EventsCache = dict[tuple[uuid.UUID, int | None, int | None], list[WatchEvent]]

# Process-local fallback lock for non-PostgreSQL test environments
_LOCAL_IMPORT_LOCKS: dict[uuid.UUID, asyncio.Lock] = {}

MAX_REPORT_ENTRIES = 200

#: Their dates are often missing, or only as exact as a day
INEXACT_SOURCES = ("mal", "stremio", "nuvio")
DAY_TOLERANCE = timedelta(hours=24)
SAME_WATCH_TOLERANCE = timedelta(hours=1)


def append_report_decision(
    report_list: list[ImportDecisionEntry],
    entry: ImportDecisionEntry,
) -> None:
    """Append a decision entry if under the MAX_REPORT_ENTRIES limit to prevent JSON bloat."""
    if len(report_list) < MAX_REPORT_ENTRIES:
        report_list.append(entry)


async def load_watch_events(
    session: AsyncSession, user_id: uuid.UUID, media_ids: Collection[uuid.UUID] | None = None
) -> EventsCache:
    """Return the user's watches by title and position, as `reconcile_watch_event` expects."""
    stmt = select(WatchEvent).where(WatchEvent.user_id == user_id)
    if media_ids is not None:
        stmt = stmt.where(WatchEvent.media_id.in_(media_ids))
    cache: EventsCache = {}
    for event in (await session.execute(stmt)).scalars().all():
        position = (event.media_id, event.season_number, event.episode_number)
        cache.setdefault(position, []).append(event)
    return cache


async def acquire_user_import_lock(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Acquire transaction-scoped advisory lock per user (DATA_MODEL §8, R46)."""
    bind = session.get_bind()
    dialect = getattr(bind.dialect, "name", "") if bind is not None else ""
    if dialect == "postgresql":
        await session.execute(
            text(
                "SELECT pg_advisory_xact_lock(hashtext('import'), hashtext(:user_id_str))"
            ),
            {"user_id_str": str(user_id)},
        )


def should_apply_field_change(
    *,
    existing_val: Any,
    new_val: Any,
    imported_ts: datetime | None,
    existing_updated_at: datetime | None,
    last_import_at: datetime | None,
) -> tuple[bool, str]:
    """Evaluate DATA_MODEL §8 'most recent change wins' conflict rule.

    Returns (should_apply, reason).
    """
    if new_val is None:
        return False, "Empty imported value"

    if existing_val == new_val:
        return False, "Unchanged (matches current value)"

    imp_utc = _ensure_utc(imported_ts)
    ex_utc = _ensure_utc(existing_updated_at)
    sync_utc = _ensure_utc(last_import_at)

    if imp_utc is not None:
        if ex_utc is None or imp_utc > ex_utc:
            return True, "Imported timestamp is newer"
        return False, "Existing value has a newer or equal timestamp"

    # Undated import: apply unless the app field changed after last_import_at for that source
    if sync_utc is not None and ex_utc is not None and ex_utc > sync_utc:
        return False, "Modified in app after last import from this source"

    return True, "Applied undated import"


def _find_event_to_date(
    existing_events: list[WatchEvent],
    *,
    source: str,
    play_index: int,
    watched_at: datetime,
) -> WatchEvent | None:
    """Return the stored watch that a dated import describes more exactly.

    That is the same source's watch without a date or, for Trakt, one from a source that often
    has no date, or only a day.
    """
    for ev in existing_events:
        if ev.source == source and ev.watched_at is None and ev.play_index == play_index:
            return ev
    if source != "trakt":
        return None
    inexact = sorted(
        (ev for ev in existing_events if ev.source in INEXACT_SOURCES),
        key=lambda ev: ev.play_index,
    )
    for ev in inexact:
        ev_dt = _ensure_utc(ev.watched_at)
        if ev_dt is not None and abs(ev_dt - watched_at) <= DAY_TOLERANCE:
            return ev
    return next((ev for ev in inexact if ev.watched_at is None), None)


async def reconcile_watch_event(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    title: str,
    season_number: int | None,
    episode_number: int | None,
    watched_at: datetime | None,
    play_index: int,
    source: str,
    counts: ImportCounts,
    report: ImportReport,
    now: datetime,
    events_cache: EventsCache | None = None,
) -> bool:
    """Reconcile a single imported watch event according to DATA_MODEL §8.

    Returns True if user data was inserted or updated.
    """
    imp_dt = _ensure_utc(watched_at)
    cache_key = (media_id, season_number, episode_number)
    if events_cache is not None:
        existing_events = events_cache.setdefault(cache_key, [])
    else:
        stmt = select(WatchEvent).where(
            WatchEvent.user_id == user_id,
            WatchEvent.media_id == media_id,
            WatchEvent.season_number.is_not_distinct_from(season_number),
            WatchEvent.episode_number.is_not_distinct_from(episode_number),
        )
        existing_events = list((await session.execute(stmt)).scalars().all())

    pos_label = (
        f"S{season_number}E{episode_number}"
        if season_number is not None and episode_number is not None
        else f"Ep {episode_number}"
        if episode_number is not None
        else "title"
    )

    if imp_dt is not None:
        # 1. Check ±1h deduplication across ALL sources first. Trakt still takes over an inexact
        # watch there; otherwise another play of that day would take it over and this one is lost.
        same_time = [
            ev
            for ev in existing_events
            if (ev_dt := _ensure_utc(ev.watched_at)) is not None
            and abs(ev_dt - imp_dt) <= SAME_WATCH_TOLERANCE
        ]
        if same_time and (
            source != "trakt" or any(ev.source not in INEXACT_SOURCES for ev in same_time)
        ):
            counts.skipped += 1
            append_report_decision(
                report.skipped,
                ImportDecisionEntry(
                    title=title,
                    field=f"watch_event:{pos_label}",
                    reason="Skipped watch event within ±1h of existing event",
                ),
            )
            return False

        # 2. Give an already imported watch its date instead of adding a second one
        to_date = _find_event_to_date(
            same_time or existing_events,
            source=source,
            play_index=play_index,
            watched_at=imp_dt,
        )
        if to_date is not None:
            to_date.watched_at = imp_dt
            to_date.source = source
            to_date.play_index = play_index
            if events_cache is None:
                await session.flush()
            counts.updated += 1
            append_report_decision(
                report.updated,
                ImportDecisionEntry(
                    title=title,
                    field=f"watch_event:{pos_label}",
                    reason="Filled date on previously undated watch event",
                ),
            )
            return True

    # Only Trakt has exact plays. The others know how often something was finished, and a day
    # at most: nothing to add when there are that many watches already.
    is_known = len(existing_events) >= play_index or any(
        ev.source == source and ev.play_index == play_index for ev in existing_events
    )
    if is_known and (imp_dt is None or source != "trakt"):
        counts.skipped += 1
        append_report_decision(
            report.skipped,
            ImportDecisionEntry(
                title=title,
                field=f"watch_event:{pos_label}#p{play_index}",
                reason="Skipped watch event that is already logged",
            ),
        )
        return False

    # 3. Insert a new watch event
    new_event = WatchEvent(
        user_id=user_id,
        media_id=media_id,
        season_number=season_number,
        episode_number=episode_number,
        watched_at=imp_dt,
        play_index=play_index,
        source=source,
        created_at=now,
    )
    session.add(new_event)
    if events_cache is not None:
        existing_events.append(new_event)
    else:
        await session.flush()
    counts.imported += 1
    append_report_decision(
        report.imported,
        ImportDecisionEntry(
            title=title,
            field=f"watch_event:{pos_label}" + ("" if imp_dt else f"#p{play_index}"),
            reason=f"Imported {'dated' if imp_dt else 'undated'} watch event",
        ),
    )
    return True


async def derive_series_status(
    session: AsyncSession, user_id: uuid.UUID, media_id: uuid.UUID
) -> str:
    """Return "completed" when every aired episode of an ended show or anime was watched."""
    media = await get_media_by_id(session, media_id)
    if media is None:
        return "watching"
    rows = await session.execute(
        select(WatchEvent.season_number, WatchEvent.episode_number).where(
            WatchEvent.user_id == user_id, WatchEvent.media_id == media_id
        )
    )
    watched = {(season, episode) for season, episode in rows.all()}
    if media.kind == "anime":
        complete = await is_anime_complete(session, media, {episode for _, episode in watched})
    else:
        aired = await get_stored_aired_episode_positions(session, media_id)
        complete = (
            bool(aired)
            and aired <= watched
            and not await is_series_still_airing(session, media)
        )
    return "completed" if complete else "watching"


async def reconcile_library_entry(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    title: str,
    status: str | None,
    status_ts: datetime | None,
    notes: str | None,
    notes_ts: datetime | None,
    default_status_if_created: str,
    last_import_at: datetime | None,
    counts: ImportCounts,
    report: ImportReport,
    now: datetime,
    entries_cache: dict[uuid.UUID, LibraryEntry] | None = None,
) -> bool:
    """Create or reconcile library entry status and notes per DATA_MODEL §8."""
    if entries_cache is not None:
        entry = entries_cache.get(media_id)
    else:
        stmt = select(LibraryEntry).where(
            LibraryEntry.user_id == user_id,
            LibraryEntry.media_id == media_id,
        )
        entry = (await session.execute(stmt)).scalar_one_or_none()
    eff_status_ts = _ensure_utc(status_ts) or now
    eff_notes_ts = _ensure_utc(notes_ts) or now

    media = await get_media_by_id(session, media_id)
    is_unreleased = media is not None and await is_media_unreleased(session, media)
    if media is not None:
        if is_unreleased:
            status = "plan_to_watch"
            default_status_if_created = "plan_to_watch"
        elif status == "completed" and media.kind in ("tv", "anime"):
            if await is_series_still_airing(session, media):
                status = "watching"
                if default_status_if_created == "completed":
                    default_status_if_created = "watching"

    if entry is None:
        initial_status = status or default_status_if_created
        if media is not None and media.kind in TITLE_KINDS:
            # Only a planned game that isn't out yet, for the calendar (S-13)
            initial_follow = is_unreleased
        else:
            initial_follow = initial_status in ("watching", "completed")
        entry = LibraryEntry(
            user_id=user_id,
            media_id=media_id,
            status=initial_status,
            is_followed=initial_follow,
            notes=notes,
            status_updated_at=eff_status_ts,
            notes_updated_at=eff_notes_ts if notes is not None else None,
            created_at=now,
            updated_at=now,
        )
        session.add(entry)
        await session.flush()
        if entries_cache is not None:
            entries_cache[media_id] = entry
        counts.imported += 1
        append_report_decision(
            report.imported,
            ImportDecisionEntry(
                title=title,
                field="library_entry",
                reason=f"Created library entry with status '{initial_status}'",
            ),
        )
        return True

    changed = False
    was_active = entry.status in ("watching", "completed")
    if status is not None:
        apply_status, reason = should_apply_field_change(
            existing_val=entry.status,
            new_val=status,
            imported_ts=status_ts,
            existing_updated_at=entry.status_updated_at,
            last_import_at=last_import_at,
        )
        if apply_status:
            entry.status = status
            entry.status_updated_at = eff_status_ts
            entry.updated_at = now
            changed = True
            counts.updated += 1
            append_report_decision(
                report.updated,
                ImportDecisionEntry(title=title, field="status", reason=reason),
            )
        else:
            counts.skipped += 1
            append_report_decision(
                report.skipped,
                ImportDecisionEntry(title=title, field="status", reason=reason),
            )

    if notes is not None:
        apply_notes, reason = should_apply_field_change(
            existing_val=entry.notes,
            new_val=notes,
            imported_ts=notes_ts,
            existing_updated_at=entry.notes_updated_at,
            last_import_at=last_import_at,
        )
        if apply_notes:
            entry.notes = notes
            entry.notes_updated_at = eff_notes_ts
            entry.updated_at = now
            changed = True
            counts.updated += 1
            append_report_decision(
                report.updated,
                ImportDecisionEntry(title=title, field="notes", reason=reason),
            )
        else:
            counts.skipped += 1
            append_report_decision(
                report.skipped,
                ImportDecisionEntry(title=title, field="notes", reason=reason),
            )

    if changed:
        is_title = media is not None and media.kind in TITLE_KINDS
        if entry.status in ("watching", "completed") and not was_active and not is_title:
            entry.is_followed = True
        await session.flush()
    return changed


async def reconcile_rating(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    title: str,
    season_number: int | None,
    episode_number: int | None,
    rating_val: int,
    rated_at: datetime | None,
    source: ImportSourceLiteral,
    last_import_at: datetime | None,
    counts: ImportCounts,
    report: ImportReport,
    now: datetime,
    ratings_cache: dict[tuple[uuid.UUID, int | None, int | None], Rating] | None = None,
) -> bool:
    """Create or update a rating per DATA_MODEL §8."""
    ratings_key = (media_id, season_number, episode_number)
    if ratings_cache is not None:
        existing = ratings_cache.get(ratings_key)
    else:
        stmt = select(Rating).where(
            Rating.user_id == user_id,
            Rating.media_id == media_id,
            Rating.season_number.is_not_distinct_from(season_number),
            Rating.episode_number.is_not_distinct_from(episode_number),
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
    eff_rated_at = _ensure_utc(rated_at) or now

    pos_label = (
        f"S{season_number}E{episode_number}"
        if season_number is not None and episode_number is not None
        else f"S{season_number}"
        if season_number is not None
        else f"Ep {episode_number}"
        if episode_number is not None
        else "title"
    )

    if existing is None:
        new_r = Rating(
            user_id=user_id,
            media_id=media_id,
            season_number=season_number,
            episode_number=episode_number,
            rating=rating_val,
            rated_at=eff_rated_at,
            source=source,
            created_at=now,
            updated_at=now,
        )
        session.add(new_r)
        await session.flush()
        if ratings_cache is not None:
            ratings_cache[ratings_key] = new_r
        counts.imported += 1
        append_report_decision(
            report.imported,
            ImportDecisionEntry(
                title=title,
                field=f"rating:{pos_label}",
                reason=f"Imported rating {rating_val}/10",
            ),
        )
        return True

    apply_rating, reason = should_apply_field_change(
        existing_val=int(existing.rating),
        new_val=rating_val,
        imported_ts=rated_at,
        existing_updated_at=existing.rated_at,
        last_import_at=last_import_at,
    )
    if apply_rating:
        existing.rating = rating_val
        existing.rated_at = eff_rated_at
        existing.source = source
        existing.updated_at = now
        await session.flush()
        counts.updated += 1
        append_report_decision(
            report.updated,
            ImportDecisionEntry(
                title=title,
                field=f"rating:{pos_label}",
                reason=reason,
            ),
        )
        return True

    counts.skipped += 1
    append_report_decision(
        report.skipped,
        ImportDecisionEntry(
            title=title,
            field=f"rating:{pos_label}",
            reason=reason,
        ),
    )
    return False


async def get_last_import_at(
    session: AsyncSession,
    user_id: uuid.UUID,
    source: ImportSourceLiteral,
) -> datetime | None:
    """Retrieve the timestamp of the last successful import for a user and source."""
    row = (
        await session.execute(
            select(UserSourceSync).where(
                UserSourceSync.user_id == user_id,
                UserSourceSync.source == source,
            )
        )
    ).scalar_one_or_none()
    return _ensure_utc(row.last_import_at) if row is not None else None


async def update_last_import_at(
    session: AsyncSession,
    user_id: uuid.UUID,
    source: ImportSourceLiteral,
    now: datetime,
) -> None:
    """Persist the timestamp of the latest completed import for a user and source."""
    row = (
        await session.execute(
            select(UserSourceSync).where(
                UserSourceSync.user_id == user_id,
                UserSourceSync.source == source,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        session.add(
            UserSourceSync(user_id=user_id, source=source, last_import_at=now)
        )
    else:
        row.last_import_at = now
    await session.flush()
