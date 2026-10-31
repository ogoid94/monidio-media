"""User domain service managing auto-provisioning and settings updates."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.users.exceptions import UserDisabledError, UserNotFoundError
from app.users.models import List, User, UserSettings
from app.users.schemas import UserPreferences, UserSettingsUpdate

logger = logging.getLogger(__name__)


async def get_user_by_id(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    load_settings: bool = True,
) -> User | None:
    """Retrieve user by primary key UUID."""
    stmt = select(User).where(User.id == user_id)
    if load_settings:
        stmt = stmt.options(selectinload(User.settings))
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_user_by_email(
    session: AsyncSession,
    email: str,
    *,
    load_settings: bool = True,
) -> User | None:
    """Retrieve user by case-insensitive email address."""
    stmt = select(User).where(User.email == email.strip().lower())
    if load_settings:
        stmt = stmt.options(selectinload(User.settings))
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_or_create_user(
    session: AsyncSession,
    *,
    email: str,
    cf_sub: str | None = None,
    display_name: str | None = None,
) -> User:
    """Retrieve an existing user by email or atomically provision on first request.

    - Normalizes email to lowercase.
    - If user exists: checks disabled state, updates cf_sub if changed, updates last_seen_at.
    - If user does not exist: atomically creates User, UserSettings, and
      built-in Favourites list in a single database transaction.
    - Handles concurrent insertion race conditions via IntegrityError rollback and recovery.
    """
    normalized_email = email.strip().lower()

    # 1. Query existing user
    stmt = (
        select(User)
        .options(selectinload(User.settings))
        .where(User.email == normalized_email)
    )
    result = await session.execute(stmt)
    user = result.scalar_one_or_none()

    if user is not None:
        if user.is_disabled:
            raise UserDisabledError(f"User account '{normalized_email}' is disabled.")

        now = datetime.now(UTC)
        modified = False
        if cf_sub and user.cf_sub != cf_sub:
            logger.info(
                "Updated cf_sub for %s from '%s' to '%s'",
                user.email,
                user.cf_sub,
                cf_sub,
            )
            user.cf_sub = cf_sub
            modified = True

        if user.last_seen_at is None or (now - user.last_seen_at) > timedelta(minutes=15):
            user.last_seen_at = now
            modified = True

        if modified:
            await session.commit()
            await session.refresh(user, attribute_names=["settings"])

        return user

    # 2. Cold-start auto-provisioning in a single atomic transaction
    try:
        new_user = User(
            email=normalized_email,
            cf_sub=cf_sub,
            display_name=display_name,
            is_disabled=False,
            created_at=datetime.now(UTC),
            last_seen_at=datetime.now(UTC),
        )
        session.add(new_user)
        await session.flush()  # Populates new_user.id for foreign keys

        new_settings = UserSettings(
            user_id=new_user.id,
            timezone="Europe/Zurich",
            show_adult=False,
            preferences=UserPreferences().model_dump(),
        )
        session.add(new_settings)

        favourites_list = List(
            user_id=new_user.id,
            name="Favourites",
            description="Built-in favourites list",
            kind="favourites",
        )
        session.add(favourites_list)

        await session.commit()
        await session.refresh(new_user, attribute_names=["settings"])
        logger.info(
            "Auto-provisioned new user '%s' with settings and built-in Favourites list",
            normalized_email,
        )
        return new_user

    except IntegrityError as exc:
        # Race condition recovery: concurrent insertion
        await session.rollback()
        stmt = (
            select(User)
            .options(selectinload(User.settings))
            .where(User.email == normalized_email)
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            if existing.is_disabled:
                raise UserDisabledError(f"User account '{normalized_email}' is disabled.") from exc
            return existing
        raise


async def update_user_settings(
    session: AsyncSession,
    *,
    user: User,
    update_data: UserSettingsUpdate,
) -> UserSettings:
    """Update settings for the specified user."""
    if user.settings is None:
        user_with_settings = await get_user_by_id(session, user.id, load_settings=True)
        if user_with_settings is None or user_with_settings.settings is None:
            raise UserNotFoundError(f"Settings not found for user {user.id}")
        settings = user_with_settings.settings
    else:
        settings = user.settings

    modified = False
    if update_data.timezone is not None:
        settings.timezone = update_data.timezone
        modified = True
    if update_data.show_adult is not None:
        settings.show_adult = update_data.show_adult
        modified = True
    if update_data.preferences is not None:
        settings.preferences = (
            update_data.preferences.model_dump()
            if hasattr(update_data.preferences, "model_dump")
            else dict(update_data.preferences)
        )
        modified = True

    if modified:
        await session.commit()
        await session.refresh(settings)

    return settings


async def get_user_favourites_list(
    session: AsyncSession,
    user_id: uuid.UUID,
) -> List | None:
    """Retrieve the built-in Favourites list for the specified user."""
    stmt = select(List).where(
        List.user_id == user_id,
        List.kind == "favourites",
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def delete_current_user_data(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Delete all user tracking, ratings, watch history, custom lists, and imports."""
    await session.execute(text("DELETE FROM watch_events WHERE user_id = :uid"), {"uid": user_id})
    await session.execute(text("DELETE FROM ratings WHERE user_id = :uid"), {"uid": user_id})
    await session.execute(
        text("DELETE FROM library_entries WHERE user_id = :uid"),
        {"uid": user_id},
    )
    await session.execute(
        text(
            "DELETE FROM list_items WHERE list_id IN (SELECT id FROM lists WHERE user_id = :uid)"
        ),
        {"uid": user_id},
    )
    await session.execute(
        text("DELETE FROM lists WHERE user_id = :uid AND kind = 'custom'"),
        {"uid": user_id},
    )
    await session.execute(text("DELETE FROM import_runs WHERE user_id = :uid"), {"uid": user_id})
    await session.execute(
        text("DELETE FROM user_source_sync WHERE user_id = :uid"),
        {"uid": user_id},
    )
    await session.commit()
