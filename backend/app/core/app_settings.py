"""Settings of the whole installation, as opposed to those of one user."""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, select, text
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
    #: Refresh AniList, AniBridge, MyAnimeList and IMDb every Sunday at 03:00
    weekly_refresh: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), nullable=False, default=False
    )


async def get_weekly_refresh(session: AsyncSession) -> bool:
    """Whether the weekly refresh is switched on."""
    return bool(await session.scalar(select(AppSettings.weekly_refresh)))


async def set_weekly_refresh(session: AsyncSession, enabled: bool) -> None:
    """Switch the weekly refresh on or off."""
    await session.execute(
        pg_insert(AppSettings)
        .values(id=True, weekly_refresh=enabled)
        .on_conflict_do_update(
            index_elements=[AppSettings.id], set_={"weekly_refresh": enabled}
        )
    )
