"""FastAPI dependencies bridging authentication claims to user domain entities."""

from __future__ import annotations

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthClaims, get_auth_claims
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.users.exceptions import UserDisabledError
from app.users.models import User
from app.users.service import get_or_create_user


async def get_current_user(
    claims: AuthClaims = Depends(get_auth_claims),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    """Resolve and return the domain User corresponding to verified authentication claims.

    Auto-provisions the user record, settings, and built-in Favourites list on first request.
    Rejects disabled accounts with HTTP 403 Forbidden.
    """
    try:
        return await get_or_create_user(
            session,
            email=claims.email,
            cf_sub=claims.sub,
        )
    except UserDisabledError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled.",
        ) from exc


async def get_current_admin(
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> User:
    """Authorize administrative access strictly derived from ADMIN_EMAILS environment variable."""
    if not settings.is_admin(current_user.email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required.",
        )
    return current_user


# Alias for alternative naming convention
get_current_admin_user = get_current_admin
