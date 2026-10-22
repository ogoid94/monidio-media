"""Tracking domain service: library, watch events, ratings, lists, Favourites, and progress."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import and_, delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.service import get_anime_summaries_by_media_ids
from app.catalog.service import Media, get_media_by_id, get_media_by_ids
from app.screen.models import Episode, Movie, Show
from app.screen.service import (
    ensure_stored,
    get_screen_summaries_by_media_ids,
    get_stored_aired_episode_positions,
    is_screen_media_stored,
)
from app.tracking.exceptions import (
    ImmutableListError,
    InvalidPositionError,
    TrackingNotFoundError,
)
from app.tracking.models import LibraryEntry, ListItem, Rating, WatchEvent
from app.tracking.schemas import (
    EpisodePosition,
    LibraryEntryResponse,
    LibraryEntryUpsertRequest,
    LibraryPageResponse,
    ListCreateRequest,
    ListItemAddRequest,
    ListItemResponse,
    ListItemsPageResponse,
    ListReorderRequest,
    ListSummaryResponse,
    ListUpdateRequest,
    MediaTrackingStateResponse,
    PositionWatchCount,
    RatingResponse,
    RatingUpsertRequest,
    WatchEventBulkCreateRequest,
    WatchEventBulkEpisodeItem,
    WatchEventCreateRequest,
    WatchEventResponse,
    WatchEventsPageResponse,
    WatchEventUnwatchRequest,
    WatchEventUpdateRequest,
)
from app.users.models import List, User


# ---------------------------------------------------------------------------
# Keyset Pagination Cursor Helpers
# ---------------------------------------------------------------------------
def encode_tracking_cursor(sort_val: str | int | None, unique_id: str) -> str:
    payload = {"v": sort_val, "id": unique_id}
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_tracking_cursor(cursor: str) -> tuple[Any, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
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
    - anime:
      - season_number may be NULL (native AniList episode / title level / movie) or >= 0
        (TMDB-season-coordinated episode or season rating).
      - rating: (NULL, NULL) entry rating, (NULL, m) AniList episode rating,
        (n, NULL) season rating, or (n, m) TMDB-coordinated episode rating.
      - watch_event: (NULL, NULL) for standalone anime movie, (NULL, m) for
        AniList episode, or (n, m) for unmapped TMDB season/special episode.
        (n, NULL) is forbidden on watch_event.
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
        if season_number is not None and season_number < 0:
            raise InvalidPositionError("Anime season_number must be >= 0.")
        if episode_number is not None and episode_number < 1:
            raise InvalidPositionError("Anime episode_number must be >= 1.")
        if target_type == "watch_event" and season_number is not None and episode_number is None:
            raise InvalidPositionError(
                "Anime watch events with a season_number require episode_number >= 1."
            )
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
# Unreleased Media Check
# ---------------------------------------------------------------------------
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
        if int(aired_ep_count or 0) > 0:
            return False
        return first_air is None or first_air > today

    if media.kind == "anime":
        row = (
            await session.execute(
                text(
                    "SELECT status, start_date FROM anime_entries WHERE media_id = :mid"
                ),
                {"mid": media.id},
            )
        ).mappings().first()
        if not row:
            return False
        if row["status"] == "NOT_YET_RELEASED":
            return True
        start_date = row["start_date"]
        return bool(
            start_date and len(str(start_date)) >= 10 and str(start_date)[:10] > today_iso
        )

    return False


# ---------------------------------------------------------------------------
# Internal Helpers: Media Storage, Auto-Library, and data_version
# ---------------------------------------------------------------------------
async def _resolve_and_ensure_stored(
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
    return media


async def _increment_user_data_version(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> None:
    """Increment users.data_version in the current transaction (R5, R39)."""
    await session.execute(
        update(User)
        .where(User.id == user_id)
        .values(data_version=User.data_version + 1)
    )


async def _ensure_auto_library_entry(
    session: AsyncSession,
    user_id: uuid.UUID,
    media: Media,
    now: datetime,
    *,
    mark_completed: bool = False,
) -> LibraryEntry:
    """Auto-create library entry on first watch event or rating (PRD T-14, R8)."""
    stmt = select(LibraryEntry).where(
        LibraryEntry.user_id == user_id,
        LibraryEntry.media_id == media.id,
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()
    if entry is not None:
        return entry

    default_status = "completed" if (media.kind == "movie" or mark_completed) else "watching"
    entry = LibraryEntry(
        user_id=user_id,
        media_id=media.id,
        status=default_status,
        is_followed=False,
        status_updated_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(entry)
    await session.flush()
    return entry


async def _fetch_media_metadata_map(
    session: AsyncSession,
    media_ids: list[uuid.UUID],
) -> dict[uuid.UUID, dict[str, Any]]:
    """Aggregate canonical Media + Screen + Anime summaries for hydration."""
    if not media_ids:
        return {}
    unique_ids = list(dict.fromkeys(media_ids))
    media_rows = await get_media_by_ids(session, unique_ids)
    media_map = {m.id: m for m in media_rows}

    screen_ids = [m.id for m in media_rows if m.kind in ("movie", "tv")]
    anime_ids = [m.id for m in media_rows if m.kind == "anime"]

    screen_meta = await get_screen_summaries_by_media_ids(session, screen_ids)
    anime_meta = await get_anime_summaries_by_media_ids(session, anime_ids)

    combined: dict[uuid.UUID, dict[str, Any]] = {}
    for mid, m in media_map.items():
        if m.kind == "anime":
            am = anime_meta.get(mid, {})
            combined[mid] = {
                "kind": "anime",
                "tmdb_id": None,
                "anilist_id": m.anilist_id,
                "title": am.get("title") or m.title or f"Anime #{m.anilist_id}",
                "release_year": am.get("release_year") or m.release_year,
                "poster_path": am.get("poster_path"),
                "is_adult": bool(am.get("is_adult", False)),
                "total_episodes": am.get("episodes"),
                "episodes": [],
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
                "is_adult": False,
                "total_episodes": sm.get("total_episodes"),
                "episodes": sm.get("episodes", []),
            }
    return combined


# ---------------------------------------------------------------------------
# Library Operations
# ---------------------------------------------------------------------------
async def _hydrate_library_entries(
    session: AsyncSession,
    user_id: uuid.UUID,
    entries: list[LibraryEntry],
) -> list[LibraryEntryResponse]:
    if not entries:
        return []
    media_ids = [e.media_id for e in entries]
    meta_map = await _fetch_media_metadata_map(session, media_ids)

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
    for mid, s_num, e_num in (await session.execute(events_stmt)).all():
        if e_num is not None:
            watched_positions.setdefault(mid, set()).add((s_num, e_num))
        elif s_num is None and e_num is None:
            watched_positions.setdefault(mid, set()).add((None, None))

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
            if total_eps is None or candidate_ep <= total_eps:
                next_ep = EpisodePosition(season_number=None, episode_number=candidate_ep)
        elif kind == "tv":
            known_eps: list[tuple[int, int]] = meta.get("episodes", [])
            if known_eps:
                for s_num, e_num in known_eps:
                    if (s_num, e_num) not in pos_set:
                        next_ep = EpisodePosition(season_number=s_num, episode_number=e_num)
                        break
            else:
                tv_watched = sorted(
                    (s, e) for s, e in pos_set if s is not None and e is not None and s > 0
                )
                if tv_watched:
                    last_s, last_e = tv_watched[-1]
                    next_ep = EpisodePosition(season_number=last_s, episode_number=last_e + 1)
                else:
                    next_ep = EpisodePosition(season_number=1, episode_number=1)

        hydrated.append(
            LibraryEntryResponse(
                id=entry.id,
                user_id=entry.user_id,
                media_id=entry.media_id,
                kind=kind,
                tmdb_id=meta.get("tmdb_id"),
                anilist_id=meta.get("anilist_id"),
                title=meta.get("title", "Untitled"),
                release_year=meta.get("release_year"),
                poster_path=meta.get("poster_path"),
                is_adult=bool(meta.get("is_adult", False)),
                status=entry.status,
                is_followed=entry.is_followed,
                notes=entry.notes,
                title_rating=title_ratings.get(entry.media_id),
                episodes_watched=ep_watched_count,
                total_episodes=total_eps,
                next_episode=next_ep,
                status_updated_at=entry.status_updated_at,
                notes_updated_at=entry.notes_updated_at,
                created_at=entry.created_at,
                updated_at=entry.updated_at,
            )
        )
    return hydrated


async def _mark_all_regular_episodes_watched(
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
        anime_meta = await get_anime_summaries_by_media_ids(session, [media.id])
        total_eps = anime_meta.get(media.id, {}).get("episodes")
        if not isinstance(total_eps, int) or total_eps <= 0:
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
        missing_eps = [ep for ep in range(1, total_eps + 1) if ep not in watched_eps]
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


async def _sync_completion_and_follow_after_watch(
    session: AsyncSession,
    user_id: uuid.UUID,
    media: Media,
    entry: LibraryEntry,
    now: datetime,
) -> None:
    """If all regular episodes of a TV show or anime are watched, set Completed + Follow."""
    if media.kind == "tv":
        aired_positions = await get_stored_aired_episode_positions(session, media.id)
        if not aired_positions:
            return
        watched_rows = (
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
            (int(s), int(e)) for s, e in watched_rows if s is not None and e is not None
        }
        if aired_positions.issubset(watched_set):
            entry.status = "completed"
            entry.status_updated_at = now
            entry.is_followed = True
            entry.updated_at = now
            await session.flush()

    elif media.kind == "anime":
        anime_meta = await get_anime_summaries_by_media_ids(session, [media.id])
        total_eps = anime_meta.get(media.id, {}).get("episodes")
        if not isinstance(total_eps, int) or total_eps <= 0:
            return
        watched_anime_rows = (
            await session.execute(
                select(WatchEvent.episode_number).where(
                    WatchEvent.user_id == user_id,
                    WatchEvent.media_id == media.id,
                    WatchEvent.season_number.is_(None),
                    WatchEvent.episode_number.is_not(None),
                )
            )
        ).all()
        watched_eps = {int(e) for (e,) in watched_anime_rows if e is not None}
        if set(range(1, total_eps + 1)).issubset(watched_eps):
            entry.status = "completed"
            entry.status_updated_at = now
            entry.is_followed = True
            entry.updated_at = now
            await session.flush()


async def upsert_library_entry(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: LibraryEntryUpsertRequest,
) -> LibraryEntryResponse:
    """Create or update a library entry and increment users.data_version."""
    now = datetime.now(UTC)
    media = await _resolve_and_ensure_stored(session, req.media_id)

    stmt = select(LibraryEntry).where(
        LibraryEntry.user_id == user_id,
        LibraryEntry.media_id == media.id,
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()

    marking_completed = req.status == "completed" and media.kind in ("tv", "anime")

    unreleased = await is_media_unreleased(session, media)
    if unreleased and req.status is not None and req.status != "plan_to_watch":
        raise InvalidPositionError(
            "Unreleased titles can only use the 'plan_to_watch' status."
        )

    # Movies do not expose a manual Follow button;
    # follow automatically iff unreleased + plan_to_watch
    if media.kind == "movie":
        effective_status = req.status or (entry.status if entry else "plan_to_watch")
        effective_follow = unreleased and effective_status == "plan_to_watch"
    else:
        if entry is None:
            effective_status = req.status or "plan_to_watch"
            effective_follow = (
                req.is_followed
                if req.is_followed is not None
                else bool(marking_completed)
            )
        else:
            effective_status = req.status or entry.status
            if req.is_followed is not None:
                effective_follow = req.is_followed
            elif marking_completed:
                effective_follow = True
            else:
                effective_follow = entry.is_followed

    if entry is None:
        entry = LibraryEntry(
            user_id=user_id,
            media_id=media.id,
            status=effective_status,
            is_followed=effective_follow,
            notes=req.notes,
            status_updated_at=now,
            notes_updated_at=now if req.notes is not None else None,
            created_at=now,
            updated_at=now,
        )
        session.add(entry)
        await session.flush()
    else:
        if req.status is not None and req.status != entry.status:
            entry.status = req.status
            entry.status_updated_at = now
        entry.is_followed = effective_follow
        if "notes" in req.model_fields_set:
            entry.notes = req.notes
            entry.notes_updated_at = now
        entry.updated_at = now

    if marking_completed:
        await _mark_all_regular_episodes_watched(session, user_id, media, now)

    await _increment_user_data_version(session, user_id)
    await session.flush()
    return (await _hydrate_library_entries(session, user_id, [entry]))[0]


async def delete_library_entry(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
) -> None:
    """Remove a library entry owned by user_id and increment users.data_version."""
    stmt = select(LibraryEntry).where(
        LibraryEntry.user_id == user_id,
        LibraryEntry.media_id == media_id,
    )
    entry = (await session.execute(stmt)).scalar_one_or_none()
    if entry is None:
        raise TrackingNotFoundError(f"Library entry for media {media_id} not found.")

    await session.delete(entry)
    await _increment_user_data_version(session, user_id)
    await session.flush()


async def list_library_entries(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    kind: Literal["movie", "tv", "anime"] | None = None,
    status: str | None = None,
    is_followed: bool | None = None,
    q: str | None = None,
    limit: int = 24,
    cursor: str | None = None,
) -> LibraryPageResponse:
    """Keyset-paginated library entries ordered by (updated_at DESC, id DESC)."""
    await reconcile_followed_completed_entries(session)
    stmt = (
        select(LibraryEntry)
        .join(Media, Media.id == LibraryEntry.media_id)
        .where(LibraryEntry.user_id == user_id)
    )
    if kind is not None:
        stmt = stmt.where(Media.kind == kind)
    if status is not None:
        stmt = stmt.where(LibraryEntry.status == status)
    if is_followed is not None:
        stmt = stmt.where(LibraryEntry.is_followed.is_(is_followed))
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = (
            stmt.outerjoin(Movie, Movie.media_id == Media.id)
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

    if cursor:
        raw_ts, raw_id = decode_tracking_cursor(cursor)
        if not isinstance(raw_ts, str):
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
    items = await _hydrate_library_entries(session, user_id, kept)
    return LibraryPageResponse(items=items, next_cursor=next_cursor)


# ---------------------------------------------------------------------------
# Watch Event Operations (Rewatches, Editable Dates, Auto-Library)
# ---------------------------------------------------------------------------
async def record_watch_event(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: WatchEventCreateRequest,
) -> WatchEventResponse:
    """Record a watch event, auto-create library entry if missing, and bump data_version."""
    now = datetime.now(UTC)
    media = await _resolve_and_ensure_stored(session, req.media_id)
    if await is_media_unreleased(session, media):
        raise InvalidPositionError("Cannot log watch events for an unreleased title.")

    validate_position(
        media.kind,
        req.season_number,
        req.episode_number,
        target_type="watch_event",
    )

    is_movie_watch = (media.kind == "movie") or (
        media.kind == "anime" and req.season_number is None and req.episode_number is None
    )
    entry = await _ensure_auto_library_entry(
        session, user_id, media, now, mark_completed=is_movie_watch
    )

    if req.unknown_date:
        watched_at: datetime | None = None
        max_play_stmt = select(func.coalesce(func.max(WatchEvent.play_index), 0)).where(
            WatchEvent.user_id == user_id,
            WatchEvent.media_id == media.id,
            WatchEvent.season_number.is_not_distinct_from(req.season_number),
            WatchEvent.episode_number.is_not_distinct_from(req.episode_number),
            WatchEvent.watched_at.is_(None),
            WatchEvent.source == "app",
        )
        max_play = int((await session.execute(max_play_stmt)).scalar_one() or 0)
        play_index = max_play + 1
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
    await session.flush()

    await _sync_completion_and_follow_after_watch(session, user_id, media, entry, now)
    await _increment_user_data_version(session, user_id)
    await session.flush()

    meta_map = await _fetch_media_metadata_map(session, [media.id])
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
            media = await _resolve_and_ensure_stored(session, item.media_id)
            if await is_media_unreleased(session, media):
                raise InvalidPositionError("Cannot log watch events for an unreleased title.")
            entry = await _ensure_auto_library_entry(session, user_id, media, now)
            touched_media[item.media_id] = (media, entry)
        else:
            media, entry = touched_media[item.media_id]

        effective_season = None if media.kind == "anime" else item.season_number
        validate_position(
            media.kind,
            effective_season,
            item.episode_number,
            target_type="watch_event",
        )

        event = WatchEvent(
            user_id=user_id,
            media_id=media.id,
            season_number=effective_season,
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
        await _increment_user_data_version(session, user_id)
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
    # else: both season_number and episode_number are None -> delete all watch events for media_id

    res = await session.execute(delete(WatchEvent).where(*conditions))
    removed = int(getattr(res, "rowcount", 0) or 0)

    if removed > 0:
        remaining = int(
            (
                await session.execute(
                    select(func.count(WatchEvent.id)).where(
                        WatchEvent.user_id == user_id,
                        WatchEvent.media_id == payload.media_id,
                    )
                )
            ).scalar_one()
            or 0
        )
        entry = (
            await session.execute(
                select(LibraryEntry).where(
                    LibraryEntry.user_id == user_id,
                    LibraryEntry.media_id == payload.media_id,
                )
            )
        ).scalar_one_or_none()

        if entry is not None:
            if remaining == 0:
                if not (entry.notes and entry.notes.strip()):
                    await session.delete(entry)
                else:
                    entry.status = "plan_to_watch"
                    entry.status_updated_at = datetime.now(UTC)
            elif entry.status == "completed":
                entry.status = "watching"
                entry.status_updated_at = datetime.now(UTC)

        await session.execute(
            update(User)
            .where(User.id == user_id)
            .values(data_version=User.data_version + 1)
        )
        await session.flush()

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
        if row:
            total_eps = int(row["episodes"]) if row["episodes"] else 0
            if row["status"] == "RELEASING" and row["next_airing_episode"]:
                aired_eps = max(0, int(row["next_airing_episode"]) - 1)
            else:
                aired_eps = total_eps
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

    # Mark library entry completed when all aired episodes are watched
    entry = (
        await session.execute(
            select(LibraryEntry).where(
                LibraryEntry.user_id == user_id,
                LibraryEntry.media_id == media_id,
            )
        )
    ).scalar_one_or_none()
    if entry is not None and entry.status != "completed":
        entry.status = "completed"
        entry.status_updated_at = datetime.now(UTC)
        await session.flush()

    return created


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
            SELECT
                ae.media_id,
                CASE
                    WHEN ae.status = 'RELEASING' AND ae.next_airing_episode IS NOT NULL
                        THEN GREATEST(0, ae.next_airing_episode - 1)
                    ELSE COALESCE(ae.episodes, 0)
                END AS aired_count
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
        """
    )

    tv_users = (await session.execute(tv_stmt, {"now": now, "today": today})).scalars().all()
    anime_users = (await session.execute(anime_stmt, {"now": now})).scalars().all()
    affected_users = set(tv_users) | set(anime_users)

    if affected_users:
        await session.execute(
            update(User)
            .where(User.id.in_(affected_users))
            .values(data_version=User.data_version + 1)
        )
        await session.flush()

    return len(tv_users) + len(anime_users)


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

    event.watched_at = req.watched_at
    await _increment_user_data_version(session, user_id)
    await session.flush()

    meta_map = await _fetch_media_metadata_map(session, [event.media_id])
    meta = meta_map.get(event.media_id, {})
    return WatchEventResponse(
        id=event.id,
        user_id=event.user_id,
        media_id=event.media_id,
        kind=meta.get("kind", "movie"),
        tmdb_id=meta.get("tmdb_id"),
        anilist_id=meta.get("anilist_id"),
        title=meta.get("title", "Untitled"),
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
    """Delete a watch event owned by user_id and bump users.data_version."""
    stmt = select(WatchEvent).where(
        WatchEvent.id == event_id,
        WatchEvent.user_id == user_id,
    )
    event = (await session.execute(stmt)).scalar_one_or_none()
    if event is None:
        raise TrackingNotFoundError(f"Watch event {event_id} not found.")

    await session.delete(event)
    await _increment_user_data_version(session, user_id)
    await session.flush()


async def list_watch_events(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    media_id: uuid.UUID | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> WatchEventsPageResponse:
    """Keyset-paginated watch history ordered by (watched_at DESC NULLS LAST, id DESC)."""
    stmt = select(WatchEvent).where(WatchEvent.user_id == user_id)
    if media_id is not None:
        stmt = stmt.where(WatchEvent.media_id == media_id)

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
    meta_map = await _fetch_media_metadata_map(session, [e.media_id for e in kept])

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


# ---------------------------------------------------------------------------
# Rating Operations (Title, TV Season, TV/Anime Episode)
# ---------------------------------------------------------------------------
async def upsert_rating(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: RatingUpsertRequest,
) -> RatingResponse:
    """Create or update a 1..10 rating, auto-create library entry, and bump data_version."""
    now = datetime.now(UTC)
    media = await _resolve_and_ensure_stored(session, req.media_id)

    validate_position(
        media.kind,
        req.season_number,
        req.episode_number,
        target_type="rating",
    )

    await _ensure_auto_library_entry(session, user_id, media, now)

    stmt = select(Rating).where(
        Rating.user_id == user_id,
        Rating.media_id == media.id,
        Rating.season_number.is_not_distinct_from(req.season_number),
        Rating.episode_number.is_not_distinct_from(req.episode_number),
    )
    existing = (await session.execute(stmt)).scalar_one_or_none()

    if existing is None:
        existing = Rating(
            user_id=user_id,
            media_id=media.id,
            season_number=req.season_number,
            episode_number=req.episode_number,
            rating=req.rating,
            rated_at=now,
            source="app",
            created_at=now,
            updated_at=now,
        )
        session.add(existing)
    else:
        existing.rating = req.rating
        existing.rated_at = now
        existing.updated_at = now

    await _increment_user_data_version(session, user_id)
    await session.flush()
    return RatingResponse.model_validate(existing)


async def delete_rating(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    *,
    season_number: int | None = None,
    episode_number: int | None = None,
) -> None:
    """Delete a rating at the specified position and increment users.data_version."""
    stmt = select(Rating).where(
        Rating.user_id == user_id,
        Rating.media_id == media_id,
        Rating.season_number.is_not_distinct_from(season_number),
        Rating.episode_number.is_not_distinct_from(episode_number),
    )
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing is None:
        raise TrackingNotFoundError("Rating not found.")

    await session.delete(existing)
    await _increment_user_data_version(session, user_id)
    await session.flush()


# ---------------------------------------------------------------------------
# Lists & Favourites Operations (Do NOT increment users.data_version — R39)
# ---------------------------------------------------------------------------
async def get_or_create_favourites_list(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> List:
    """Retrieve the user's built-in Favourites list."""
    stmt = select(List).where(List.user_id == user_id, List.kind == "favourites")
    fav = (await session.execute(stmt)).scalar_one_or_none()
    if fav is None:
        now = datetime.now(UTC)
        fav = List(
            user_id=user_id,
            name="Favourites",
            description="Built-in favourites list",
            kind="favourites",
            created_at=now,
            updated_at=now,
        )
        session.add(fav)
        await session.flush()
    return fav


async def list_user_lists(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> list[ListSummaryResponse]:
    """Return all lists for user_id (Favourites first, then custom lists by created_at ASC)."""
    await get_or_create_favourites_list(session, user_id)

    count_subq = (
        select(ListItem.list_id, func.count(ListItem.media_id).label("cnt"))
        .group_by(ListItem.list_id)
        .subquery()
    )
    stmt = (
        select(List, func.coalesce(count_subq.c.cnt, 0))
        .outerjoin(count_subq, count_subq.c.list_id == List.id)
        .where(List.user_id == user_id)
        .order_by((List.kind == "favourites").desc(), List.created_at.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        ListSummaryResponse(
            id=lst.id,
            user_id=lst.user_id,
            name=lst.name,
            description=lst.description,
            kind=lst.kind,
            item_count=int(cnt),
            created_at=lst.created_at,
            updated_at=lst.updated_at,
        )
        for lst, cnt in rows
    ]


async def create_custom_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: ListCreateRequest,
) -> ListSummaryResponse:
    """Create a custom list for user_id (does NOT increment users.data_version)."""
    now = datetime.now(UTC)
    lst = List(
        user_id=user_id,
        name=req.name.strip(),
        description=req.description,
        kind="custom",
        created_at=now,
        updated_at=now,
    )
    session.add(lst)
    await session.flush()
    return ListSummaryResponse(
        id=lst.id,
        user_id=lst.user_id,
        name=lst.name,
        description=lst.description,
        kind="custom",
        item_count=0,
        created_at=lst.created_at,
        updated_at=lst.updated_at,
    )


async def update_custom_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    req: ListUpdateRequest,
) -> ListSummaryResponse:
    """Update custom list name/description; built-in Favourites cannot be renamed (PRD T-8)."""
    stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")
    if lst.kind == "favourites":
        raise ImmutableListError("Built-in Favourites list cannot be renamed or modified.")

    if req.name is not None:
        lst.name = req.name.strip()
    if "description" in req.model_fields_set:
        lst.description = req.description
    lst.updated_at = datetime.now(UTC)
    await session.flush()

    cnt = int(
        (
            await session.execute(
                select(func.count(ListItem.media_id)).where(ListItem.list_id == lst.id)
            )
        ).scalar_one()
        or 0
    )
    return ListSummaryResponse(
        id=lst.id,
        user_id=lst.user_id,
        name=lst.name,
        description=lst.description,
        kind="custom",
        item_count=cnt,
        created_at=lst.created_at,
        updated_at=lst.updated_at,
    )


async def delete_custom_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
) -> None:
    """Delete a custom list; built-in Favourites cannot be deleted (PRD T-8)."""
    stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")
    if lst.kind == "favourites":
        raise ImmutableListError("Built-in Favourites list cannot be deleted.")

    await session.delete(lst)
    await session.flush()


async def add_item_to_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    req: ListItemAddRequest,
) -> ListItemResponse:
    """Add a media item to a list (idempotent) without incrementing users.data_version."""
    lst_stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(lst_stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")

    media = await _resolve_and_ensure_stored(session, req.media_id)

    item_stmt = select(ListItem).where(
        ListItem.list_id == list_id,
        ListItem.media_id == media.id,
    )
    item = (await session.execute(item_stmt)).scalar_one_or_none()
    if item is None:
        now = datetime.now(UTC)
        if req.position is not None:
            pos = req.position
        else:
            max_pos = (
                await session.execute(
                    select(func.coalesce(func.max(ListItem.position), 0)).where(
                        ListItem.list_id == list_id
                    )
                )
            ).scalar_one()
            pos = int(max_pos or 0) + 1

        item = ListItem(
            list_id=list_id,
            media_id=media.id,
            position=pos,
            added_at=now,
        )
        lst.updated_at = now
        session.add(item)
        await session.flush()

    meta_map = await _fetch_media_metadata_map(session, [media.id])
    meta = meta_map.get(media.id, {})
    return ListItemResponse(
        list_id=item.list_id,
        media_id=item.media_id,
        kind=media.kind,
        tmdb_id=media.tmdb_id,
        anilist_id=media.anilist_id,
        title=meta.get("title") or media.title or "Untitled",
        release_year=meta.get("release_year") or media.release_year,
        poster_path=meta.get("poster_path"),
        is_adult=bool(meta.get("is_adult", False)),
        position=item.position,
        added_at=item.added_at,
    )


async def remove_item_from_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    media_id: uuid.UUID,
) -> None:
    """Remove a media item from a user list without incrementing users.data_version."""
    lst_stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(lst_stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")

    res = await session.execute(
        delete(ListItem).where(
            ListItem.list_id == list_id,
            ListItem.media_id == media_id,
        )
    )
    if getattr(res, "rowcount", 0) == 0:
        raise TrackingNotFoundError(f"Media {media_id} not found in list {list_id}.")

    lst.updated_at = datetime.now(UTC)
    await session.flush()


async def reorder_list_items(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    req: ListReorderRequest,
) -> list[ListItemResponse]:
    """Update explicit item positions in a user list (PRD T-8)."""
    lst_stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    lst = (await session.execute(lst_stmt)).scalar_one_or_none()
    if lst is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")

    items_stmt = select(ListItem).where(ListItem.list_id == list_id)
    existing_items = {
        it.media_id: it for it in (await session.execute(items_stmt)).scalars().all()
    }

    pos = 1
    for mid in req.media_ids:
        if mid in existing_items:
            existing_items[mid].position = pos
            pos += 1

    for mid, it in existing_items.items():
        if mid not in req.media_ids:
            it.position = pos
            pos += 1

    lst.updated_at = datetime.now(UTC)
    await session.flush()
    page = await list_items_in_list(session, user_id, list_id, limit=100)
    return page.items


async def list_items_in_list(
    session: AsyncSession,
    user_id: uuid.UUID,
    list_id: uuid.UUID,
    *,
    limit: int = 24,
    cursor: str | None = None,
) -> ListItemsPageResponse:
    """Keyset-paginated items in a list ordered by (position ASC, media_id ASC)."""
    lst_stmt = select(List).where(List.id == list_id, List.user_id == user_id)
    if (await session.execute(lst_stmt)).scalar_one_or_none() is None:
        raise TrackingNotFoundError(f"List {list_id} not found.")

    stmt = select(ListItem).where(ListItem.list_id == list_id)
    if cursor:
        raw_pos, raw_id = decode_tracking_cursor(cursor)
        cursor_pos = int(raw_pos)
        cursor_mid = uuid.UUID(raw_id)
        stmt = stmt.where(
            or_(
                ListItem.position > cursor_pos,
                and_(ListItem.position == cursor_pos, ListItem.media_id > cursor_mid),
            )
        )

    stmt = stmt.order_by(ListItem.position.asc(), ListItem.media_id.asc()).limit(
        limit + 1
    )
    rows = list((await session.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    kept = rows[:limit]

    meta_map = await _fetch_media_metadata_map(session, [it.media_id for it in kept])
    items = [
        ListItemResponse(
            list_id=it.list_id,
            media_id=it.media_id,
            kind=meta_map.get(it.media_id, {}).get("kind", "movie"),
            tmdb_id=meta_map.get(it.media_id, {}).get("tmdb_id"),
            anilist_id=meta_map.get(it.media_id, {}).get("anilist_id"),
            title=meta_map.get(it.media_id, {}).get("title", "Untitled"),
            release_year=meta_map.get(it.media_id, {}).get("release_year"),
            poster_path=meta_map.get(it.media_id, {}).get("poster_path"),
            is_adult=bool(meta_map.get(it.media_id, {}).get("is_adult", False)),
            position=it.position,
            added_at=it.added_at,
        )
        for it in kept
    ]

    next_cursor = (
        encode_tracking_cursor(kept[-1].position, str(kept[-1].media_id))
        if has_more and kept
        else None
    )
    return ListItemsPageResponse(items=items, next_cursor=next_cursor)


# ---------------------------------------------------------------------------
# Aggregated Per-Title Tracking State
# ---------------------------------------------------------------------------
async def get_media_tracking_state(
    session: AsyncSession,
    user_id: uuid.UUID,
    media_id: uuid.UUID,
) -> MediaTrackingStateResponse:
    """Return full tracking state for a single media_id owned by user_id."""
    media = await get_media_by_id(session, media_id)
    if media is None:
        raise TrackingNotFoundError(f"Media {media_id} not found.")

    entry = (
        await session.execute(
            select(LibraryEntry).where(
                LibraryEntry.user_id == user_id,
                LibraryEntry.media_id == media_id,
            )
        )
    ).scalar_one_or_none()
    hydrated_entry = (
        (await _hydrate_library_entries(session, user_id, [entry]))[0]
        if entry is not None
        else None
    )

    ratings_rows = (
        await session.execute(
            select(Rating)
            .where(Rating.user_id == user_id, Rating.media_id == media_id)
            .order_by(
                Rating.season_number.asc().nulls_first(),
                Rating.episode_number.asc().nulls_first(),
            )
        )
    ).scalars().all()

    title_rating = next(
        (
            int(r.rating)
            for r in ratings_rows
            if r.season_number is None and r.episode_number is None
        ),
        None,
    )
    season_ratings = [
        RatingResponse.model_validate(r)
        for r in ratings_rows
        if r.season_number is not None and r.episode_number is None
    ]
    episode_ratings = [
        RatingResponse.model_validate(r)
        for r in ratings_rows
        if r.episode_number is not None
    ]

    events_page = await list_watch_events(
        session, user_id, media_id=media_id, limit=100
    )

    counts_stmt = (
        select(
            WatchEvent.season_number,
            WatchEvent.episode_number,
            func.count(WatchEvent.id),
        )
        .where(WatchEvent.user_id == user_id, WatchEvent.media_id == media_id)
        .group_by(WatchEvent.season_number, WatchEvent.episode_number)
    )
    watched_counts = [
        PositionWatchCount(
            season_number=s_num,
            episode_number=e_num,
            count=int(cnt),
        )
        for s_num, e_num, cnt in (await session.execute(counts_stmt)).all()
    ]

    list_rows = (
        await session.execute(
            select(ListItem.list_id, List.kind)
            .join(List, List.id == ListItem.list_id)
            .where(List.user_id == user_id, ListItem.media_id == media_id)
        )
    ).all()
    list_ids = [lid for lid, _ in list_rows]
    is_favourite = any(k == "favourites" for _, k in list_rows)

    return MediaTrackingStateResponse(
        media_id=media_id,
        library_entry=hydrated_entry,
        is_favourite=is_favourite,
        title_rating=title_rating,
        season_ratings=season_ratings,
        episode_ratings=episode_ratings,
        watch_events=events_page.items,
        watched_counts=watched_counts,
        list_ids=list_ids,
    )
