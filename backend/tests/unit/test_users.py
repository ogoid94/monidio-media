"""Unit tests for user auto-provisioning, settings management, and /api/v1/me endpoints."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError

from app.core.auth import AuthClaims, get_auth_claims
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.main import app, lifespan, perform_health_check
from app.users.dependencies import get_current_admin, get_current_user
from app.users.exceptions import UserDisabledError
from app.users.models import List, User, UserSettings
from app.users.schemas import (
    UserPreferences,
    UserSettingsUpdate,
)
from app.users.service import (
    bump_user_data_version,
    get_or_create_user,
    get_user_favourites_list,
    update_user_settings,
)


class InMemoryResult:
    """Mock synchronous Result object returned by AsyncSession.execute."""

    def __init__(self, value: Any = None) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value

    def scalar_one(self) -> Any:
        if self._value is None:
            raise ValueError("No rows found")
        return self._value

    def scalars(self) -> InMemoryResult:
        return self


class InMemorySession:
    """AsyncSession double providing in-memory persistence and transaction semantics."""

    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.users_by_email: dict[str, User] = {}
        self.settings: dict[uuid.UUID, UserSettings] = {}
        self.lists: list[List] = []
        self._pending_add: list[Any] = []
        self.simulate_race_condition: bool = False
        self.preexisting_race_user: User | None = None
        self.committed: bool = False
        self.rolled_back: bool = False

    def add(self, obj: Any) -> None:
        self._pending_add.append(obj)

    async def flush(self) -> None:
        if self.simulate_race_condition:
            self.simulate_race_condition = False
            if self.preexisting_race_user is not None:
                u = self.preexisting_race_user
                self.users[u.id] = u
                self.users_by_email[u.email] = u
                s = UserSettings(user_id=u.id)
                self.settings[u.id] = s
                u.settings = s
            raise IntegrityError(
                "duplicate key value violates unique constraint uq_users_email", {}, None
            )

        items = list(self._pending_add)
        self._pending_add.clear()
        for obj in items:
            if isinstance(obj, User):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                if obj.email in self.users_by_email:
                    raise IntegrityError(
                        "duplicate key value violates unique constraint uq_users_email", {}, None
                    )
                self.users[obj.id] = obj
                self.users_by_email[obj.email] = obj
            elif isinstance(obj, UserSettings):
                self.settings[obj.user_id] = obj
                user = self.users.get(obj.user_id)
                if user is not None:
                    user.settings = obj
            elif isinstance(obj, List):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.lists.append(obj)
                user = self.users.get(obj.user_id)
                if user is not None:
                    if getattr(user, "lists", None) is None:
                        user.lists = []
                    user.lists.append(obj)

    async def commit(self) -> None:
        await self.flush()
        self.committed = True

    async def rollback(self) -> None:
        self._pending_add.clear()
        self.rolled_back = True

    async def refresh(self, obj: Any, attribute_names: list[str] | None = None) -> None:
        if isinstance(obj, User):
            if obj.id in self.settings:
                obj.settings = self.settings[obj.id]
        elif isinstance(obj, UserSettings):
            pass

    async def execute(self, stmt: Any) -> InMemoryResult:
        compiled = stmt.compile()
        params = compiled.params

        stmt_str = str(stmt).lower()
        if "update users" in stmt_str:
            target_id = params.get("id_1")
            for u in self.users.values():
                if target_id is None or u.id == target_id:
                    u.data_version += 1
                    return InMemoryResult(u.data_version)

        # 1. Query by email
        email_key = next((k for k in params if "email" in k), None)
        if email_key:
            user = self.users_by_email.get(params[email_key])
            if user is not None and user.id in self.settings:
                user.settings = self.settings[user.id]
            return InMemoryResult(user)

        # 2. Query by id
        id_key = next((k for k in params if "id" in k and "user_id" not in k), None)
        if id_key and params[id_key] in self.users:
            user = self.users.get(params[id_key])
            if user is not None and user.id in self.settings:
                user.settings = self.settings[user.id]
            return InMemoryResult(user)

        # 3. Query lists
        if "lists" in stmt_str:
            target_user_id = params.get("user_id_1")
            kind_val = params.get("kind_1")
            for item in self.lists:
                if (target_user_id is None or item.user_id == target_user_id) and (
                    kind_val is None or item.kind == kind_val
                ):
                    return InMemoryResult(item)
            return InMemoryResult(None)

        return InMemoryResult(None)


@pytest.fixture
def mock_session() -> InMemorySession:
    """Fixture providing an isolated in-memory session."""
    return InMemorySession()


@pytest.fixture
def test_settings() -> Settings:
    """Application settings for user tests."""
    return Settings(
        env="development",
        admin_emails=["admin@example.com", "superuser@example.com"],
    )


# ---------------------------------------------------------------------------
# User Auto-Provisioning & Service Tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_auto_provisioning_cold_start(mock_session: InMemorySession) -> None:
    """First login creates User, default UserSettings, and built-in Favourites list atomically."""
    user = await get_or_create_user(
        mock_session,
        email="alice@example.com",
        cf_sub="alice-sub-001",
        display_name="Alice",
    )

    assert user is not None
    assert user.id is not None
    assert user.email == "alice@example.com"
    assert user.cf_sub == "alice-sub-001"
    assert user.display_name == "Alice"
    assert user.is_disabled is False
    assert user.data_version == 1
    assert user.settings is not None
    assert user.settings.timezone == "Europe/Zurich"
    assert user.settings.theme == "system"
    assert user.settings.default_page == "/anime"
    assert user.settings.show_adult is False
    assert user.settings.preferences == UserPreferences().model_dump()

    # Verify built-in favourites list created
    fav = await get_user_favourites_list(mock_session, user.id)
    assert fav is not None
    assert fav.name == "Favourites"
    assert fav.kind == "favourites"


@pytest.mark.asyncio
async def test_case_insensitive_email_identity(mock_session: InMemorySession) -> None:
    """Case-differing logins resolve to the same canonical lowercase user record."""
    user1 = await get_or_create_user(
        mock_session,
        email="Alice@Example.COM",
        cf_sub="sub-001",
    )
    user2 = await get_or_create_user(
        mock_session,
        email="alice@example.com",
        cf_sub="sub-001",
    )

    assert user1.id == user2.id
    assert user2.email == "alice@example.com"
    assert len(mock_session.users) == 1


@pytest.mark.asyncio
async def test_cf_sub_rotation_updates_user(mock_session: InMemorySession) -> None:
    """If cf_sub changes on subsequent login, user.cf_sub is updated."""
    user = await get_or_create_user(
        mock_session,
        email="bob@example.com",
        cf_sub="old-sub",
    )
    assert user.cf_sub == "old-sub"

    updated_user = await get_or_create_user(
        mock_session,
        email="bob@example.com",
        cf_sub="new-rotated-sub",
    )
    assert updated_user.id == user.id
    assert updated_user.cf_sub == "new-rotated-sub"


@pytest.mark.asyncio
async def test_disabled_user_raises_exception(mock_session: InMemorySession) -> None:
    """Disabled accounts raise UserDisabledError."""
    user = await get_or_create_user(
        mock_session,
        email="disabled@example.com",
        cf_sub="sub-disabled",
    )
    user.is_disabled = True

    with pytest.raises(UserDisabledError, match="disabled"):
        await get_or_create_user(
            mock_session,
            email="disabled@example.com",
            cf_sub="sub-disabled",
        )


@pytest.mark.asyncio
async def test_auto_provisioning_concurrent_race_recovery(mock_session: InMemorySession) -> None:
    """Simulated concurrent creation race recovers via IntegrityError rollback and query."""
    preexisting = User(
        id=uuid.uuid4(),
        email="race@example.com",
        cf_sub="race-sub",
        is_disabled=False,
        data_version=1,
    )
    mock_session.preexisting_race_user = preexisting
    mock_session.simulate_race_condition = True

    recovered_user = await get_or_create_user(
        mock_session,
        email="race@example.com",
        cf_sub="race-sub",
    )
    assert recovered_user.id == preexisting.id
    assert mock_session.rolled_back is True


# ---------------------------------------------------------------------------
# Settings & Data Versioning Tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_update_user_settings_increments_data_version(mock_session: InMemorySession) -> None:
    """Updating user settings increments users.data_version in the same transaction."""
    user = await get_or_create_user(
        mock_session,
        email="carol@example.com",
        cf_sub="carol-sub",
    )
    assert user.data_version == 1

    updated = await update_user_settings(
        mock_session,
        user=user,
        update_data=UserSettingsUpdate(
            theme="dark",
            default_page="/movies",
            show_adult=True,
            timezone="America/New_York",
            preferences={"anime": {"liked_genres": ["Action"]}},
        ),
    )

    assert updated.theme == "dark"
    assert updated.default_page == "/movies"
    assert updated.show_adult is True
    assert updated.timezone == "America/New_York"
    assert updated.preferences["anime"]["liked_genres"] == ["Action"]
    assert user.data_version == 2


@pytest.mark.asyncio
async def test_atomic_bump_user_data_version(mock_session: InMemorySession) -> None:
    """bump_user_data_version increments data_version."""
    user = await get_or_create_user(
        mock_session,
        email="dave@example.com",
        cf_sub="dave-sub",
    )
    assert user.data_version == 1

    new_version = await bump_user_data_version(mock_session, user.id)
    assert new_version == 2
    assert user.data_version == 2


# ---------------------------------------------------------------------------
# Dependencies & Authorization Tests
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_current_user_dependency(mock_session: InMemorySession) -> None:
    """get_current_user resolves User from AuthClaims."""
    claims = AuthClaims(email="eva@example.com", sub="eva-sub")
    user = await get_current_user(claims=claims, session=mock_session)
    assert user.email == "eva@example.com"
    assert user.cf_sub == "eva-sub"


@pytest.mark.asyncio
async def test_get_current_user_disabled_returns_403(mock_session: InMemorySession) -> None:
    """get_current_user converts UserDisabledError to HTTP 403 Forbidden."""
    user = await get_or_create_user(
        mock_session,
        email="banned@example.com",
        cf_sub="banned-sub",
    )
    user.is_disabled = True

    claims = AuthClaims(email="banned@example.com", sub="banned-sub")
    with pytest.raises(HTTPException) as exc_info:
        await get_current_user(claims=claims, session=mock_session)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert "disabled" in exc_info.value.detail.lower()


@pytest.mark.asyncio
async def test_get_current_admin_authorization(
    mock_session: InMemorySession,
    test_settings: Settings,
) -> None:
    """get_current_admin grants access to admin_emails and denies non-admins with 403."""
    admin_user = await get_or_create_user(
        mock_session,
        email="admin@example.com",
        cf_sub="admin-sub",
    )
    normal_user = await get_or_create_user(
        mock_session,
        email="normal@example.com",
        cf_sub="normal-sub",
    )

    # Admin passes
    auth_admin = await get_current_admin(current_user=admin_user, settings=test_settings)
    assert auth_admin.email == "admin@example.com"

    # Non-admin raises 403
    with pytest.raises(HTTPException) as exc_info:
        await get_current_admin(current_user=normal_user, settings=test_settings)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert "Admin access required" in exc_info.value.detail


# ---------------------------------------------------------------------------
# API Endpoints Integration Tests (/api/v1/me and /healthz)
# ---------------------------------------------------------------------------
@pytest.fixture
async def api_client(
    mock_session: InMemorySession,
    test_settings: Settings,
) -> AsyncGenerator[httpx.AsyncClient, None]:
    """Test client configured with dependency overrides for fast in-process endpoint testing."""

    async def override_get_db_session() -> AsyncGenerator[Any, None]:
        yield mock_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_settings] = lambda: test_settings

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_healthz_endpoint(api_client: httpx.AsyncClient) -> None:
    """GET /healthz returns 200 OK with connected database and migration head status."""
    with patch(
        "app.main.perform_health_check",
        new_callable=AsyncMock,
        return_value=(
            status.HTTP_200_OK,
            {"status": "ok", "database": "connected", "migration": "head"},
        ),
    ):
        res = await api_client.get("/healthz")
        assert res.status_code == status.HTTP_200_OK
        data = res.json()
        assert data["status"] == "ok"
        assert data["database"] == "connected"
        assert data["migration"] == "head"


@pytest.mark.asyncio
async def test_healthz_endpoint_database_disconnected(
    api_client: httpx.AsyncClient,
) -> None:
    """GET /healthz returns 503 Service Unavailable when database connection fails."""
    with patch(
        "app.main.perform_health_check",
        new_callable=AsyncMock,
        return_value=(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"status": "unhealthy", "database": "disconnected", "migration": "unknown"},
        ),
    ):
        res = await api_client.get("/healthz")
        assert res.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        data = res.json()
        assert data["status"] == "unhealthy"
        assert data["database"] == "disconnected"
        assert data["migration"] == "unknown"


@pytest.mark.asyncio
async def test_healthz_endpoint_migration_mismatched(
    api_client: httpx.AsyncClient,
) -> None:
    """GET /healthz returns 503 Service Unavailable when schema migration is mismatched."""
    with patch(
        "app.main.perform_health_check",
        new_callable=AsyncMock,
        return_value=(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"status": "unhealthy", "database": "connected", "migration": "mismatched"},
        ),
    ):
        res = await api_client.get("/healthz")
        assert res.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        data = res.json()
        assert data["status"] == "unhealthy"
        assert data["database"] == "connected"
        assert data["migration"] == "mismatched"


@pytest.mark.asyncio
async def test_perform_health_check_unit_logic() -> None:
    """Directly test perform_health_check logic for connected, disconnected,
    and mismatched states.
    """
    mock_engine = MagicMock()

    # 1. Connected & at head -> 200 OK
    mock_conn = AsyncMock()
    mock_engine.connect.return_value.__aenter__.return_value = mock_conn
    with patch("app.main.check_db_revision", new_callable=AsyncMock) as mock_rev:
        mock_rev.return_value = (True, "At head")
        code, body = await perform_health_check(mock_engine)
        assert code == 200
        assert body == {"status": "ok", "database": "connected", "migration": "head"}

    # 2. Connection failure -> 503 disconnected
    mock_engine.connect.side_effect = Exception("DB connection timeout")
    code, body = await perform_health_check(mock_engine)
    assert code == 503
    assert body == {"status": "unhealthy", "database": "disconnected", "migration": "unknown"}

    # 3. Connection succeeds, but migration mismatched -> 503 mismatched
    mock_engine.connect.side_effect = None
    mock_engine.connect.return_value.__aenter__.return_value = mock_conn
    with patch("app.main.check_db_revision", new_callable=AsyncMock) as mock_rev:
        mock_rev.return_value = (False, "Schema mismatch")
        code, body = await perform_health_check(mock_engine)
        assert code == 503
        assert body == {"status": "unhealthy", "database": "connected", "migration": "mismatched"}


@pytest.mark.asyncio
async def test_api_get_my_profile_normal_user(
    api_client: httpx.AsyncClient,
    mock_session: InMemorySession,
) -> None:
    """GET /api/v1/me returns user profile with is_admin=False for non-admin."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="standard@example.com", sub="std-sub"
    )

    res = await api_client.get("/api/v1/me")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()
    assert data["email"] == "standard@example.com"
    assert data["cf_sub"] == "std-sub"
    assert data["is_admin"] is False
    assert data["data_version"] == 1
    assert data["settings"]["timezone"] == "Europe/Zurich"
    assert data["settings"]["theme"] == "system"


