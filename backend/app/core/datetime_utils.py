"""Shared timezone resolution, UTC normalization, and canonical anime season helpers."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "Europe/Zurich"
ANIME_SEASONS: tuple[str, ...] = ("WINTER", "SPRING", "SUMMER", "FALL")


def resolve_user_tz(tz_name: str | None) -> tuple[ZoneInfo, str]:
    """Return a valid (ZoneInfo, canonical_name), falling back to Europe/Zurich."""
    cleaned = (tz_name or "").strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(cleaned), cleaned
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        return ZoneInfo(DEFAULT_TIMEZONE), DEFAULT_TIMEZONE


def ensure_utc(dt: datetime | None) -> datetime | None:
    """Normalize a datetime to timezone-aware UTC (naive datetimes assumed UTC)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def current_anime_season(today: date | datetime | None = None) -> tuple[str, int]:
    """Return canonical (season_uppercase, season_year) for a date/datetime or current UTC time."""
    if today is None:
        target = datetime.now(UTC).date()
    elif isinstance(today, datetime):
        utc_dt = ensure_utc(today)
        assert utc_dt is not None
        target = utc_dt.date()
    else:
        target = today

    month = target.month
    if month in (1, 2, 3):
        return "WINTER", target.year
    if month in (4, 5, 6):
        return "SPRING", target.year
    if month in (7, 8, 9):
        return "SUMMER", target.year
    return "FALL", target.year
