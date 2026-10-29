"""Aggregate media tracking state query."""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.service import get_media_by_id
from app.tracking.exceptions import TrackingNotFoundError
from app.tracking.library import hydrate_library_entries
from app.tracking.models import LibraryEntry, List, ListItem, Rating, WatchEvent
from app.tracking.schemas import (
    MediaTrackingStateResponse,
    PositionWatchCount,
    RatingResponse,
)
from app.tracking.watches import list_watch_events

logger = logging.getLogger(__name__)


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
        (await hydrate_library_entries(session, user_id, [entry]))[0]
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
