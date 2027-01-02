"""Tracking library operations, hydration, and completion reconciliation."""

from __future__ import annotations

import logging
import uuid
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, get_args

from sqlalchemy import ColumnElement, Select, and_, case, delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.service import get_anime_summaries_by_media_ids
from app.catalog.kinds import TITLE_KINDS, MediaKind
from app.catalog.service import Media, get_media_by_ids, get_or_create, get_or_create_title
from app.screen.models import Episode, Movie, Show
from app.screen.service import get_screen_summaries_by_media_ids
from app.tracking.episodes import (
    AIRED_ANIME_EPISODES_SQL,
    decode_tracking_cursor,
    encode_tracking_cursor,
    get_aired_anime_episode_counts,
    is_media_unreleased,
    is_series_still_airing,
    mark_all_regular_episodes_watched,
    resolve_and_ensure_stored,
)
from app.tracking.exceptions import InvalidPositionError, TrackingNotFoundError
from app.tracking.models import LibraryEntry, Rating, WatchEvent
from app.tracking.schemas import (
    BulkActionResponse,
    EpisodePosition,
    LibraryBulkActionRequest,
    LibraryEntryResponse,
    LibraryEntryUpsertRequest,
    LibraryPageResponse,
    LibraryQuickUpsertRequest,
    LibrarySortBy,
    LibraryStatus,
    LibraryStatusCover,
    LibraryStatusSummary,
    ListItemAddRequest,
    Ownership,
    SortDir,
)
from app.tracking.time_left import get_library_time_left
from app.tracking.titles import ensure_title_entry, get_title_summaries, save_title_entry

logger = logging.getLogger(__name__)

# Covers per status in the summary, and a few more titles in case some have no cover
_SUMMARY_COVERS = 2
_SPARE_COVERS = 4


def title_matches(q: str) -> ColumnElement[bool]:
    """Return a filter matching Media rows whose stored titles contain `q`."""
    pattern = f"%{q.strip()}%"
    return Media.id.in_(
        select(Media.id)
        .outerjoin(Movie, Movie.media_id == Media.id)
        .outerjoin(Show, Show.media_id == Media.id)
        .where(
            or_(
                Media.title.ilike(pattern),
                Movie.title.ilike(pattern),
                Show.name.ilike(pattern),
                text(
                    "EXISTS (SELECT 1 FROM anime_entries ae WHERE ae.media_id = media.id "
                    "AND (ae.title_english ILIKE :q_pat OR ae.title_romaji ILIKE :q_pat))"
                ).bindparams(q_pat=pattern),
            )
        )
    )


