"""Reconciliation logic for Trakt exports (movies, shows, anime, ratings, lists)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import cast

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
from app.imports.trakt_anime import MediaKey, Target, TraktAnimeMatcher, media_key
from app.screen.service import (
    TmdbApiClient,
    TmdbNotFoundError,
    ensure_stored,
    find_tmdb_by_external_id,
    get_overrides_map,
    get_stored_aired_episode_positions,
)
from app.tracking.episodes import is_anime_complete, is_series_still_airing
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

    # Resolved titles of the export: media_id, or None when TMDB doesn't know it.
    # Anime is kept apart: it is saved on AniList entries (I-10).
    resolved_cache: dict[MediaKey, uuid.UUID | None] = {}
    unmatched_reasons: dict[MediaKey, str] = {}
    anime_tmdb_ids: dict[MediaKey, int] = {}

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

    async def _resolve_trakt_media(ref: TraktMediaRef) -> None:
        key = media_key(ref)
        if key in resolved_cache or key in anime_tmdb_ids:
            return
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
                    resolved_cache[key] = None
                    unmatched_reasons[key] = "Not found on TMDB"
                    return
                resolved_cache[key] = await ensure_stored(
                    session, ref.kind, tmdb_id, tmdb_client=effective_client, reject_anime=True
                )
        except AnimeSegregationError:
            anime_tmdb_ids[key] = cast(int, tmdb_id)
        except TmdbNotFoundError:
            resolved_cache[key] = None
            unmatched_reasons[key] = "Not found on TMDB"
        except Exception as exc:
            resolved_cache[key] = None
            unmatched_reasons[key] = f"Failed to fetch TMDB details: {exc}"

    # Pre-resolve and store all referenced TMDB titles BEFORE taking the per-user
    # reconciliation lock so ensure_stored()'s commits never release the advisory lock.
    all_refs: list[TraktMediaRef] = []
    all_refs.extend(w.media for w in parsed.watches)
    all_refs.extend(ws.media for ws in parsed.watched_summaries)
    all_refs.extend(r.media for r in parsed.ratings)
    all_refs.extend(wl.media for wl in parsed.watchlist)
    for cl in parsed.lists:
        all_refs.extend(li.media for li in cl.items)

    unique_refs: dict[MediaKey, TraktMediaRef] = {}
    for ref in all_refs:
        unique_refs.setdefault(media_key(ref), ref)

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
                            anime_tmdb_ids[key] = ref.tmdb_id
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
            if media_key(ref) in anime_tmdb_ids:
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

    anime = await TraktAnimeMatcher.load(session, parsed, anime_tmdb_ids)

    def _lookup_resolved_media(ref: TraktMediaRef) -> uuid.UUID | None:
        key = media_key(ref)
        media_id = resolved_cache.get(key)
        if media_id is None:
            counts.unmatched += 1
            report.unmatched.append(
                ImportDecisionEntry(
                    title=ref.title,
                    external_id=ref.tmdb_id or ref.imdb_id or ref.tvdb_id,
                    reason=unmatched_reasons.get(key, "Not found on TMDB"),
                )
            )
        return media_id

    def _watch_targets(
        ref: TraktMediaRef, season: int | None, episode: int | None
    ) -> list[Target]:
        if media_key(ref) in anime_tmdb_ids:
            return anime.watch(ref, season, episode)
        media_id = _lookup_resolved_media(ref)
        return [Target(media_id, ref.title, season, episode)] if media_id else []

    def _listed_targets(ref: TraktMediaRef, where: str) -> list[Target]:
        if media_key(ref) in anime_tmdb_ids:
            return anime.listed(ref, where)
        media_id = _lookup_resolved_media(ref)
        return [Target(media_id, ref.title)] if media_id else []

    # Now start the atomic reconciliation transaction and acquire the advisory lock first
    await acquire_user_import_lock(session, user_id)
    now = datetime.now(UTC)
    last_import_at = await get_last_import_at(session, user_id, "trakt")

    # Track touched titles to derive library status after events
    touched_movies: dict[uuid.UUID, tuple[str, datetime | None]] = {}
    touched_shows: dict[uuid.UUID, tuple[str, datetime | None]] = {}
    touched_anime: dict[uuid.UUID, tuple[str, datetime | None]] = {}

    def _record_touch(ref: TraktMediaRef, target: Target, ts: datetime | None) -> None:
        if media_key(ref) in anime_tmdb_ids:
            touched = touched_anime
        else:
            touched = touched_movies if ref.kind == "movie" else touched_shows
        ts_utc = _ensure_utc(ts)
        _, prev_ts = touched.get(target.media_id, (target.title, None))
        latest = max((t for t in (prev_ts, ts_utc) if t is not None), default=None)
        touched[target.media_id] = (target.title, latest)

    async def _save_watch(target: Target, watched_at: datetime | None) -> None:
        await reconcile_watch_event(
            session,
            user_id=user_id,
            media_id=target.media_id,
            title=target.title,
            season_number=target.season_number,
            episode_number=target.episode_number,
            watched_at=watched_at,
            play_index=1,
            source="trakt",
            counts=counts,
            report=report,
            now=now,
            events_cache=events_cache,
        )

    async def _save_status(
        media_id: uuid.UUID, title: str, status: str, ts: datetime | None
    ) -> None:
        await reconcile_library_entry(
            session,
            user_id=user_id,
            media_id=media_id,
            title=title,
            status=status,
            status_ts=ts,
            notes=None,
            notes_ts=None,
            default_status_if_created=status,
            last_import_at=last_import_at,
            counts=counts,
            report=report,
            now=now,
            entries_cache=entries_by_media,
        )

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
        for target in _watch_targets(w.media, w.season_number, w.episode_number):
            await _save_watch(target, w.watched_at)
            _record_touch(w.media, target, w.watched_at)
    await session.flush()

    # 2. Reconcile watched-* summaries (fallback when history is incomplete)
    for ws in parsed.watched_summaries:
        plays: list[tuple[int | None, int | None, datetime | None]] = [*ws.episodes]
        if media_key(ws.media) not in anime_tmdb_ids:
            media_id = _lookup_resolved_media(ws.media)
            if media_id is None:
                continue
            _record_touch(ws.media, Target(media_id, ws.media.title), ws.last_watched_at)
        if ws.media.kind == "movie" or (not plays and media_key(ws.media) in anime_tmdb_ids):
            plays = [(None, None, ws.last_watched_at)]
        for s_num, e_num, played_at in plays:
            for target in _watch_targets(ws.media, s_num, e_num):
                position = (target.media_id, target.season_number, target.episode_number)
                # An imported watch without a date gets this one
                if all(
                    ev.watched_at is None and ev.source != "app"
                    for ev in events_cache.get(position, ())
                ):
                    await _save_watch(target, played_at)
                _record_touch(ws.media, target, played_at)
    await session.flush()

    # 3. Derive status for watched movies (Completed), TV shows and anime
    for mid, (title, latest_ts) in touched_movies.items():
        await _save_status(mid, title, "completed", latest_ts)

    for mid, (title, latest_ts) in touched_shows.items():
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
        await _save_status(mid, title, "completed" if is_complete else "watching", latest_ts)

    watched_by_media: dict[uuid.UUID, set[int | None]] = defaultdict(set)
    for (mid, _, episode_number), events in events_cache.items():
        if events:
            watched_by_media[mid].add(episode_number)
    for mid, (title, latest_ts) in touched_anime.items():
        media_obj = await get_media_by_id(session, mid)
        is_complete = media_obj is not None and await is_anime_complete(
            session, media_obj, watched_by_media[mid]
        )
        await _save_status(mid, title, "completed" if is_complete else "watching", latest_ts)

    watched_ids = touched_movies.keys() | touched_shows.keys() | touched_anime.keys()

    # 4. Reconcile ratings (movies, shows, seasons, episodes)
    for item in parsed.ratings:
        if media_key(item.media) in anime_tmdb_ids:
            targets = anime.rating(item.media, item.season_number, item.episode_number)
        else:
            targets = _watch_targets(item.media, item.season_number, item.episode_number)
        for target in targets:
            if target.media_id not in watched_ids:
                await reconcile_library_entry(
                    session,
                    user_id=user_id,
                    media_id=target.media_id,
                    title=target.title,
                    status=None,
                    status_ts=item.rated_at,
                    notes=None,
                    notes_ts=None,
                    default_status_if_created=(
                        "completed" if item.media.kind == "movie" else "watching"
                    ),
                    last_import_at=last_import_at,
                    counts=counts,
                    report=report,
                    now=now,
                    entries_cache=entries_by_media,
                )
            await reconcile_rating(
                session,
                user_id=user_id,
                media_id=target.media_id,
                title=target.title,
                season_number=target.season_number,
                episode_number=target.episode_number,
                rating_val=item.rating,
                rated_at=item.rated_at,
                source="trakt",
                last_import_at=last_import_at,
                counts=counts,
                report=report,
                now=now,
                ratings_cache=ratings_by_key,
            )

    # 5. Reconcile watchlist -> status 'plan_to_watch'
    for wl in parsed.watchlist:
        for target in _listed_targets(wl.media, "watchlist"):
            # An anime on the watchlist is the whole show: it doesn't put a season that was
            # already watched back to Plan to Watch
            is_anime = media_key(wl.media) in anime_tmdb_ids
            if (is_anime and watched_by_media.get(target.media_id)) or (
                wl.listed_at is None and target.media_id in watched_ids
            ):
                counts.skipped += 1
                report.skipped.append(
                    ImportDecisionEntry(
                        title=target.title,
                        field="status",
                        reason=(
                            "Skipped undated watchlist status because title has watch history "
                            "in export"
                            if not is_anime
                            else "Skipped watchlist status because the entry was already watched"
                        ),
                    )
                )
                continue
            await _save_status(target.media_id, target.title, "plan_to_watch", wl.listed_at)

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
            for target in _listed_targets(list_item.media, f'list "{cl.name}"'):
                if target.media_id not in existing_items_by_list[lst.id]:
                    session.add(
                        ListItem(
                            list_id=lst.id,
                            media_id=target.media_id,
                            position=list_item.rank or idx,
                            added_at=_ensure_utc(list_item.listed_at) or now,
                        )
                    )
                    await session.flush()
                    existing_items_by_list[lst.id].add(target.media_id)
                    counts.imported += 1
                    report.imported.append(
                        ImportDecisionEntry(
                            title=target.title,
                            field=f"list:{cl.name}",
                            reason="Added item to custom list",
                        )
                    )
                else:
                    counts.skipped += 1
                    report.skipped.append(
                        ImportDecisionEntry(
                            title=target.title,
                            field=f"list:{cl.name}",
                            reason="Item already in custom list",
                        )
                    )

    await anime.add_to_report(session, counts, report)
    await update_last_import_at(session, user_id, "trakt", now)
    return counts, report
