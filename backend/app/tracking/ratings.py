"""Tracking rating operations for titles, TV seasons, and TV/Anime episodes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.tracking.episodes import (
    is_media_unreleased,
    resolve_and_ensure_stored,
    validate_position,
)
from app.tracking.exceptions import InvalidPositionError, TrackingNotFoundError
from app.tracking.library import ensure_auto_library_entry
from app.tracking.models import Rating
from app.tracking.schemas import RatingResponse, RatingUpsertRequest


async def upsert_rating(
    session: AsyncSession,
    user_id: uuid.UUID,
    req: RatingUpsertRequest,
) -> RatingResponse:
    """Create or update a 1..10 rating and auto-create library entry."""
    now = datetime.now(UTC)
    media = await resolve_and_ensure_stored(session, req.media_id)
    if await is_media_unreleased(session, media):
        raise InvalidPositionError("Cannot rate an unreleased title.")

    validate_position(
        media.kind,
        req.season_number,
        req.episode_number,
        target_type="rating",
    )

    await ensure_auto_library_entry(session, user_id, media, now)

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
    """Delete a rating at the specified position."""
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
    await session.flush()
