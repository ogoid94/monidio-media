"""FastAPI router for the release calendar (M7, PRD §8)."""

from __future__ import annotations

import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.calendar.schemas import CalendarResponse, CalendarViewLiteral
from app.calendar.service import get_user_calendar
from app.core.db import get_db_session
from app.screen.client import get_tmdb_client
from app.users.dependencies import get_current_user
from app.users.models import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/calendar", tags=["calendar"])


@router.get("", response_model=CalendarResponse)
async def get_calendar(
    view: CalendarViewLiteral = Query(default="month"),
    reference_date: date | None = Query(
        default=None,
        alias="date",
        description="Reference date (YYYY-MM-DD) in the user's timezone.",
    ),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CalendarResponse:
    """Return upcoming episodes and releases for followed titles in the user's timezone."""
    user_tz = (
        current_user.settings.timezone
        if getattr(current_user, "settings", None) is not None
        else None
    )
    try:
        return await get_user_calendar(
            session,
            current_user.id,
            view=view,
            reference_date=reference_date,
            start_date=start_date,
            end_date=end_date,
            user_timezone=user_tz,
            tmdb_client=get_tmdb_client(),
        )
    except (ValueError, OverflowError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception(
            "Failed to load user calendar for user_id=%s: %s",
            getattr(current_user, "id", None),
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate calendar view.",
        ) from exc

