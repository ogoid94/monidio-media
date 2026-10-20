"""FastAPI router for user statistics and yearly recap (M8, PRD §9)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.stats.schemas import StatsResponse
from app.stats.service import get_user_stats
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("", response_model=StatsResponse)
async def get_stats(
    year: int | None = Query(
        default=None,
        ge=1970,
        le=2100,
        description="Calendar year for the Yearly Recap section (defaults to latest active year).",
    ),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> StatsResponse:
    """Return personal watch statistics, provider comparisons, streaks, and yearly recap."""
    user_tz = (
        current_user.settings.timezone
        if getattr(current_user, "settings", None) is not None
        else None
    )
    return await get_user_stats(
        session,
        current_user.id,
        recap_year=year,
        user_timezone=user_tz,
    )
