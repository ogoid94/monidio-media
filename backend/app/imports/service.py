"""Import reconciliation service implementing conflict rules, ±1h dedupe, and advisory locking."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.anime.service import resolve_anime_by_mal_id, resolve_anime_by_mal_ids
from app.catalog.anibridge import get_anibridge_mapped_show_ids
from app.catalog.exceptions import AnimeSegregationError
from app.core.datetime_utils import ensure_utc as _ensure_utc
from app.core.db import async_session_maker
from app.core.jobs.models import Job
from app.core.jobs.types import JobStatus
from app.core.uploads import delete_upload_file
from app.imports.mal import (
    MAX_MAL_TIMES_WATCHED,
    MAX_MAL_WATCHED_EPISODES,
    ParsedMalExport,
    parse_mal_xml_file,
)
from app.imports.models import ImportRun, UserSourceSync
from app.imports.schemas import (
    ImportCounts,
    ImportDecisionEntry,
    ImportReport,
    ImportRunResponse,
)
from app.imports.trakt import ParsedTraktExport, TraktMediaRef, parse_trakt_file
from app.screen.service import (
    TmdbApiClient,
    ensure_stored,
    find_tmdb_by_external_id,
    get_overrides_map,
    get_stored_aired_episode_positions,
)
from app.tracking.models import LibraryEntry, ListItem, Rating, WatchEvent
from app.users.models import List, UserSettings

logger = logging.getLogger(__name__)

# Process-local fallback lock for non-PostgreSQL test environments
_LOCAL_IMPORT_LOCKS: dict[uuid.UUID, asyncio.Lock] = {}

ONE_HOUR = timedelta(hours=1)


async def _acquire_user_import_lock(session: AsyncSession, user_id: uuid.UUID) -> None:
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


def _should_apply_field_change(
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


async def _reconcile_watch_event(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    title: str,
    season_number: int | None,
    episode_number: int | None,
    watched_at: datetime | None,
    play_index: int,
    source: Literal["trakt", "mal"],
    counts: ImportCounts,
    report: ImportReport,
    now: datetime,
    events_cache: dict[tuple[uuid.UUID, int | None, int | None], list[WatchEvent]]
    | None = None,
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
        else "Movie"
    )

    if imp_dt is not None:
        # 1. Check ±1h deduplication across ALL sources first
        for ev in existing_events:
            ev_dt = _ensure_utc(ev.watched_at)
            if ev_dt is not None and abs((ev_dt - imp_dt).total_seconds()) <= 3600:
                counts.skipped += 1
                report.skipped.append(
                    ImportDecisionEntry(
                        title=title,
                        field=f"watch_event:{pos_label}",
                        reason="Skipped watch event within ±1h of existing event",
                    )
                )
                return False

        # 2. If same source previously imported an undated event at same position + play_index,
        # fill in its watched_at date (DATA_MODEL §8)
        for ev in existing_events:
            if (
                ev.source == source
                and ev.watched_at is None
                and ev.play_index == play_index
            ):
                ev.watched_at = imp_dt
                if events_cache is None:
                    await session.flush()
                counts.updated += 1
                report.updated.append(
                    ImportDecisionEntry(
                        title=title,
                        field=f"watch_event:{pos_label}",
                        reason="Filled date on previously undated watch event",
                    )
                )
                return True

        # 3. Insert new dated watch event
        new_ev = WatchEvent(
            user_id=user_id,
            media_id=media_id,
            season_number=season_number,
            episode_number=episode_number,
            watched_at=imp_dt,
            play_index=play_index,
            source=source,
            created_at=now,
        )
        session.add(new_ev)
        if events_cache is not None:
            existing_events.append(new_ev)
        else:
            await session.flush()
        counts.imported += 1
        report.imported.append(
            ImportDecisionEntry(
                title=title,
                field=f"watch_event:{pos_label}",
                reason="Imported dated watch event",
            )
        )
        return True

    # Undated watch event: deduplicate by (position, play_index, source)
    for ev in existing_events:
        if ev.source == source and ev.play_index == play_index:
            counts.skipped += 1
            report.skipped.append(
                ImportDecisionEntry(
                    title=title,
                    field=f"watch_event:{pos_label}#p{play_index}",
                    reason="Skipped duplicate undated watch event (same play_index)",
                )
            )
            return False

    new_undated = WatchEvent(
        user_id=user_id,
        media_id=media_id,
        season_number=season_number,
        episode_number=episode_number,
        watched_at=None,
        play_index=play_index,
        source=source,
        created_at=now,
    )
    session.add(new_undated)
    if events_cache is not None:
        existing_events.append(new_undated)
    else:
        await session.flush()
    counts.imported += 1
    report.imported.append(
        ImportDecisionEntry(
            title=title,
            field=f"watch_event:{pos_label}#p{play_index}",
            reason="Imported undated watch event",
        )
    )
    return True


async def _reconcile_library_entry(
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

    if entry is None:
        initial_status = status or default_status_if_created
        entry = LibraryEntry(
            user_id=user_id,
            media_id=media_id,
            status=initial_status,
            is_followed=False,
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
        report.imported.append(
            ImportDecisionEntry(
                title=title,
                field="library_entry",
                reason=f"Created library entry with status '{initial_status}'",
            )
        )
        return True

    changed = False
    if status is not None:
        apply_status, reason = _should_apply_field_change(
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
            report.updated.append(
                ImportDecisionEntry(title=title, field="status", reason=reason)
            )
        else:
            counts.skipped += 1
            report.skipped.append(
                ImportDecisionEntry(title=title, field="status", reason=reason)
            )

    if notes is not None:
        apply_notes, reason = _should_apply_field_change(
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
            report.updated.append(
                ImportDecisionEntry(title=title, field="notes", reason=reason)
            )
        else:
            counts.skipped += 1
            report.skipped.append(
                ImportDecisionEntry(title=title, field="notes", reason=reason)
            )

    if changed:
        await session.flush()
    return changed


async def _reconcile_rating(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    title: str,
    season_number: int | None,
    episode_number: int | None,
    rating_val: int,
    rated_at: datetime | None,
    source: Literal["trakt", "mal"],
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
        report.imported.append(
            ImportDecisionEntry(
                title=title,
                field=f"rating:{pos_label}",
                reason=f"Imported rating {rating_val}/10",
            )
        )
        return True

    apply_rating, reason = _should_apply_field_change(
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
        report.updated.append(
            ImportDecisionEntry(
                title=title,
                field=f"rating:{pos_label}",
                reason=reason,
            )
        )
        return True

    counts.skipped += 1
    report.skipped.append(
        ImportDecisionEntry(
            title=title,
            field=f"rating:{pos_label}",
            reason=reason,
        )
    )
    return False


async def _get_last_import_at(
    session: AsyncSession,
    user_id: uuid.UUID,
    source: Literal["trakt", "mal"],
) -> datetime | None:
    row = (
        await session.execute(
            select(UserSourceSync).where(
                UserSourceSync.user_id == user_id,
                UserSourceSync.source == source,
            )
        )
    ).scalar_one_or_none()
    return _ensure_utc(row.last_import_at) if row is not None else None


async def _update_last_import_at(
    session: AsyncSession,
    user_id: uuid.UUID,
    source: Literal["trakt", "mal"],
    now: datetime,
) -> None:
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


async def reconcile_mal_export(
    session: AsyncSession,
    user_id: uuid.UUID,
    parsed: ParsedMalExport,
) -> tuple[ImportCounts, ImportReport]:
    """Reconcile a parsed MAL export inside a per-user advisory-locked transaction."""
    await _acquire_user_import_lock(session, user_id)
    now = datetime.now(UTC)
    last_import_at = await _get_last_import_at(session, user_id, "mal")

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
        # MAL finish date for Completed; otherwise no timestamp -> use last_import_at rule)
        status_ts = item.finish_date if item.status == "completed" else None

        # 1. Reconcile LibraryEntry (status + notes)
        await _reconcile_library_entry(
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

        # 2. Reconcile title-level Rating (if my_score in 1..10)
        if item.score is not None:
            await _reconcile_rating(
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

        # 3. Reconcile WatchEvents for episodes 1..n (last dated with finish_date)
        ep_count = item.watched_episodes
        if ep_count > 0:
            for ep_num in range(1, ep_count + 1):
                ep_date = item.finish_date if ep_num == ep_count else None
                await _reconcile_watch_event(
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

        # 4. Extra completed passes from my_times_watched (undated, play_index 2..k+1)
        if item.times_watched > 0:
            pass_eps = ep_count or int(match.get("episodes") or 1)
            for pass_idx in range(2, item.times_watched + 2):
                for ep_num in range(1, pass_eps + 1):
                    await _reconcile_watch_event(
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

    await _update_last_import_at(session, user_id, "mal", now)
    return counts, report


async def reconcile_trakt_export(
    session: AsyncSession,
    user_id: uuid.UUID,
    parsed: ParsedTraktExport,
    *,
    tmdb_client: TmdbApiClient | None = None,
) -> tuple[ImportCounts, ImportReport]:
    """Reconcile a parsed Trakt export inside a per-user advisory-locked transaction."""
    counts = ImportCounts()
    report = ImportReport()

    # Cache resolved TraktMediaRef -> media_id (or "anime" / "unmatched")
    resolved_cache: dict[tuple[str, int | None, str | None, int | None], uuid.UUID | str] = {}
    unmatched_reasons: dict[tuple[str, int | None, str | None, int | None], str] = {}
    anime_titles_seen: set[str] = set()

    shared_http: httpx.AsyncClient | None = None
    if tmdb_client is not None:
        effective_client = tmdb_client
    else:
        shared_http = httpx.AsyncClient(
            base_url="https://api.themoviedb.org/3",
            timeout=httpx.Timeout(10.0, connect=5.0),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=20),
        )
        effective_client = TmdbApiClient(http_client=shared_http)

    async def _resolve_trakt_media(ref: TraktMediaRef) -> uuid.UUID | None:
        key = (ref.kind, ref.tmdb_id, ref.imdb_id, ref.tvdb_id)
        if key in resolved_cache:
            cached = resolved_cache[key]
            if cached == "anime":
                counts.anime_skipped += 1
                return None
            if cached == "unmatched":
                counts.unmatched += 1
                return None
            return cached  # type: ignore[return-value]

        tmdb_id = ref.tmdb_id
        if tmdb_id is None:
            tmdb_id = await find_tmdb_by_external_id(
                session,
                ref.kind,
                imdb_id=ref.imdb_id,
                tvdb_id=ref.tvdb_id,
                tmdb_client=effective_client,
            )

        if tmdb_id is None:
            resolved_cache[key] = "unmatched"
            unmatched_reasons[key] = "Could not resolve TMDB ID for Trakt item"
            counts.unmatched += 1
            report.unmatched.append(
                ImportDecisionEntry(
                    title=ref.title,
                    external_id=ref.imdb_id or ref.tvdb_id,
                    reason="Could not resolve TMDB ID for Trakt item",
                )
            )
            return None

        try:
            media_id = await ensure_stored(
                session,
                ref.kind,
                tmdb_id,
                tmdb_client=effective_client,
                reject_anime=True,
            )
            resolved_cache[key] = media_id
            return media_id
        except AnimeSegregationError:
            resolved_cache[key] = "anime"
            counts.anime_skipped += 1
            if ref.title not in anime_titles_seen:
                anime_titles_seen.add(ref.title)
                report.anime_skipped_titles.append(ref.title)
            report.skipped.append(
                ImportDecisionEntry(
                    title=ref.title,
                    external_id=tmdb_id,
                    reason="Skipped anime item in Trakt import (use MAL import for anime)",
                )
            )
            return None
        except Exception as exc:
            await session.rollback()
            resolved_cache[key] = "unmatched"
            unmatched_reasons[key] = f"Failed to fetch TMDB details: {exc}"
            counts.unmatched += 1
            report.unmatched.append(
                ImportDecisionEntry(
                    title=ref.title,
                    external_id=tmdb_id,
                    reason=f"Failed to fetch TMDB details: {exc}",
                )
            )
            return None

    # Pre-resolve and store all referenced TMDB titles BEFORE taking the per-user
    # reconciliation lock so ensure_stored()'s commits never release the advisory lock.
    all_refs: list[TraktMediaRef] = []
    all_refs.extend(w.media for w in parsed.watches)
    all_refs.extend(ws.media for ws in parsed.watched_summaries)
    all_refs.extend(r.media for r in parsed.ratings)
    all_refs.extend(wl.media for wl in parsed.watchlist)
    for cl in parsed.lists:
        all_refs.extend(li.media for li in cl.items)

    unique_refs: dict[tuple[str, int | None, str | None, int | None], TraktMediaRef] = {}
    for ref in all_refs:
        unique_refs.setdefault((ref.kind, ref.tmdb_id, ref.imdb_id, ref.tvdb_id), ref)

    try:
        stored_movie_tids: set[int] = set()
        stored_show_tids: set[int] = set()
        if session.get_bind().dialect.name == "postgresql":
            tv_tids = [
                r.tmdb_id
                for r in unique_refs.values()
                if r.kind == "tv" and r.tmdb_id is not None
            ]
            movie_tids = [
                r.tmdb_id
                for r in unique_refs.values()
                if r.kind == "movie" and r.tmdb_id is not None
            ]
            if tv_tids:
                tv_overrides = await get_overrides_map(session, "tv")
                try:
                    ab_mapped_ids = await get_anibridge_mapped_show_ids(session, tv_tids)
                    ab_anime_tids = {
                        int(tid)
                        for tid in ab_mapped_ids
                        if tv_overrides.get(int(tid)) != "force_show"
                    }
                    for key, ref in unique_refs.items():
                        if ref.kind == "tv" and ref.tmdb_id in ab_anime_tids:
                            resolved_cache[key] = "anime"
                            if ref.title not in anime_titles_seen:
                                anime_titles_seen.add(ref.title)
                                report.anime_skipped_titles.append(ref.title)
                except Exception as exc:
                    logger.debug("Skipping anibridge_mappings precheck: %s", exc)

                existing_shows = (
                    await session.execute(
                        text("SELECT tmdb_id FROM shows WHERE tmdb_id = ANY(:tids)"),
                        {"tids": tv_tids},
                    )
                ).scalars().all()
                stored_show_tids = {int(tid) for tid in existing_shows}

            if movie_tids:
                existing_movies = (
                    await session.execute(
                        text("SELECT tmdb_id FROM movies WHERE tmdb_id = ANY(:tids)"),
                        {"tids": movie_tids},
                    )
                ).scalars().all()
                stored_movie_tids = {int(tid) for tid in existing_movies}

        ref_list = list(unique_refs.values())
        prewarm_sem = asyncio.Semaphore(10)

        async def _prewarm_details(ref: TraktMediaRef) -> None:
            if ref.tmdb_id is None:
                return
            key = (ref.kind, ref.tmdb_id, ref.imdb_id, ref.tvdb_id)
            if key in resolved_cache:
                return
            if ref.kind == "movie" and ref.tmdb_id in stored_movie_tids:
                return
            if ref.kind == "tv" and ref.tmdb_id in stored_show_tids:
                return
            async with prewarm_sem:
                try:
                    await effective_client.fetch_details(
                        ref.kind,
                        ref.tmdb_id,
                        append_to_response="credits,keywords,external_ids",
                        use_cache=True,
                    )
                except Exception as exc:
                    logger.debug(
                        "Prewarm fetch_details failed for %s %s: %s",
                        ref.kind,
                        ref.tmdb_id,
                        exc,
                    )

        batch_size = 25
        for idx in range(0, len(ref_list), batch_size):
            batch = ref_list[idx : idx + batch_size]
            if shared_http is not None:
                await asyncio.gather(*(_prewarm_details(r) for r in batch))
            for ref in batch:
                await _resolve_trakt_media(ref)
    finally:
        if shared_http is not None:
            await shared_http.aclose()

    # Reset per-occurrence counters so the reconciliation pass counts accurately
    counts.anime_skipped = 0
    counts.unmatched = 0
    report.unmatched.clear()
    report.skipped.clear()

    async def _lookup_resolved_media(ref: TraktMediaRef) -> uuid.UUID | None:
        key = (ref.kind, ref.tmdb_id, ref.imdb_id, ref.tvdb_id)
        cached = resolved_cache.get(key)
        if cached == "anime":
            counts.anime_skipped += 1
            report.skipped.append(
                ImportDecisionEntry(
                    title=ref.title,
                    external_id=ref.tmdb_id or ref.imdb_id or ref.tvdb_id,
                    reason="Skipped anime item in Trakt import (use MAL import for anime)",
                )
            )
            return None
        if cached == "unmatched" or cached is None:
            counts.unmatched += 1
            reason = unmatched_reasons.get(key, "Could not resolve TMDB ID for Trakt item")
            report.unmatched.append(
                ImportDecisionEntry(
                    title=ref.title,
                    external_id=ref.tmdb_id or ref.imdb_id or ref.tvdb_id,
                    reason=reason,
                )
            )
            return None
        return cached  # type: ignore[return-value]

    # Now start the atomic reconciliation transaction and acquire the advisory lock first
    await _acquire_user_import_lock(session, user_id)
    now = datetime.now(UTC)
    last_import_at = await _get_last_import_at(session, user_id, "trakt")

    # Track touched movies and shows to derive library status after events
    touched_movies: dict[uuid.UUID, tuple[str, datetime | None]] = {}
    touched_shows: dict[uuid.UUID, tuple[str, datetime | None]] = {}

    def _record_touch(
        target: dict[uuid.UUID, tuple[str, datetime | None]],
        mid: uuid.UUID,
        title: str,
        ts: datetime | None,
    ) -> None:
        ts_utc = _ensure_utc(ts)
        if mid not in target:
            target[mid] = (title, ts_utc)
        else:
            prev_title, prev_ts = target[mid]
            if ts_utc is not None and (prev_ts is None or ts_utc > prev_ts):
                target[mid] = (prev_title, ts_utc)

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

    existing_list_items = (
        await session.execute(
            select(ListItem.list_id, ListItem.media_id)
            .join(List, List.id == ListItem.list_id)
            .where(List.user_id == user_id)
        )
    ).all()
    existing_items_by_list: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for lid, mid in existing_list_items:
        existing_items_by_list[lid].add(mid)

    # 1. Reconcile history watch events
    for w in parsed.watches:
        media_id = await _lookup_resolved_media(w.media)
        if media_id is None:
            continue
        await _reconcile_watch_event(
            session,
            user_id=user_id,
            media_id=media_id,
            title=w.media.title,
            season_number=w.season_number,
            episode_number=w.episode_number,
            watched_at=w.watched_at,
            play_index=1,
            source="trakt",
            counts=counts,
            report=report,
            now=now,
            events_cache=events_cache,
        )
        if w.media.kind == "movie":
            _record_touch(touched_movies, media_id, w.media.title, w.watched_at)
        else:
            _record_touch(touched_shows, media_id, w.media.title, w.watched_at)
    await session.flush()

    # 2. Reconcile watched-* summaries (fallback when history is incomplete)
    for ws in parsed.watched_summaries:
        media_id = await _lookup_resolved_media(ws.media)
        if media_id is None:
            continue
        if ws.media.kind == "movie":
            has_any = bool(events_cache.get((media_id, None, None)))
            if not has_any:
                await _reconcile_watch_event(
                    session,
                    user_id=user_id,
                    media_id=media_id,
                    title=ws.media.title,
                    season_number=None,
                    episode_number=None,
                    watched_at=ws.last_watched_at,
                    play_index=1,
                    source="trakt",
                    counts=counts,
                    report=report,
                    now=now,
                    events_cache=events_cache,
                )
            _record_touch(touched_movies, media_id, ws.media.title, ws.last_watched_at)
        else:
            for s_num, e_num, ep_dt in ws.episodes:
                has_ep = bool(events_cache.get((media_id, s_num, e_num)))
                if not has_ep:
                    await _reconcile_watch_event(
                        session,
                        user_id=user_id,
                        media_id=media_id,
                        title=ws.media.title,
                        season_number=s_num,
                        episode_number=e_num,
                        watched_at=ep_dt,
                        play_index=1,
                        source="trakt",
                        counts=counts,
                        report=report,
                        now=now,
                        events_cache=events_cache,
                    )
            _record_touch(touched_shows, media_id, ws.media.title, ws.last_watched_at)
    await session.flush()

    # 3. Derive status for watched Movies (Completed) and TV shows
    for mid, (m_title, latest_ts) in touched_movies.items():
        await _reconcile_library_entry(
            session,
            user_id=user_id,
            media_id=mid,
            title=m_title,
            status="completed",
            status_ts=latest_ts,
            notes=None,
            notes_ts=None,
            default_status_if_created="completed",
            last_import_at=last_import_at,
            counts=counts,
            report=report,
            now=now,
            entries_cache=entries_by_media,
        )

    for mid, (s_title, latest_ts) in touched_shows.items():
        aired_positions = await get_stored_aired_episode_positions(session, mid)
        watched_rows = (
            await session.execute(
                select(WatchEvent.season_number, WatchEvent.episode_number).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == mid,
                    WatchEvent.season_number > 0,
                    WatchEvent.episode_number.is_not(None),
                )
            )
        ).all()
        watched_positions = {
            (int(s), int(e)) for s, e in watched_rows if s is not None and e is not None
        }
        derived_status = (
            "completed"
            if aired_positions and aired_positions.issubset(watched_positions)
            else "watching"
        )
        await _reconcile_library_entry(
            session,
            user_id=user_id,
            media_id=mid,
            title=s_title,
            status=derived_status,
            status_ts=latest_ts,
            notes=None,
            notes_ts=None,
            default_status_if_created=derived_status,
            last_import_at=last_import_at,
            counts=counts,
            report=report,
            now=now,
            entries_cache=entries_by_media,
        )

    # 4. Reconcile ratings (movies, shows, seasons, episodes)
    for rating_item in parsed.ratings:
        media_id = await _lookup_resolved_media(rating_item.media)
        if media_id is None:
            continue
        default_status = "completed" if rating_item.media.kind == "movie" else "watching"
        if media_id not in touched_movies and media_id not in touched_shows:
            await _reconcile_library_entry(
                session,
                user_id=user_id,
                media_id=media_id,
                title=rating_item.media.title,
                status=None,
                status_ts=rating_item.rated_at,
                notes=None,
                notes_ts=None,
                default_status_if_created=default_status,
                last_import_at=last_import_at,
                counts=counts,
                report=report,
                now=now,
                entries_cache=entries_by_media,
            )

        await _reconcile_rating(
            session,
            user_id=user_id,
            media_id=media_id,
            title=rating_item.media.title,
            season_number=rating_item.season_number,
            episode_number=rating_item.episode_number,
            rating_val=rating_item.rating,
            rated_at=rating_item.rated_at,
            source="trakt",
            last_import_at=last_import_at,
            counts=counts,
            report=report,
            now=now,
            ratings_cache=ratings_by_key,
        )

    # 5. Reconcile watchlist -> status 'plan_to_watch'
    for wl in parsed.watchlist:
        media_id = await _lookup_resolved_media(wl.media)
        if media_id is None:
            continue
        if (media_id in touched_movies or media_id in touched_shows) and wl.listed_at is None:
            counts.skipped += 1
            report.skipped.append(
                ImportDecisionEntry(
                    title=wl.media.title,
                    field="status",
                    reason=(
                        "Skipped undated watchlist status because title has watch history in export"
                    ),
                )
            )
            continue
        await _reconcile_library_entry(
            session,
            user_id=user_id,
            media_id=media_id,
            title=wl.media.title,
            status="plan_to_watch",
            status_ts=wl.listed_at,
            notes=None,
            notes_ts=None,
            default_status_if_created="plan_to_watch",
            last_import_at=last_import_at,
            counts=counts,
            report=report,
            now=now,
            entries_cache=entries_by_media,
        )

    # 6. Reconcile custom lists
    for cl in parsed.lists:
        lst_stmt = select(List).where(
            List.user_id == user_id,
            List.kind == "custom",
            List.name == cl.name,
        )
        lst = (await session.execute(lst_stmt)).scalar_one_or_none()
        if lst is None:
            lst = List(
                user_id=user_id,
                name=cl.name,
                description=cl.description,
                kind="custom",
                created_at=now,
                updated_at=now,
            )
            session.add(lst)
            await session.flush()

        for idx, list_item in enumerate(cl.items, start=1):
            media_id = await _lookup_resolved_media(list_item.media)
            if media_id is None:
                continue
            if media_id not in existing_items_by_list[lst.id]:
                session.add(
                    ListItem(
                        list_id=lst.id,
                        media_id=media_id,
                        position=list_item.rank or idx,
                        added_at=_ensure_utc(list_item.listed_at) or now,
                    )
                )
                await session.flush()
                existing_items_by_list[lst.id].add(media_id)
                counts.imported += 1
                report.imported.append(
                    ImportDecisionEntry(
                        title=list_item.media.title,
                        field=f"list:{cl.name}",
                        reason="Added item to custom list",
                    )
                )
            else:
                counts.skipped += 1
                report.skipped.append(
                    ImportDecisionEntry(
                        title=list_item.media.title,
                        field=f"list:{cl.name}",
                        reason="Item already in custom list",
                    )
                )

    report.anime_skipped_count = counts.anime_skipped
    if counts.anime_skipped > 0:
        report.warnings.append(
            f"Skipped {counts.anime_skipped} anime item(s) found in your Trakt export "
            f"({', '.join(report.anime_skipped_titles[:10])}). "
            "Anime is tracked separately — please use a MyAnimeList (MAL) XML export "
            "to import your anime history."
        )

    await _update_last_import_at(session, user_id, "trakt", now)
    return counts, report


async def _job_still_owned(
    session: AsyncSession,
    job_id: uuid.UUID,
    expected_lease_token: uuid.UUID | None,
) -> bool:
    """Verify the job row is still running under the same lease token before terminal writes."""
    job_row = (
        await session.execute(select(Job).where(Job.id == job_id))
    ).scalar_one_or_none()
    if job_row is None:
        # Unit tests that invoke run_import_file_job directly without a Job row
        return True
    if job_row.status != JobStatus.RUNNING.value:
        return False
    return expected_lease_token is None or job_row.lease_token == expected_lease_token


async def run_import_file_job(
    job_id: uuid.UUID,
    payload: dict[str, Any],
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    tmdb_client: TmdbApiClient | None = None,
) -> dict[str, Any]:
    """Worker handler for `import_file` jobs (lane `other`).

    Deletes the uploaded input file only when the job reaches terminal `done` or `failed`
    under its active lease (never on lease-loss `CancelledError`).
    """
    maker = session_factory or async_session_maker
    run_id = uuid.UUID(str(payload["import_run_id"]))
    user_id = uuid.UUID(str(payload["user_id"]))
    source: Literal["trakt", "mal"] = payload["source"]
    stored_path = Path(str(payload["stored_path"]))
    original_filename = str(payload.get("file_name") or stored_path.name)

    local_lock = _LOCAL_IMPORT_LOCKS.setdefault(user_id, asyncio.Lock())
    should_delete_input = False
    initial_lease_token: uuid.UUID | None = None

    try:
        async with maker() as session:
            job_row = (
                await session.execute(select(Job).where(Job.id == job_id))
            ).scalar_one_or_none()
            if job_row is not None:
                initial_lease_token = job_row.lease_token

            run_row = (
                await session.execute(select(ImportRun).where(ImportRun.id == run_id))
            ).scalar_one_or_none()
            if run_row is not None:
                run_row.status = "running"
                run_row.started_at = datetime.now(UTC)
            user_settings = (
                await session.execute(
                    select(UserSettings).where(UserSettings.user_id == user_id)
                )
            ).scalar_one_or_none()
            user_tz = (
                user_settings.timezone
                if user_settings and user_settings.timezone
                else "Europe/Zurich"
            )
            await session.commit()

        # Offload CPU-heavy XML/ZIP/JSON parsing to thread pool so worker heartbeat never stalls
        if source == "mal":
            parsed_mal = await asyncio.to_thread(
                parse_mal_xml_file,
                stored_path,
                user_timezone=user_tz,
            )
            async with local_lock, maker() as session:
                counts, report = await reconcile_mal_export(
                    session, user_id, parsed_mal
                )
                if not await _job_still_owned(session, job_id, initial_lease_token):
                    await session.rollback()
                    logger.warning(
                        "Lease lost for import job %s before commit; rolling back.",
                        job_id,
                    )
                    return {}
                run_row = (
                    await session.execute(
                        select(ImportRun).where(ImportRun.id == run_id)
                    )
                ).scalar_one_or_none()
                if run_row is not None:
                    run_row.status = "done"
                    run_row.finished_at = datetime.now(UTC)
                    run_row.counts = counts.model_dump()
                    run_row.report = report.model_dump()
                await session.commit()
                should_delete_input = True
        else:
            parsed_trakt = await asyncio.to_thread(
                parse_trakt_file,
                stored_path,
                original_filename=original_filename,
            )
            async with local_lock, maker() as session:
                counts, report = await reconcile_trakt_export(
                    session,
                    user_id,
                    parsed_trakt,
                    tmdb_client=tmdb_client,
                )
                if not await _job_still_owned(session, job_id, initial_lease_token):
                    await session.rollback()
                    logger.warning(
                        "Lease lost for import job %s before commit; rolling back.",
                        job_id,
                    )
                    return {}
                run_row = (
                    await session.execute(
                        select(ImportRun).where(ImportRun.id == run_id)
                    )
                ).scalar_one_or_none()
                if run_row is not None:
                    run_row.status = "done"
                    run_row.finished_at = datetime.now(UTC)
                    run_row.counts = counts.model_dump()
                    run_row.report = report.model_dump()
                await session.commit()
                should_delete_input = True

        return counts.model_dump()

    except asyncio.CancelledError:
        # Lease lost or worker shutting down: do NOT mark ImportRun failed and do NOT
        # delete stored_path so the reclaimed/retried attempt can process the file.
        logger.warning(
            "Import job %s (run %s) cancelled; preserving input file for retry.",
            job_id,
            run_id,
        )
        raise

    except Exception as exc:
        logger.exception("Import job %s (run %s) failed: %s", job_id, run_id, exc)
        async with maker() as session:
            if await _job_still_owned(session, job_id, initial_lease_token):
                run_row = (
                    await session.execute(
                        select(ImportRun).where(ImportRun.id == run_id)
                    )
                ).scalar_one_or_none()
                if run_row is not None:
                    run_row.status = "failed"
                    run_row.finished_at = datetime.now(UTC)
                    run_row.report = ImportReport(error=str(exc)).model_dump()
                await session.commit()
                should_delete_input = True
        raise
    finally:
        if should_delete_input:
            await asyncio.to_thread(delete_upload_file, stored_path)


async def list_user_import_runs(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    limit: int = 20,
) -> list[ImportRunResponse]:
    """Return recent import runs owned by `user_id`."""
    stmt = (
        select(ImportRun)
        .where(ImportRun.user_id == user_id)
        .order_by(ImportRun.started_at.desc(), ImportRun.id.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [
        ImportRunResponse(
            id=r.id,
            user_id=r.user_id,
            source=r.source,
            file_name=r.file_name,
            started_at=r.started_at,
            finished_at=r.finished_at,
            status=r.status,
            counts=ImportCounts.model_validate(r.counts or {}),
            report=ImportReport.model_validate(r.report or {}),
        )
        for r in rows
    ]


async def get_user_import_run(
    session: AsyncSession,
    user_id: uuid.UUID,
    run_id: uuid.UUID,
) -> ImportRunResponse | None:
    """Return a single import run owned by `user_id`."""
    stmt = select(ImportRun).where(
        ImportRun.id == run_id,
        ImportRun.user_id == user_id,
    )
    r = (await session.execute(stmt)).scalar_one_or_none()
    if r is None:
        return None
    return ImportRunResponse(
        id=r.id,
        user_id=r.user_id,
        source=r.source,
        file_name=r.file_name,
        started_at=r.started_at,
        finished_at=r.finished_at,
        status=r.status,
        counts=ImportCounts.model_validate(r.counts or {}),
        report=ImportReport.model_validate(r.report or {}),
    )
