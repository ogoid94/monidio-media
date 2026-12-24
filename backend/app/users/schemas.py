"""Pydantic request and response schemas for user profiles and preferences."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.catalog.kinds import ALL_KINDS, MediaKind

DEFAULT_WATCH_REGION = "CH"


class UserPreferences(BaseModel):
    """Structured preferences document stored in user_settings.preferences JSONB."""

    model_config = ConfigDict(extra="ignore")

    hide_unmapped_anime: bool = False
    show_mdblist_ratings: bool = True
    watch_region: str = DEFAULT_WATCH_REGION
    #: Sections left out of the navigation and search (S-15)
    hidden_sections: list[MediaKind] = Field(default_factory=list)

    @field_validator("hidden_sections", mode="before")
    @classmethod
    def _known_sections(cls, value: Any) -> list[Any]:
        return [kind for kind in value if kind in ALL_KINDS] if isinstance(value, list) else []

    @field_validator("watch_region", mode="before")
    @classmethod
    def _valid_region(cls, value: Any) -> str:
        code = value.strip().upper() if isinstance(value, str) else ""
        is_valid = len(code) == 2 and code.isascii() and code.isalpha()
        return code if is_valid else DEFAULT_WATCH_REGION

    @model_validator(mode="before")
    @classmethod
    def _extract_legacy(cls, data: Any) -> Any:
        if isinstance(data, dict):
            normalized = dict(data)
            hide_unmapped = normalized.get("hide_unmapped_anime")
            if hide_unmapped is None and isinstance(normalized.get("anime"), dict):
                hide_unmapped = normalized["anime"].get("hide_unmapped_anime")
            if hide_unmapped is not None:
                normalized["hide_unmapped_anime"] = bool(hide_unmapped)
            return normalized
        return data


class UserSettingsResponse(BaseModel):
    """Serialized representation of user settings and preferences."""

    model_config = ConfigDict(from_attributes=True)

    timezone: str = "Europe/Zurich"
    show_adult: bool = False
    preferences: dict[str, Any] = Field(default_factory=dict)


class UserSettingsUpdate(BaseModel):
    """Payload for PATCH /api/v1/me/settings."""

    model_config = ConfigDict(extra="forbid")

    timezone: str | None = None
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
            created_at=created_at,
            last_seen_at=user.last_seen_at,
            settings=settings_resp,
        )
