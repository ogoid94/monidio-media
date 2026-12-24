"""FastAPI dependencies of the tracking endpoints."""

from __future__ import annotations

from fastapi import Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.users.dependencies import get_current_user
from app.users.models import User


async def get_change_session(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AsyncSession:
    """Return a session for changing tracking data; a user's changes run one after the other.

    Without the lock (held until commit or rollback) identical requests at the same time, such
    as a double tap, would fail on a unique key or could log one finish twice.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('tracking'), hashtext(:user_id))"),
        {"user_id": str(current_user.id)},
    )
    return session
