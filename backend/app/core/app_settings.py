"""Settings of the whole installation, as opposed to those of one user."""

from __future__ import annotations

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class AppSettings(Base):
    """The one row of settings; without it every setting has its default."""

    __tablename__ = "app_settings"
    __table_args__ = (CheckConstraint("id", name="ck_app_settings_one_row"),)

    id: Mapped[bool] = mapped_column(
        Boolean, primary_key=True, server_default=text("true"), default=True
    )
    #: Refresh AniList, AniBridge, MyAnimeList and IMDb every Sunday at 03:00, in the time zone of
    #: the admin who switched it on
    weekly_refresh: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False, default=False
    )
    weekly_refresh_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


async def get_weekly_refresh(session: AsyncSession) -> tuple[bool, str | None]:
    """Whether the weekly refresh is on, and the time zone of the admin who switched it on."""
    row = (
        await session.execute(
            text(
                "SELECT a.weekly_refresh, s.timezone FROM app_settings a "
                "LEFT JOIN user_settings s ON s.user_id = a.weekly_refresh_by"
            )
        )
    ).first()
    return (bool(row[0]), row[1]) if row else (False, None)


async def set_weekly_refresh(
    session: AsyncSession, enabled: bool, *, admin_id: uuid.UUID
) -> None:
    """Switch the weekly refresh on or off; 03:00 is then in the time zone of this admin."""
    values = {"weekly_refresh": enabled, "weekly_refresh_by": admin_id}
    await session.execute(
        pg_insert(AppSettings)
        .values(id=True, **values)
        .on_conflict_do_update(index_elements=[AppSettings.id], set_=values)
    )
