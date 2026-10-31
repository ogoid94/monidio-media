"""Reconciliation logic for MyAnimeList (MAL) XML exports."""

from __future__ import annotations

import contextlib
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.service import resolve_anime_by_mal_id, resolve_anime_by_mal_ids
from app.imports.mal import (
    MAX_MAL_TIMES_WATCHED,
    MAX_MAL_WATCHED_EPISODES,
    ParsedMalExport,
)
from app.imports.reconcile_common import (
    acquire_user_import_lock,
    get_last_import_at,
    reconcile_library_entry,
    reconcile_rating,
    reconcile_watch_event,
    update_last_import_at,
)
from app.imports.schemas import (
    ImportCounts,
    ImportDecisionEntry,
    ImportReport,
)
from app.tracking.models import LibraryEntry, Rating, WatchEvent

logger = logging.getLogger(__name__)


async def reconcile_mal_export(
    session: AsyncSession,
    user_id: uuid.UUID,
    parsed: ParsedMalExport,
) -> tuple[ImportCounts, ImportReport]:
    """Reconcile a parsed MAL export inside a per-user advisory-locked transaction."""
    await acquire_user_import_lock(session, user_id)
    now = datetime.now(UTC)
    last_import_at = await get_last_import_at(session, user_id, "mal")

    counts = ImportCounts()
    report = ImportReport()

    events_cache: dict[tuple[uuid.UUID, int | None, int | None], list[WatchEvent]] = {}
    existing_user_events = (
        await session.execute(select(WatchEvent).where(WatchEvent.user_id == user_id))
    ).scalars().all()
    for ev_row in existing_user_events:
        events_cache.setdefault(
            (ev_row.media_id, ev_row.season_number, ev_row.episode_number), []
        ).append(ev_row)

    entries_by_media: dict[uuid.UUID, LibraryEntry] = {}
    existing_entries = (
        await session.execute(select(LibraryEntry).where(LibraryEntry.user_id == user_id))
    ).scalars().all()
    for entry in existing_entries:
        entries_by_media[entry.media_id] = entry

    ratings_by_key: dict[tuple[uuid.UUID, int | None, int | None], Rating] = {}
    existing_ratings = (
        await session.execute(select(Rating).where(Rating.user_id == user_id))
    ).scalars().all()
    for rating_row in existing_ratings:
        r_key = (
            rating_row.media_id,
            rating_row.season_number,
            rating_row.episode_number,
        )
        ratings_by_key[r_key] = rating_row

    mal_matches_by_id: dict[int, list[dict[str, Any]]] = {}
    if parsed.items:
        with contextlib.suppress(Exception):
            mal_matches_by_id = await resolve_anime_by_mal_ids(
                session, [it.mal_id for it in parsed.items]
            )

    for item in parsed.items:
        matches = (
            mal_matches_by_id[item.mal_id]
            if item.mal_id in mal_matches_by_id
            else await resolve_anime_by_mal_id(session, item.mal_id)
        )
        if not matches:
            counts.unmatched += 1
            report.unmatched.append(
                ImportDecisionEntry(
                    title=item.title,
                    external_id=item.mal_id,
                    reason=f"No anime entry found in catalog for mal_id={item.mal_id}",
                )
            )
            continue

        if len(matches) > 1:
            anilist_ids = [int(m["anilist_id"]) for m in matches]
            counts.ambiguous += 1
            report.ambiguous.append(
                ImportDecisionEntry(
                    title=item.title,
                    external_id=item.mal_id,
                    reason=(
                        f"Ambiguous mal_id={item.mal_id} shared by multiple AniList "
                        f"entries {anilist_ids}; skipped"
                    ),
                    matching_anilist_ids=anilist_ids,
                )
            )
            continue

        match = matches[0]
        media_id: uuid.UUID = match["media_id"]
        catalog_title: str = match["title"] or item.title

        catalog_episodes = match.get("episodes")
        max_allowed_eps = (
            max(int(catalog_episodes), MAX_MAL_WATCHED_EPISODES)
            if isinstance(catalog_episodes, int) and catalog_episodes > 0
            else MAX_MAL_WATCHED_EPISODES
        )
        if (
            item.watched_episodes > max_allowed_eps
            or item.times_watched > MAX_MAL_TIMES_WATCHED
        ):
            counts.skipped += 1
            report.skipped.append(
                ImportDecisionEntry(
                    title=catalog_title,
                    external_id=item.mal_id,
                    field="watch_events",
                    reason=(
                        f"Rejected out-of-bounds MAL counters "
                        f"(watched_episodes={item.watched_episodes}, "
                        f"times_watched={item.times_watched})"
                    ),
                )
            )
            continue

        # Timestamp for status/rating/notes conflict rule (DATA_MODEL §8:
        # MAL finish date for Completed; otherwise fallback to start_date or None)
        status_ts = item.finish_date or item.start_date

        # 1. Reconcile LibraryEntry (status + notes)
        await reconcile_library_entry(
            session,
            user_id=user_id,
            media_id=media_id,
            title=catalog_title,
            status=item.status,
            status_ts=status_ts,
            notes=item.notes,
            notes_ts=status_ts,
            default_status_if_created=item.status or "watching",
            last_import_at=last_import_at,
            counts=counts,
            report=report,
            now=now,
            entries_cache=entries_by_media,
        )

        # 2. Reconcile title-level Rating (if score in 1..10)
        if item.score is not None:
            await reconcile_rating(
                session,
                user_id=user_id,
                media_id=media_id,
                title=catalog_title,
                season_number=None,
                episode_number=None,
                rating_val=item.score,
                rated_at=status_ts,
                source="mal",
                last_import_at=last_import_at,
                counts=counts,
                report=report,
                now=now,
                ratings_cache=ratings_by_key,
            )

        # 3. Reconcile WatchEvents for episodes 1..n
        # (last dated with finish_date, first with start_date)
        ep_count = item.watched_episodes
        if item.status == "completed" and ep_count == 0 and match.get("episodes"):
            ep_count = int(match["episodes"])

        if ep_count > 0:
            for ep_num in range(1, ep_count + 1):
                if ep_num == ep_count and item.finish_date is not None:
                    ep_date = item.finish_date
                elif ep_num == 1 and item.start_date is not None:
                    ep_date = item.start_date
                else:
                    ep_date = None
                await reconcile_watch_event(
                    session,
                    user_id=user_id,
                    media_id=media_id,
                    title=catalog_title,
                    season_number=None,
                    episode_number=ep_num,
                    watched_at=ep_date,
                    play_index=1,
                    source="mal",
                    counts=counts,
                    report=report,
                    now=now,
                    events_cache=events_cache,
                )

        # 4. Extra completed passes from times_watched (undated, play_index 2..k+1)
        if item.times_watched > 0:
            pass_eps = ep_count or int(match.get("episodes") or 1)
            for pass_idx in range(2, item.times_watched + 2):
                for ep_num in range(1, pass_eps + 1):
                    await reconcile_watch_event(
                        session,
                        user_id=user_id,
                        media_id=media_id,
                        title=catalog_title,
                        season_number=None,
                        episode_number=ep_num,
                        watched_at=None,
                        play_index=pass_idx,
                        source="mal",
                        counts=counts,
                        report=report,
                        now=now,
                        events_cache=events_cache,
                    )

    await update_last_import_at(session, user_id, "mal", now)
    return counts, report
