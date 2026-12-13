"""Reconciliation logic for Trakt exports (movies, shows, episodes, ratings, lists)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.anibridge import get_anibridge_mapped_show_ids
from app.catalog.exceptions import AnimeSegregationError
from app.catalog.service import get_media_by_id
from app.core.datetime_utils import ensure_utc as _ensure_utc
from app.imports.reconcile_common import (
    acquire_user_import_lock,
    get_last_import_at,
    reconcile_library_entry,
    reconcile_rating,
    reconcile_watch_event,
    update_last_import_at,
)
from app.imports.schemas import ImportCounts, ImportDecisionEntry, ImportReport
from app.imports.trakt import ParsedTraktExport, TraktMediaRef
from app.screen.service import (
    TmdbApiClient,
    ensure_stored,
    find_tmdb_by_external_id,
    get_overrides_map,
    get_stored_aired_episode_positions,
)
from app.tracking.episodes import is_series_still_airing
from app.tracking.models import LibraryEntry, ListItem, Rating, WatchEvent
from app.users.models import List

logger = logging.getLogger(__name__)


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
        try:
            async with session.begin_nested():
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

                media_id = await ensure_stored(
                    session, ref.kind, tmdb_id, tmdb_client=effective_client, reject_anime=True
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
            resolved_cache[key] = "unmatched"
            unmatched_reasons[key] = f"Failed to fetch TMDB details: {exc}"
            counts.unmatched += 1
            report.unmatched.append(
                ImportDecisionEntry(
                    title=ref.title,
                    external_id=tmdb_id or ref.imdb_id or ref.tvdb_id,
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
    await acquire_user_import_lock(session, user_id)
    now = datetime.now(UTC)
    last_import_at = await get_last_import_at(session, user_id, "trakt")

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
        await reconcile_watch_event(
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
                await reconcile_watch_event(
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
                    await reconcile_watch_event(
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
        await reconcile_library_entry(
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
        media_obj = await get_media_by_id(session, mid)
        still_airing = (
            await is_series_still_airing(session, media_obj)
            if media_obj is not None
            else False
        )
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
        is_complete = bool(
            not still_airing
            and aired_positions
            and aired_positions.issubset(watched_positions)
        )
        derived_status = "completed" if is_complete else "watching"
        await reconcile_library_entry(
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
            await reconcile_library_entry(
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

        await reconcile_rating(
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
        await reconcile_library_entry(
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

    await update_last_import_at(session, user_id, "trakt", now)
    return counts, report
