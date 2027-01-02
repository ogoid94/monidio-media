"""Reconciliation logic for Trakt exports (movies, shows, anime, ratings, lists)."""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.datetime_utils import ensure_utc as _ensure_utc
from app.imports.reconcile_common import (
    acquire_user_import_lock,
    append_report_decision,
    derive_series_status,
    get_last_import_at,
    load_watch_events,
    reconcile_library_entry,
    reconcile_rating,
    reconcile_watch_event,
    update_last_import_at,
)
from app.imports.schemas import ImportCounts, ImportDecisionEntry, ImportReport
from app.imports.titles import TitleRef, media_key, resolve_titles
from app.imports.trakt import ParsedTraktExport
from app.imports.trakt_anime import Target, TraktAnimeMatcher
from app.screen.service import TmdbApiClient
from app.tracking.models import LibraryEntry, ListItem, Rating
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

    # Find and store all titles BEFORE taking the per-user reconciliation lock: storing
    # commits, which would release it.
    all_refs: list[TitleRef] = []
    all_refs.extend(w.media for w in parsed.watches)
    all_refs.extend(ws.media for ws in parsed.watched_summaries)
    all_refs.extend(r.media for r in parsed.ratings)
    all_refs.extend(wl.media for wl in parsed.watchlist)
    for cl in parsed.lists:
        all_refs.extend(li.media for li in cl.items)
    titles = await resolve_titles(session, all_refs, tmdb_client=tmdb_client)
    anime_tmdb_ids = titles.anime_tmdb_ids

    anime = await TraktAnimeMatcher.load(session, parsed, anime_tmdb_ids)

    def _lookup_resolved_media(ref: TitleRef) -> uuid.UUID | None:
        key = media_key(ref)
        media_id = titles.media_ids.get(key)
        if media_id is None:
            counts.unmatched += 1
            report.unmatched.append(
                ImportDecisionEntry(
                    title=ref.title,
                    external_id=ref.tmdb_id or ref.imdb_id or ref.tvdb_id,
                    reason=titles.problems.get(key, "Not found on TMDB"),
                )
            )
        return media_id

    def _watch_targets(
        ref: TitleRef, season: int | None, episode: int | None
    ) -> list[Target]:
        if media_key(ref) in anime_tmdb_ids:
            return anime.watch(ref, season, episode)
        media_id = _lookup_resolved_media(ref)
        return [Target(media_id, ref.title, season, episode)] if media_id else []

    def _listed_targets(ref: TitleRef, where: str) -> list[Target]:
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

    def _record_touch(ref: TitleRef, target: Target, ts: datetime | None) -> None:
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

    events_cache = await load_watch_events(session, user_id)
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

    await session.flush()
    for mid, (title, latest_ts) in (touched_shows | touched_anime).items():
        status = await derive_series_status(session, user_id, mid)
        await _save_status(mid, title, status, latest_ts)
    watched_media = {media_id for (media_id, _, _), events in events_cache.items() if events}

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
            if (is_anime and target.media_id in watched_media) or (
                wl.listed_at is None and target.media_id in watched_ids
            ):
                counts.skipped += 1
                append_report_decision(
                    report.skipped,
                    ImportDecisionEntry(
                        title=target.title,
                        field="status",
                        reason=(
                            "Skipped undated watchlist status because title has watch history "
                            "in export"
                            if not is_anime
                            else "Skipped watchlist status because the entry was already watched"
                        ),
                    ),
                )
                continue
            await _save_status(target.media_id, target.title, "plan_to_watch", wl.listed_at)

    # 6. Reconcile custom lists
    for cl in parsed.lists:
        lst_stmt = (
            select(List)
            .where(List.user_id == user_id, List.kind == "custom", List.name == cl.name)
            .order_by(List.created_at, List.id)  # names can be used twice
            .limit(1)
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
                    append_report_decision(
                        report.imported,
                        ImportDecisionEntry(
                            title=target.title,
                            field=f"list:{cl.name}",
                            reason="Added item to custom list",
                        ),
                    )
                else:
                    counts.skipped += 1
                    append_report_decision(
                        report.skipped,
                        ImportDecisionEntry(
                            title=target.title,
                            field=f"list:{cl.name}",
                            reason="Item already in custom list",
                        ),
                    )

    await anime.add_to_report(session, counts, report)
    await update_last_import_at(session, user_id, "trakt", now)
    return counts, report