@pytest.mark.asyncio
async def test_api_get_my_profile_admin_user(
    api_client: httpx.AsyncClient,
    mock_session: InMemorySession,
) -> None:
    """GET /api/v1/me returns user profile with is_admin=True for admin."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="admin@example.com", sub="admin-sub"
    )

    res = await api_client.get("/api/v1/me")
    assert res.status_code == status.HTTP_200_OK
    data = res.json()
    assert data["email"] == "admin@example.com"
    assert data["is_admin"] is True


@pytest.mark.asyncio
async def test_api_patch_my_settings(
    api_client: httpx.AsyncClient,
    mock_session: InMemorySession,
) -> None:
    """PATCH /api/v1/me/settings updates settings and increments data_version."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="editor@example.com", sub="editor-sub"
    )

    # 1. First get profile to ensure created
    get_res = await api_client.get("/api/v1/me")
    assert get_res.status_code == status.HTTP_200_OK
    assert get_res.json()["data_version"] == 1

    # 2. Patch settings
    patch_res = await api_client.patch(
        "/api/v1/me/settings",
        json={"theme": "dark", "default_page": "/movies", "show_adult": True},
    )
    assert patch_res.status_code == status.HTTP_200_OK
    settings_data = patch_res.json()
    assert settings_data["theme"] == "dark"
    assert settings_data["default_page"] == "/movies"
    assert settings_data["show_adult"] is True

    # 3. Verify data_version incremented to 2
    get_res2 = await api_client.get("/api/v1/me")
    assert get_res2.status_code == status.HTTP_200_OK
    assert get_res2.json()["data_version"] == 2


@pytest.mark.asyncio
async def test_api_patch_my_settings_invalid_extra_field(
    api_client: httpx.AsyncClient,
) -> None:
    """PATCH /api/v1/me/settings with unknown extra field returns 422."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="editor@example.com", sub="editor-sub"
    )

    res = await api_client.patch(
        "/api/v1/me/settings",
        json={"unknown_field": "invalid"},
    )
    assert res.status_code == 422


# ---------------------------------------------------------------------------
# Lifespan Schema Check
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_app_lifespan_calls_assert_db_at_head() -> None:
    """Lifespan invokes assert_db_at_head on non-test environments."""
    test_app = app
    with (
        patch("app.main.get_settings") as mock_settings,
        patch("app.main.assert_db_at_head", new_callable=AsyncMock) as mock_assert,
    ):
        mock_settings.return_value = Settings(env="development")
        async with lifespan(test_app):
            pass
        mock_assert.assert_called_once()
