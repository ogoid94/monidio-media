"""User profile and settings API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.users.dependencies import get_current_user
from app.users.models import User
from app.users.schemas import UserResponse, UserSettingsResponse, UserSettingsUpdate
from app.users.service import delete_current_user_data, update_user_settings

router = APIRouter(prefix="/me", tags=["me"])


@router.get("", response_model=UserResponse)
@router.get("/", response_model=UserResponse, include_in_schema=False)
async def get_my_profile(
    current_user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    """Return the profile and settings of the currently authenticated user."""
    is_admin = settings.is_admin(current_user.email)
    return UserResponse.from_user(
        current_user,
        is_admin=is_admin,
        logout_url=settings.cf_access_logout_url or "/cdn-cgi/access/logout",
    )


@router.patch("/settings", response_model=UserSettingsResponse)
@router.patch("/settings/", response_model=UserSettingsResponse, include_in_schema=False)
async def update_my_settings(
    payload: UserSettingsUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserSettingsResponse:
    """Update settings for the currently authenticated user."""
    updated_settings = await update_user_settings(
        session,
        user=current_user,
        update_data=payload,
    )
    return UserSettingsResponse.model_validate(updated_settings)


@router.delete("/data", status_code=status.HTTP_204_NO_CONTENT)
@router.delete("/data/", status_code=status.HTTP_204_NO_CONTENT, include_in_schema=False)
async def delete_my_data(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Delete all tracking, rating, watch event, and import data for the current user."""
    await delete_current_user_data(session, current_user.id)