async def ensure_auto_library_entry(
    session: AsyncSession,
    user_id: uuid.UUID,
    media: Media,
    now: datetime,
    *,
    preferred_status: str | None = None,
    mark_completed: bool = False,
) -> LibraryEntry:
    """Ensure a LibraryEntry exists for (user_id, media_id), auto-following watching/completed."""
    if media.kind in TITLE_KINDS:
        return await ensure_title_entry(session, user_id, media, now)

    stmt = select(LibraryEntry).where(
        LibraryEntry.user_id == user_id,
        LibraryEntry.media_id == media.id,
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()
    unreleased = await is_media_unreleased(session, media)

    if unreleased:
        target_status = "plan_to_watch"
    elif preferred_status is not None:
        if preferred_status == "completed" and media.kind in ("tv", "anime"):
            if await is_series_still_airing(session, media):
                target_status = "watching"
            else:
                target_status = "completed"
        else:
            target_status = preferred_status
    else:
        target_status = "completed" if (media.kind == "movie" or mark_completed) else "watching"

    auto_follow = target_status in ("watching", "completed")

    if entry is None:
        entry = LibraryEntry(
            user_id=user_id,
            media_id=media.id,
            status=target_status,
            is_followed=auto_follow,
            status_updated_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(entry)
        await session.flush()
    else:
        was_active = entry.status in ("watching", "completed")
        if unreleased and entry.status != "plan_to_watch":
            entry.status = "plan_to_watch"
            entry.status_updated_at = now
            entry.updated_at = now
        elif preferred_status is not None and entry.status != target_status:
            entry.status = target_status
            entry.status_updated_at = now
            entry.updated_at = now
        # Auto-follow only when tracking starts, so a manual unfollow sticks (T-9)
        if entry.status in ("watching", "completed") and not was_active:
            entry.is_followed = True
            entry.updated_at = now
        await session.flush()

    return entry


async def fetch_media_metadata_map(
    session: AsyncSession,
    media_ids: list[uuid.UUID],
) -> dict[uuid.UUID, dict[str, Any]]:
    """Aggregate canonical Media and per-kind summaries for hydration."""
    if not media_ids:
        return {}
    unique_ids = list(dict.fromkeys(media_ids))
    media_rows = await get_media_by_ids(session, unique_ids)
    media_map = {m.id: m for m in media_rows}

    screen_ids = [m.id for m in media_rows if m.kind in ("movie", "tv")]
    anime_ids = [m.id for m in media_rows if m.kind == "anime"]

    screen_meta = await get_screen_summaries_by_media_ids(session, screen_ids)
    anime_meta = await get_anime_summaries_by_media_ids(session, anime_ids)
    title_meta = await get_title_summaries(session, media_rows)

    combined: dict[uuid.UUID, dict[str, Any]] = {}
    for mid, m in media_map.items():
        if m.kind in TITLE_KINDS:
            tm = title_meta.get(mid, {})
            combined[mid] = {
                "kind": m.kind,
                "tmdb_id": None,
                "anilist_id": None,
                "external_id": m.external_id,
                "title": tm.get("title") or m.title or "Untitled",
                "release_year": tm.get("release_year") or m.release_year,
                "poster_path": tm.get("poster_path"),
                "is_adult": bool(tm.get("is_adult", False)),
                "total_episodes": None,
            }
        elif m.kind == "anime":
            am = anime_meta.get(mid, {})
            combined[mid] = {
                "kind": "anime",
                "tmdb_id": None,
                "anilist_id": m.anilist_id,
                "title": am.get("title") or m.title or f"Anime #{m.anilist_id}",
                "release_year": am.get("release_year") or m.release_year,
                "poster_path": am.get("poster_path"),
                "backdrop_path": am.get("backdrop_path"),
                "is_adult": bool(am.get("is_adult", False)),
                "total_episodes": am.get("episodes"),
            }
        else:
            sm = screen_meta.get(mid, {})
            combined[mid] = {
                "kind": m.kind,
                "tmdb_id": m.tmdb_id,
                "anilist_id": None,
                "title": sm.get("title") or m.title or f"TMDB #{m.tmdb_id}",
                "release_year": sm.get("release_year") or m.release_year,
                "poster_path": sm.get("poster_path"),
                "backdrop_path": sm.get("backdrop_path"),
                "is_adult": False,
                "total_episodes": sm.get("total_episodes"),
            }
    return combined


async def hydrate_library_entries(
    session: AsyncSession,
    user_id: uuid.UUID,
    entries: list[LibraryEntry],
) -> list[LibraryEntryResponse]:
    """Hydrate library entries with title metadata, ratings, and next-episode pointers."""
    if not entries:
        return []
    media_ids = [e.media_id for e in entries]
    meta_map = await fetch_media_metadata_map(session, media_ids)

    # Fetch title-level ratings
    ratings_stmt = select(Rating).where(
        Rating.user_id == user_id,
        Rating.media_id.in_(media_ids),
        Rating.season_number.is_(None),
        Rating.episode_number.is_(None),
    )
    title_ratings = {
        r.media_id: int(r.rating)
        for r in (await session.execute(ratings_stmt)).scalars().all()
    }

    # Fetch watched positions per media_id
    events_stmt = select(
        WatchEvent.media_id,
        WatchEvent.season_number,
        WatchEvent.episode_number,
    ).where(
        WatchEvent.user_id == user_id,
        WatchEvent.media_id.in_(media_ids),
    )
    watched_positions: dict[uuid.UUID, set[tuple[int | None, int | None]]] = {
        mid: set() for mid in media_ids
    }
    play_counts: Counter[uuid.UUID] = Counter()
    for mid, s_num, e_num in (await session.execute(events_stmt)).all():
        if e_num is not None:
            watched_positions.setdefault(mid, set()).add((s_num, e_num))
        elif s_num is None and e_num is None:
            watched_positions.setdefault(mid, set()).add((None, None))
            play_counts[mid] += 1

    # Only episodes that already aired may be offered as "next" (Continue Watching).
    tv_ids = [mid for mid in media_ids if meta_map.get(mid, {}).get("kind") == "tv"]
    aired_tv_by_show: dict[uuid.UUID, set[tuple[int, int]]] = {}
    if tv_ids:
        today = datetime.now(UTC).date()
        aired_rows = (
            await session.execute(
                select(Episode.show_media_id, Episode.season_number, Episode.episode_number).where(
                    Episode.show_media_id.in_(tv_ids),
                    Episode.season_number > 0,
                    Episode.air_date.is_not(None),
                    Episode.air_date <= today,
                )
            )
        ).all()
        for sid, s_num, e_num in aired_rows:
            aired_tv_by_show.setdefault(sid, set()).add((int(s_num), int(e_num)))

    aired_anime = await get_aired_anime_episode_counts(
        session, [mid for mid in media_ids if meta_map.get(mid, {}).get("kind") == "anime"]
    )

    hydrated: list[LibraryEntryResponse] = []
    for entry in entries:
        meta = meta_map.get(entry.media_id, {})
        kind = meta.get("kind", "movie")
        pos_set = watched_positions.get(entry.media_id, set())
        total_eps = meta.get("total_episodes")

        if kind == "anime":
            native_eps = {ep for s_num, ep in pos_set if s_num is None and ep is not None}
            if native_eps:
                ep_watched_count = len(native_eps)
            elif (None, None) in pos_set:
                ep_watched_count = 1
            else:
                ep_watched_count = len(
                    {ep for s_num, ep in pos_set if ep is not None and s_num != 0}
                )
        else:
            ep_watched_count = len(
                {(s, e) for s, e in pos_set if e is not None and (s is None or s > 0)}
            )
            if (None, None) in pos_set and ep_watched_count == 0:
                ep_watched_count = 1

        next_ep: EpisodePosition | None = None
        if kind == "anime":
            watched_ep_nums = {ep for s_num, ep in pos_set if s_num is None and ep is not None}
            candidate_ep = 1
            while candidate_ep in watched_ep_nums:
                candidate_ep += 1
            aired_eps = aired_anime.get(entry.media_id)
            within_total = total_eps is None or candidate_ep <= total_eps
            within_aired = aired_eps is None or candidate_ep <= aired_eps
            if within_total and within_aired:
                next_ep = EpisodePosition(season_number=None, episode_number=candidate_ep)
        elif kind == "tv":
            unwatched = aired_tv_by_show.get(entry.media_id, set()) - pos_set
            if unwatched:
                s_num, e_num = min(unwatched)
                next_ep = EpisodePosition(season_number=s_num, episode_number=e_num)

        hydrated.append(
            LibraryEntryResponse(
                id=entry.id,
                user_id=entry.user_id,
                media_id=entry.media_id,
                kind=kind,
                tmdb_id=meta.get("tmdb_id"),
                anilist_id=meta.get("anilist_id"),
                external_id=meta.get("external_id"),
                title=meta.get("title", "Untitled"),
                release_year=meta.get("release_year"),
                poster_path=meta.get("poster_path"),
                backdrop_path=meta.get("backdrop_path"),
                is_adult=bool(meta.get("is_adult", False)),
                status=entry.status,
                is_followed=entry.is_followed,
                notes=entry.notes,
                title_rating=title_ratings.get(entry.media_id),
                episodes_watched=ep_watched_count,
                total_episodes=total_eps,
                next_episode=next_ep,
                play_count=play_counts[entry.media_id],
                hours_played=(
                    float(entry.hours_played) if entry.hours_played is not None else None
                ),
                platform=entry.platform,
                ownership=entry.ownership,
                status_updated_at=entry.status_updated_at,
                notes_updated_at=entry.notes_updated_at,
                created_at=entry.created_at,
                updated_at=entry.updated_at,
            )
        )
    return hydrated


async def _log_first_movie_watch(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    now: datetime,
) -> None:
    """Log a watch for a movie marked Completed, unless it already has one (T-14)."""
    has_watch = (
        await session.execute(
            select(WatchEvent.id)
            .where(WatchEvent.user_id == user_id, WatchEvent.media_id == media_id)
            .limit(1)
        )
    ).first()
    if has_watch is None:
        session.add(
            WatchEvent(
                user_id=user_id,
                media_id=media_id,
                watched_at=now,
                play_index=1,
                source="app",
                created_at=now,
            )
        )


async def upsert_library_entry(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: LibraryEntryUpsertRequest,
) -> LibraryEntryResponse:
    """Create or update a library entry."""
    now = datetime.now(UTC)
    media = await resolve_and_ensure_stored(session, req.media_id)
    if media.kind in TITLE_KINDS:
        title_entry = await save_title_entry(session, user_id, media, req)
        return (await hydrate_library_entries(session, user_id, [title_entry]))[0]
    if req.hours_played is not None or req.platform is not None:
        raise InvalidPositionError("Only video games have hours played and a platform.")
    if req.ownership is not None:
        raise InvalidPositionError("Only books, board games and video games can be owned.")

    stmt = select(LibraryEntry).where(
        LibraryEntry.user_id == user_id,
        LibraryEntry.media_id == media.id,
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()

    unreleased = await is_media_unreleased(session, media)
    still_airing = (
        await is_series_still_airing(session, media)
        if media.kind in ("tv", "anime") and not unreleased
        else False
    )

    if unreleased and req.status is not None and req.status != "plan_to_watch":
        raise InvalidPositionError(
            "Unreleased titles can only be marked as plan_to_watch."
        )

    requested_status = req.status
    mark_all_aired_on_status = False
    if requested_status == "completed" and media.kind in ("tv", "anime"):
        mark_all_aired_on_status = True
        if still_airing:
            # Series is still coming: mark aired episodes watched, but keep status as watching
            requested_status = "watching"

    # Movies have no Follow button: they are followed automatically iff unreleased + plan_to_watch
    # or completed. An explicit value is only sent to undo a change.
    if media.kind == "movie":
        if entry is None:
            initial_status = (
                "plan_to_watch" if unreleased else (requested_status or "plan_to_watch")
            )
            initial_follow = (
                unreleased and initial_status == "plan_to_watch"
            ) or initial_status == "completed"
            entry = LibraryEntry(
                user_id=user_id,
                media_id=media.id,
                status=initial_status,
                is_followed=initial_follow,
                notes=req.notes if "notes" in req.model_fields_set else None,
                status_updated_at=now,
                notes_updated_at=now if "notes" in req.model_fields_set else None,
                created_at=now,
                updated_at=now,
            )
            session.add(entry)
        else:
            if requested_status is not None and requested_status != entry.status:
                entry.status = requested_status
                entry.status_updated_at = now
            if unreleased and entry.status != "plan_to_watch":
                entry.status = "plan_to_watch"
                entry.status_updated_at = now
            if (unreleased and entry.status == "plan_to_watch") or entry.status == "completed":
                entry.is_followed = True
            if "notes" in req.model_fields_set:
                entry.notes = req.notes
                entry.notes_updated_at = now
            entry.updated_at = now
        if req.is_followed is not None:
            entry.is_followed = req.is_followed
    else:
        # TV & Anime
        if entry is None:
            initial_status = (
                "plan_to_watch"
                if unreleased
                else (requested_status or "plan_to_watch")
            )
            initial_follow = (
                req.is_followed
                if req.is_followed is not None
                else (initial_status in ("watching", "completed"))
            )
            if initial_status in ("watching", "completed") and req.is_followed is None:
                initial_follow = True

            entry = LibraryEntry(
                user_id=user_id,
                media_id=media.id,
                status=initial_status,
                is_followed=initial_follow,
                notes=req.notes if "notes" in req.model_fields_set else None,
                status_updated_at=now,
                notes_updated_at=now if "notes" in req.model_fields_set else None,
                created_at=now,
                updated_at=now,
            )
            session.add(entry)
        else:
            was_active = entry.status in ("watching", "completed")
            if requested_status is not None and requested_status != entry.status:
                entry.status = requested_status
                entry.status_updated_at = now
            if unreleased and entry.status != "plan_to_watch":
                entry.status = "plan_to_watch"
                entry.status_updated_at = now

            if req.is_followed is not None:
                entry.is_followed = req.is_followed
            elif entry.status in ("watching", "completed") and not was_active:
                entry.is_followed = True

            if "notes" in req.model_fields_set:
                entry.notes = req.notes
                entry.notes_updated_at = now
            entry.updated_at = now

    if media.kind == "movie" and req.status == "completed":
        await _log_first_movie_watch(session, user_id, media.id, now)

    if mark_all_aired_on_status and not unreleased:
        await mark_all_regular_episodes_watched(session, user_id, media, now)

    # Refresh TV episodes immediately when following (PRD C-1, C-3)
    if req.is_followed and media.kind == "tv" and media.tmdb_id is not None:
        try:
            from app.screen.storage import ensure_stored

            await ensure_stored(session, "tv", media.tmdb_id, force_refresh=True)
        except Exception as exc:
            logger.warning("Failed immediate TV refresh for tmdb_id=%s: %s", media.tmdb_id, exc)

    await session.flush()
    return (await hydrate_library_entries(session, user_id, [entry]))[0]


async def delete_library_entry(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
) -> None:
    """Remove a library entry owned by user_id."""
    stmt = select(LibraryEntry).where(
        LibraryEntry.user_id == user_id,
        LibraryEntry.media_id == media_id,
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()
    if entry is None:
        raise TrackingNotFoundError(f"Library entry for media {media_id} not found.")

    await session.delete(entry)
    await session.flush()


async def summarize_library(
    session: AsyncSession, user_id: uuid.UUID, *, kinds: Sequence[MediaKind] = ()
) -> list[LibraryStatusSummary]:
    """Titles per status, with the covers of the ones changed last (R131)."""
    ranked = (
        select(
            LibraryEntry.id,
            LibraryEntry.status,
            func.count().over(partition_by=LibraryEntry.status).label("total"),
            func.row_number()
            .over(
                partition_by=LibraryEntry.status,
                order_by=(LibraryEntry.updated_at.desc(), LibraryEntry.id.desc()),
            )
            .label("place"),
        )
        .join(Media, Media.id == LibraryEntry.media_id)
        .where(LibraryEntry.user_id == user_id)
    )
    if kinds:
        ranked = ranked.where(Media.kind.in_(kinds))
    latest = ranked.subquery()
    rows = (
        await session.execute(
            select(LibraryEntry, latest.c.total)
            .join(latest, latest.c.id == LibraryEntry.id)
            .where(latest.c.place <= _SUMMARY_COVERS + _SPARE_COVERS)
            .order_by(latest.c.place)
        )
    ).all()
    totals = {entry.status: total for entry, total in rows}
    hydrated = await hydrate_library_entries(session, user_id, [entry for entry, _ in rows])
    statuses: tuple[LibraryStatus, ...] = get_args(LibraryStatus)
    return [
        LibraryStatusSummary(
            status=status,
            count=totals.get(status, 0),
            covers=[
                LibraryStatusCover(kind=item.kind, poster_path=item.poster_path)
                for item in hydrated
                if item.status == status and item.poster_path
            ][:_SUMMARY_COVERS],
        )
        for status in statuses
    ]


async def _filter_library(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    kinds: Sequence[MediaKind] = (),
    status: str | None = None,
    is_followed: bool | None = None,
    forgotten: bool = False,
    unrated: bool = False,
    ownership: Ownership | None = None,
    q: str | None = None,
) -> Select[LibraryEntry]:
    """Select the library entries that match the filters, without an order."""
    stmt = (
        select(LibraryEntry)
        .join(Media, Media.id == LibraryEntry.media_id)
        .where(LibraryEntry.user_id == user_id)
    )
    if kinds:
        stmt = stmt.where(Media.kind.in_(kinds))
    if status is not None:
        stmt = stmt.where(LibraryEntry.status == status)
    if is_followed is not None:
        stmt = stmt.where(LibraryEntry.is_followed.is_(is_followed))
    if forgotten:
        time_left = await get_library_time_left(session, user_id)
        stmt = stmt.where(
            LibraryEntry.media_id.in_([i.media_id for i in time_left.items if i.is_forgotten])
        )

    if unrated:
        stmt = stmt.where(
            ~select(Rating.id)
            .where(
                Rating.user_id == user_id,
                Rating.media_id == LibraryEntry.media_id,
                Rating.season_number.is_(None),
                Rating.episode_number.is_(None),
            )
            .exists()
        )
    if ownership is not None:
        # "Not owned" says nothing about movies, TV and anime
        stmt = stmt.where(LibraryEntry.ownership == ownership, Media.kind.in_(TITLE_KINDS))
    if q and q.strip():
        stmt = stmt.where(title_matches(q))
    return stmt


async def pick_random_library_entry(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    kinds: Sequence[MediaKind] = (),
    status: str | None = None,
    is_followed: bool | None = None,
    unrated: bool = False,
    ownership: Ownership | None = None,
    q: str | None = None,
    exclude: uuid.UUID | None = None,
) -> LibraryEntryResponse | None:
    """Pick one matching title. `exclude`, the last pick, only returns when it is the only one."""
    stmt = await _filter_library(
        session,
        user_id,
        kinds=kinds,
        status=status,
        is_followed=is_followed,
        unrated=unrated,
        ownership=ownership,
        q=q,
    )
    if ownership is None:
        # Nobody can read or play tonight what is only on the wishlist (R141)
        stmt = stmt.where(LibraryEntry.ownership != "wishlist")
    if exclude is not None:
        stmt = stmt.order_by(LibraryEntry.media_id == exclude)
    entry = (await session.execute(stmt.order_by(func.random()).limit(1))).scalar_one_or_none()
    if entry is None:
        return None
    return (await hydrate_library_entries(session, user_id, [entry]))[0]


async def list_library_entries(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    kinds: Sequence[MediaKind] = (),
    status: str | None = None,
    is_followed: bool | None = None,
    forgotten: bool = False,
    unrated: bool = False,
    ownership: Ownership | None = None,
    q: str | None = None,
    sort_by: LibrarySortBy = "updated_at",
    sort_dir: SortDir = "desc",
    limit: int = 24,
    cursor: str | None = None,
) -> LibraryPageResponse:
    """Paginated library entries with sorting (updated_at, rating, title, release_year)."""
    stmt = await _filter_library(
        session,
        user_id,
        kinds=kinds,
        status=status,
        is_followed=is_followed,
        forgotten=forgotten,
        unrated=unrated,
        ownership=ownership,
        q=q,
    )

    use_keyset = sort_by == "updated_at" and sort_dir == "desc"
    if use_keyset:
        if cursor:
            raw_ts, raw_id = decode_tracking_cursor(cursor)
            if not isinstance(raw_ts, str) or raw_ts == "offset":
                raise ValueError("Invalid library cursor timestamp")
            cursor_ts = datetime.fromisoformat(raw_ts)
            cursor_id = uuid.UUID(raw_id)
            stmt = stmt.where(
                or_(
                    LibraryEntry.updated_at < cursor_ts,
                    and_(
                        LibraryEntry.updated_at == cursor_ts,
                        LibraryEntry.id < cursor_id,
                    ),
                )
            )

        stmt = stmt.order_by(LibraryEntry.updated_at.desc(), LibraryEntry.id.desc()).limit(
            limit + 1
        )
        rows = list((await session.execute(stmt)).scalars().all())
        has_more = len(rows) > limit
        kept = rows[:limit]
        next_cursor = (
            encode_tracking_cursor(kept[-1].updated_at.isoformat(), str(kept[-1].id))
            if has_more and kept
            else None
        )
    else:
        offset = 0
        if cursor:
            raw_kind, raw_offset = decode_tracking_cursor(cursor)
            if raw_kind != "offset":
                raise ValueError("Invalid library offset cursor")
            offset = max(0, int(raw_offset))

        if sort_by == "rating":
            stmt = stmt.outerjoin(
                Rating,
                and_(
                    Rating.user_id == user_id,
                    Rating.media_id == LibraryEntry.media_id,
                    Rating.season_number.is_(None),
                    Rating.episode_number.is_(None),
                ),
            )
            order_col = (
                Rating.rating.asc().nullslast()
                if sort_dir == "asc"
                else Rating.rating.desc().nullslast()
            )
            stmt = stmt.order_by(
                order_col,
                LibraryEntry.updated_at.desc(),
                LibraryEntry.id.desc(),
            )
        elif sort_by == "title":
            stmt = stmt.outerjoin(Movie, Movie.media_id == Media.id).outerjoin(
                Show, Show.media_id == Media.id
            )
            title_expr = func.lower(
                func.coalesce(Movie.title, Show.name, Media.title, "")
            )
            stmt = stmt.order_by(
                title_expr.asc() if sort_dir == "asc" else title_expr.desc(),
                LibraryEntry.id.desc(),
            )
        elif sort_by == "release_year":
            year_col = (
                Media.release_year.asc().nullslast()
                if sort_dir == "asc"
                else Media.release_year.desc().nullslast()
            )
            stmt = stmt.order_by(
                year_col,
                LibraryEntry.updated_at.desc(),
                LibraryEntry.id.desc(),
            )
        elif sort_by == "last_watched":
            # Plays without a date (MAL, Stremio) say nothing about when, so they don't count as
            # watched on the day of the import. A title without any play counts from its status.
            last_watch_sq = (
                select(
                    WatchEvent.media_id.label("lw_media_id"),
                    func.max(WatchEvent.watched_at).label("last_watched_at"),
                )
                .where(WatchEvent.user_id == user_id)
                .group_by(WatchEvent.media_id)
                .subquery()
            )
            stmt = stmt.outerjoin(
                last_watch_sq,
                last_watch_sq.c.lw_media_id == LibraryEntry.media_id,
            )
            last_active = case(
                (
                    and_(
                        last_watch_sq.c.lw_media_id.is_(None),
                        LibraryEntry.status == "watching",
                    ),
                    LibraryEntry.status_updated_at,
                ),
                else_=last_watch_sq.c.last_watched_at,
            )
            lw_col = (
                last_active.asc().nullslast()
                if sort_dir == "asc"
                else last_active.desc().nullslast()
            )
            stmt = stmt.order_by(
                lw_col,
                LibraryEntry.updated_at.desc(),
                LibraryEntry.id.desc(),
            )
        elif sort_by == "created_at":
            created_col = (
                LibraryEntry.created_at.asc()
                if sort_dir == "asc"
                else LibraryEntry.created_at.desc()
            )
            stmt = stmt.order_by(created_col, LibraryEntry.id.desc())
        else:
            stmt = stmt.order_by(LibraryEntry.updated_at.asc(), LibraryEntry.id.asc())

        stmt = stmt.offset(offset).limit(limit + 1)
        rows = list((await session.execute(stmt)).scalars().all())
        has_more = len(rows) > limit
        kept = rows[:limit]
        next_cursor = (
            encode_tracking_cursor("offset", str(offset + len(kept)))
            if has_more and kept
            else None
        )

    items = await hydrate_library_entries(session, user_id, kept)
    return LibraryPageResponse(items=items, next_cursor=next_cursor)


async def quick_upsert_library_entry(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: LibraryQuickUpsertRequest,
) -> LibraryEntryResponse:
    """Resolve media_id from external ID (when needed) and upsert library status."""
    resolved_media_id = req.media_id
    if resolved_media_id is None:
        if req.kind in ("movie", "tv"):
            if req.tmdb_id is None:
                raise ValueError(f"{req.kind} quick-upsert requires media_id or tmdb_id.")
            media = await get_or_create(session, kind=req.kind, tmdb_id=req.tmdb_id)
            resolved_media_id = media.id
        elif req.kind in ("book", "boardgame", "game"):
            if req.external_id is None:
                raise ValueError(f"{req.kind} quick-upsert requires media_id or external_id.")
            media = await get_or_create_title(session, req.kind, req.external_id)
            resolved_media_id = media.id
        else:
            if req.anilist_id is None:
                raise ValueError("anime quick-upsert requires media_id or anilist_id.")
            media = await get_or_create(session, kind="anime", anilist_id=req.anilist_id)
            resolved_media_id = media.id

    return await upsert_library_entry(
        session,
        user_id,
        LibraryEntryUpsertRequest(media_id=resolved_media_id, status=req.status),
    )


async def bulk_library_action(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: LibraryBulkActionRequest,
) -> BulkActionResponse:
    """Apply a batch action (set_status, delete, or add_to_list) across library media IDs."""
    unique_ids = list(dict.fromkeys(req.media_ids))
    if not unique_ids:
        return BulkActionResponse(updated=0)

    if req.action == "set_status":
        if req.status is None:
            raise ValueError("status is required for set_status bulk action.")
        updated = 0
        failed = 0
        errors: list[str] = []
        for mid in unique_ids:
            try:
                await upsert_library_entry(
                    session,
                    user_id,
                    LibraryEntryUpsertRequest(media_id=mid, status=req.status),
                )
                updated += 1
            except (InvalidPositionError, TrackingNotFoundError) as exc:
                failed += 1
                errors.append(str(exc))
        return BulkActionResponse(updated=updated, failed=failed, errors=errors)

    if req.action == "delete":
        await session.execute(
            delete(WatchEvent).where(
                WatchEvent.user_id == user_id,
                WatchEvent.media_id.in_(unique_ids),
            )
        )
        res = await session.execute(
            delete(LibraryEntry).where(
                LibraryEntry.user_id == user_id,
                LibraryEntry.media_id.in_(unique_ids),
            )
        )
        await session.flush()
        return BulkActionResponse(updated=int(getattr(res, "rowcount", 0) or 0))

    if req.list_id is None:
        raise ValueError("list_id is required for add_to_list bulk action.")

    from app.tracking.lists import add_item_to_list

    updated = 0
    failed = 0
    errors = []
    for mid in unique_ids:
        try:
            await add_item_to_list(
                session,
                user_id,
                req.list_id,
                ListItemAddRequest(media_id=mid),
            )
            updated += 1
        except TrackingNotFoundError as exc:
            if f"List {req.list_id}" in str(exc):
                raise
            failed += 1
            errors.append(str(exc))
        except InvalidPositionError as exc:
            failed += 1
            errors.append(str(exc))
    return BulkActionResponse(updated=updated, failed=failed, errors=errors)


async def reconcile_followed_completed_entries(session: AsyncSession) -> int:
    """Move followed 'completed' TV/Anime entries back to 'watching' if a new episode aired."""
    today = datetime.now(UTC).date()
    now = datetime.now(UTC)

    # 1. TV Shows: followed + completed where an aired regular episode is not watched by the user
    tv_stmt = text(
        """
        UPDATE library_entries le
        SET status = 'watching',
            status_updated_at = :now,
            updated_at = :now
        FROM media m
        WHERE le.media_id = m.id
          AND m.kind = 'tv'
          AND le.is_followed = true
          AND le.status = 'completed'
          AND EXISTS (
              SELECT 1
              FROM episodes ep
              WHERE ep.show_media_id = le.media_id
                AND ep.season_number > 0
                AND ep.air_date IS NOT NULL
                AND ep.air_date <= :today
                AND NOT EXISTS (
                    SELECT 1
                    FROM watch_events we
                    WHERE we.user_id = le.user_id
                      AND we.media_id = le.media_id
                      AND we.season_number = ep.season_number
                      AND we.episode_number = ep.episode_number
                )
          )
        RETURNING le.user_id
        """
    )

    # 2. Anime: followed + completed where aired episodes > watched distinct episodes
    anime_stmt = text(
        """
        WITH anime_aired AS (
            SELECT ae.media_id, COALESCE(:aired, 0) AS aired_count
            FROM anime_entries ae
            WHERE ae.status IN ('RELEASING', 'FINISHED')
        )
        UPDATE library_entries le
        SET status = 'watching',
            status_updated_at = :now,
            updated_at = :now
        FROM anime_aired aa
        WHERE le.media_id = aa.media_id
          AND le.is_followed = true
          AND le.status = 'completed'
          AND aa.aired_count > (
              SELECT COUNT(DISTINCT we.episode_number)
              FROM watch_events we
              WHERE we.user_id = le.user_id
                AND we.media_id = le.media_id
                AND we.episode_number IS NOT NULL
          )
        RETURNING le.user_id
        """.replace(":aired", AIRED_ANIME_EPISODES_SQL)
    )

    tv_users = (await session.execute(tv_stmt, {"now": now, "today": today})).scalars().all()
    anime_users = (await session.execute(anime_stmt, {"now": now})).scalars().all()
    if tv_users or anime_users:
        await session.flush()

    return len(tv_users) + len(anime_users)
