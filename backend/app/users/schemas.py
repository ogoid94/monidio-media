"""Pydantic request and response schemas for user profiles and preferences."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class SectionPreferences(BaseModel):
    """Preferences for movies or TV shows (genres, score filters)."""

    model_config = ConfigDict(extra="ignore")

    liked_genres: list[str] = Field(default_factory=list)
    excluded_genres: list[str] = Field(default_factory=list)
    min_score: float | None = Field(default=None, ge=0.0, le=10.0)
    year_from: int | None = Field(default=None, ge=1900, le=2100)
    year_to: int | None = Field(default=None, ge=1900, le=2100)


class AnimePreferences(BaseModel):
    """Preferences for anime catalog filtering and recommendations."""

    model_config = ConfigDict(extra="ignore")

    liked_genres: list[str] = Field(default_factory=list)
    excluded_genres: list[str] = Field(default_factory=list)
    excluded_tags: list[str] = Field(default_factory=list)
    excluded_formats: list[str] = Field(default_factory=list)
    min_score: float | None = Field(default=None, ge=0.0, le=10.0)
    year_from: int | None = Field(default=None, ge=1900, le=2100)
    year_to: int | None = Field(default=None, ge=1900, le=2100)
    hide_unmapped_anime: bool = False


class UserPreferences(BaseModel):
    """Structured preferences document stored in user_settings.preferences JSONB."""

    model_config = ConfigDict(extra="allow")

    hide_unmapped_anime: bool = False
    anime: AnimePreferences = Field(default_factory=AnimePreferences)
    movie: SectionPreferences = Field(default_factory=SectionPreferences)
    tv: SectionPreferences = Field(default_factory=SectionPreferences)


class UserSettingsResponse(BaseModel):
    """Serialized representation of user settings and preferences."""

    model_config = ConfigDict(from_attributes=True)

    timezone: str = "Europe/Zurich"
    theme: str = "system"
    default_page: str = "/anime"
    show_adult: bool = False
    preferences: dict[str, Any] = Field(default_factory=dict)


class UserSettingsUpdate(BaseModel):
    """Payload for PATCH /api/v1/me/settings."""

    model_config = ConfigDict(extra="forbid")

    timezone: str | None = None
    theme: Literal["system", "dark", "light"] | None = None
    default_page: str | None = None
    show_adult: bool | None = None
    preferences: dict[str, Any] | None = None


class UserResponse(BaseModel):
    """Serialized representation of current authenticated user profile."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    cf_sub: str | None = None
    display_name: str | None = None
    is_disabled: bool = False
    is_admin: bool = False
    logout_url: str = "/cdn-cgi/access/logout"
    data_version: int = 1
    created_at: datetime
    last_seen_at: datetime | None = None
    settings: UserSettingsResponse

    @classmethod
    def from_user(
        cls,
        user: Any,
        is_admin: bool,
        logout_url: str = "/cdn-cgi/access/logout",
    ) -> UserResponse:
        """Construct UserResponse from domain User model and dynamic is_admin flag."""
        settings_obj = getattr(user, "settings", None)
        settings_resp = (
            UserSettingsResponse.model_validate(settings_obj)
            if settings_obj is not None
            else UserSettingsResponse()
        )
        created_at = getattr(user, "created_at", None)
        if created_at is None:
            raise ValueError(
                f"User {getattr(user, 'id', None)} is missing required created_at timestamp."
            )
        return cls(
            id=user.id,
            email=user.email,
            cf_sub=user.cf_sub,
            display_name=user.display_name,
            is_disabled=user.is_disabled,
            is_admin=is_admin,
            logout_url=logout_url or "/cdn-cgi/access/logout",
            data_version=user.data_version,
            created_at=created_at,
            last_seen_at=user.last_seen_at,
            settings=settings_resp,
        )

    @classmethod
    def from_domain(cls, user: Any, is_admin: bool) -> UserResponse:
        """Alias for from_user."""
        return cls.from_user(user, is_admin=is_admin)
