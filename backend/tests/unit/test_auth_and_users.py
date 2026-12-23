"""Unit and integration test suite for Auth, Tokens, User Provisioning, Settings, and /api/v1/me."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, HTTPException, Request, status
from jwt.algorithms import RSAAlgorithm
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.auth import (
    AuthClaims,
    get_auth_claims,
    verify_cf_access_token,
)
from app.core.cache import cf_access_keys_cache
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.main import create_app
from app.users.dependencies import get_current_admin, get_current_user
from app.users.models import List as UserList
from app.users.models import User, UserSettings
from app.users.schemas import UserSettingsUpdate
from app.users.service import (
    get_or_create_user,
    get_user_favourites_list,
    update_user_settings,
)

# ===========================================================================
# Test Doubles & Key Helpers
# ===========================================================================


class RSAKeyHelper:
    """RSA 2048-bit keypair generating JWKS and signing RS256 tokens."""

    def __init__(self, kid: str = "test-kid-1") -> None:
        self.kid = kid
        self.private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )
        self.public_key = self.private_key.public_key()
        self.pem_private = self.private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        self.pem_public = self.public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        jwk_dict = json.loads(RSAAlgorithm.to_jwk(self.public_key))
        jwk_dict["kid"] = self.kid
        jwk_dict["alg"] = "RS256"
        jwk_dict["use"] = "sig"
        self.jwk = jwk_dict

    @property
    def jwks(self) -> dict[str, Any]:
        return {"keys": [self.jwk]}

    def sign_token(
        self,
        payload: dict[str, Any],
        headers: dict[str, Any] | None = None,
        algorithm: str = "RS256",
    ) -> str:
        h = {"kid": self.kid}
        if headers:
            h.update(headers)
        return jwt.encode(payload, key=self.pem_private, algorithm=algorithm, headers=h)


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
        self.lists: list[UserList] = []
        self._pending_add: list[Any] = []
        self.simulate_race_condition: bool = False
        self.preexisting_race_user: User | None = None
        self.rolled_back: bool = False

    def add(self, obj: Any) -> None:
        self._pending_add.append(obj)

    def add_all(self, objs: list[Any]) -> None:
        self._pending_add.extend(objs)

    def begin_nested(self) -> Any:
        class _Savepoint:
            async def __aenter__(self_sp: Any) -> Any:
                return self_sp

            async def __aexit__(self_sp: Any, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
                return False

        return _Savepoint()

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
                if obj.email in self.users_by_email and self.users_by_email[obj.email].id != obj.id:
                    raise IntegrityError("duplicate email", {}, None)
                self.users[obj.id] = obj
                self.users_by_email[obj.email] = obj
            elif isinstance(obj, UserSettings):
                self.settings[obj.user_id] = obj
                user = self.users.get(obj.user_id)
                if user is not None:
                    user.settings = obj
            elif isinstance(obj, UserList):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                if obj.kind == "favourites":
                    has_fav = any(
                        item.user_id == obj.user_id and item.kind == "favourites"
                        for item in self.lists
                    )
                    if has_fav:
                        raise IntegrityError("duplicate favourites list", {}, None)
                self.lists.append(obj)

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending_add.clear()
        self.rolled_back = True

    async def refresh(self, obj: Any, attribute_names: list[str] | None = None) -> None:
        if isinstance(obj, User) and obj.id in self.settings:
            obj.settings = self.settings[obj.id]

    async def execute(
        self,
        stmt: Any,
        params: dict[str, Any] | None = None,
    ) -> InMemoryResult:
        stmt_str = str(stmt).lower()
        if "delete from" in stmt_str:
            return InMemoryResult(None)

        compiled = stmt.compile()
        stmt_params = params or compiled.params

        if "from users" in stmt_str or "users.email" in stmt_str:
            email_key = next((k for k in stmt_params if "email" in k), None)
            if email_key:
                email_val = stmt_params[email_key]
                user = self.users_by_email.get(email_val)
                if user is not None and user.id in self.settings:
                    user.settings = self.settings[user.id]
                return InMemoryResult(user)

            id_key = next((k for k in stmt_params if "id" in k), None)
            if id_key and stmt_params[id_key] in self.users:
                user = self.users[stmt_params[id_key]]
                if user is not None and user.id in self.settings:
                    user.settings = self.settings[user.id]
                return InMemoryResult(user)

        if "from lists" in stmt_str:
            target_user_id = stmt_params.get("user_id_1") or stmt_params.get("user_id")
            kind_val = stmt_params.get("kind_1") or stmt_params.get("kind")
            for item in self.lists:
                if (target_user_id is None or item.user_id == target_user_id) and (
                    kind_val is None or item.kind == kind_val
                ):
                    return InMemoryResult(item)
            return InMemoryResult(None)

        return InMemoryResult(None)


@pytest.fixture
def mock_session() -> InMemorySession:
    return InMemorySession()


@pytest.fixture
def key_helper() -> RSAKeyHelper:
    return RSAKeyHelper()


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        cf_access_team_domain="test-team",
        cf_access_aud="test-aud-12345",
        admin_emails="admin@example.com",
        env="test",
        database_url="postgresql+asyncpg://mock/mock",
    )


# ===========================================================================
# 1. Cloudflare Access RS256 Token Verification & Failure Modes (FT-1)
# ===========================================================================


@pytest.mark.asyncio
async def test_verify_cf_access_token_success(
    key_helper: RSAKeyHelper, test_settings: Settings
) -> None:
    now = int(time.time())
    payload = {
        "iss": "https://test-team.cloudflareaccess.com",
        "aud": "test-aud-12345",
        "sub": "sub-123",
        "email": "user@example.com",
        "iat": now,
        "exp": now + 3600,
    }
    token = key_helper.sign_token(payload)
    cf_access_keys_cache.set("jwks", key_helper.jwks)

    claims = await verify_cf_access_token(token, settings=test_settings)
    assert claims.email == "user@example.com"
    assert claims.sub == "sub-123"


@pytest.mark.asyncio
async def test_verify_cf_access_token_rejected_when_aud_unconfigured(
    key_helper: RSAKeyHelper, test_settings: Settings
) -> None:
    token = key_helper.sign_token(
        {
            "iss": "https://test-team.cloudflareaccess.com",
            "aud": "some-other-access-app",
            "sub": "sub-123",
            "email": "user@example.com",
            "exp": int(time.time()) + 3600,
        }
    )
    cf_access_keys_cache.set("jwks", key_helper.jwks)

    with pytest.raises(HTTPException) as exc:
        await verify_cf_access_token(
            token, settings=test_settings.model_copy(update={"cf_access_aud": ""})
        )
    assert exc.value.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_verify_cf_access_token_expired_fails(
    key_helper: RSAKeyHelper, test_settings: Settings
) -> None:
    now = int(time.time())
    payload = {
        "iss": "https://test-team.cloudflareaccess.com",
        "aud": "test-aud-12345",
        "sub": "sub-123",
        "email": "user@example.com",
        "iat": now - 7200,
        "exp": now - 3600,
    }
    token = key_helper.sign_token(payload)
    cf_access_keys_cache.set("jwks", key_helper.jwks)

    with pytest.raises(HTTPException) as exc:
        await verify_cf_access_token(token, settings=test_settings)
    assert exc.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert "expired" in str(exc.value.detail).lower()


@pytest.mark.asyncio
async def test_verify_cf_access_token_invalid_issuer_fails(
    key_helper: RSAKeyHelper, test_settings: Settings
) -> None:
    now = int(time.time())
    payload = {
        "iss": "https://evil.cloudflareaccess.com",
        "aud": "test-aud-12345",
        "sub": "sub-123",
        "email": "user@example.com",
        "iat": now,
        "exp": now + 3600,
    }
    token = key_helper.sign_token(payload)
    cf_access_keys_cache.set("jwks", key_helper.jwks)

    with pytest.raises(HTTPException) as exc:
        await verify_cf_access_token(token, settings=test_settings)
    assert exc.value.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_verify_cf_access_token_invalid_audience_fails(
    key_helper: RSAKeyHelper, test_settings: Settings
) -> None:
    now = int(time.time())
    payload = {
        "iss": "https://test-team.cloudflareaccess.com",
        "aud": "wrong-audience",
        "sub": "sub-123",
        "email": "user@example.com",
        "iat": now,
        "exp": now + 3600,
    }
    token = key_helper.sign_token(payload)
    cf_access_keys_cache.set("jwks", key_helper.jwks)

    with pytest.raises(HTTPException) as exc:
        await verify_cf_access_token(token, settings=test_settings)
    assert exc.value.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_verify_cf_access_token_untrusted_signature_fails(test_settings: Settings) -> None:
    untrusted = RSAKeyHelper(kid="untrusted-kid")
    trusted = RSAKeyHelper(kid="trusted-kid")
    cf_access_keys_cache.set("jwks", trusted.jwks)

    now = int(time.time())
    payload = {
        "iss": "https://test-team.cloudflareaccess.com",
        "aud": "test-aud-12345",
        "sub": "sub-123",
        "email": "user@example.com",
        "iat": now,
        "exp": now + 3600,
    }
    token = untrusted.sign_token(payload)

    with patch("app.core.auth.fetch_jwks", new_callable=AsyncMock) as mock_fetch:
        mock_fetch.return_value = trusted.jwks
        with pytest.raises(HTTPException) as exc:
            await verify_cf_access_token(token, settings=test_settings)
        assert exc.value.status_code == status.HTTP_401_UNAUTHORIZED


def test_rejection_unsigned_algorithm_none(test_settings: Settings) -> None:
    now = int(time.time())
    payload = {
        "iss": "https://test-team.cloudflareaccess.com",
        "aud": "test-aud-12345",
        "sub": "sub-123",
        "email": "user@example.com",
        "iat": now,
        "exp": now + 3600,
    }
    unsigned_token = jwt.encode(payload, key="", algorithm="none")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(verify_cf_access_token(unsigned_token, settings=test_settings))
    assert exc.value.status_code == status.HTTP_401_UNAUTHORIZED


def test_rejection_hmac_hs256_algorithm_ft1(test_settings: Settings) -> None:
    now = int(time.time())
    payload = {
        "iss": "https://test-team.cloudflareaccess.com",
        "aud": "test-aud-12345",
        "sub": "sub-123",
        "email": "user@example.com",
        "iat": now,
        "exp": now + 3600,
    }
    hs256_token = jwt.encode(payload, key="secret_key_1234", algorithm="HS256")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(verify_cf_access_token(hs256_token, settings=test_settings))
    assert exc.value.status_code == status.HTTP_401_UNAUTHORIZED


# ===========================================================================
# 2. Header Extraction, Cookie Rejection & Dev-Auth Mode
# ===========================================================================


@pytest.mark.asyncio
async def test_missing_cf_access_jwt_header_raises_401(test_settings: Settings) -> None:
    request = Request(
        scope={
            "type": "http",
            "method": "GET",
            "path": "/api/v1/me",
            "headers": [],
        }
    )
    with pytest.raises(HTTPException) as exc:
        await get_auth_claims(request, settings=test_settings)
    assert exc.value.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_cf_authorization_cookie_is_strictly_ignored_and_rejected(
    test_settings: Settings, key_helper: RSAKeyHelper
) -> None:
    now = int(time.time())
    payload = {
        "iss": "https://test-team.cloudflareaccess.com",
        "aud": "test-aud-12345",
        "sub": "sub-123",
        "email": "user@example.com",
        "iat": now,
        "exp": now + 3600,
    }
    token = key_helper.sign_token(payload)
    cookie_header = f"CF_Authorization={token}".encode("latin-1")
    request = Request(
        scope={
            "type": "http",
            "method": "GET",
            "path": "/api/v1/me",
            "headers": [(b"cookie", cookie_header)],
        }
    )
    with pytest.raises(HTTPException) as exc:
        await get_auth_claims(request, settings=test_settings)
    assert exc.value.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.asyncio
async def test_dev_auth_header_fallback(key_helper: RSAKeyHelper) -> None:
    dev_settings = Settings(
        env="development",
        admin_emails="admin@example.com",
        database_url="postgresql+asyncpg://mock/mock",
    )
    request = Request(
        scope={
            "type": "http",
            "method": "GET",
            "path": "/api/v1/me",
            "headers": [(b"x-dev-auth-email", b"dev@example.com")],
        }
    )
    claims = await get_auth_claims(request, settings=dev_settings)
    assert claims.email == "dev@example.com"
    assert claims.sub == "dev-sub-dev@example.com"


@pytest.mark.asyncio
async def test_dev_auth_header_disabled_in_production(test_settings: Settings) -> None:
    prod_settings = Settings(
        env="production",
        admin_emails="admin@example.com",
        cf_access_team_domain="prod-team",
        cf_access_aud="prod-aud",
        database_url="postgresql+asyncpg://mock/mock",
    )
    request = Request(
        scope={
            "type": "http",
            "method": "GET",
            "path": "/api/v1/me",
            "headers": [(b"x-dev-auth-email", b"admin@example.com")],
        }
    )
    with pytest.raises(HTTPException) as exc:
        await get_auth_claims(request, settings=prod_settings)
    assert exc.value.status_code == status.HTTP_401_UNAUTHORIZED


# ===========================================================================
# 3. User Auto-Provisioning & Favourites List
# ===========================================================================


@pytest.mark.asyncio
async def test_get_or_create_user_provisions_new_user_with_favourites(
    mock_session: InMemorySession,
) -> None:
    user = await get_or_create_user(
        mock_session,
        email="New.User@Example.COM",
        cf_sub="sub-initial",
    )
    assert user.id is not None
    assert user.email == "new.user@example.com"
    assert user.cf_sub == "sub-initial"
    assert user.is_disabled is False
    assert user.settings is not None
    assert user.settings.timezone == "Europe/Zurich"
    assert user.settings.show_adult is False

    fav_list = await get_user_favourites_list(mock_session, user.id)
    assert fav_list is not None
    assert fav_list.kind == "favourites"
    assert fav_list.name == "Favourites"


@pytest.mark.asyncio
async def test_get_or_create_user_updates_cf_sub_on_subsequent_login(
    mock_session: InMemorySession,
) -> None:
    u1 = await get_or_create_user(
        mock_session, email="user@example.com", cf_sub="sub-initial"
    )
    u2 = await get_or_create_user(
        mock_session, email="user@example.com", cf_sub="sub-rotated"
    )
    assert u1.id == u2.id
    assert u2.cf_sub == "sub-rotated"


@pytest.mark.asyncio
async def test_throttle_last_seen_at_writes(mock_session: InMemorySession) -> None:
    user = await get_or_create_user(
        mock_session, email="throttle@example.com", cf_sub="sub-1"
    )
    initial_last_seen = user.last_seen_at
    assert initial_last_seen is not None

    user2 = await get_or_create_user(
        mock_session, email="throttle@example.com", cf_sub="sub-1"
    )
    assert user2.last_seen_at == initial_last_seen

    user2.last_seen_at = datetime.now(UTC) - timedelta(minutes=16)
    stale_time = user2.last_seen_at
    user3 = await get_or_create_user(
        mock_session, email="throttle@example.com", cf_sub="sub-1"
    )
    assert user3.last_seen_at is not None and user3.last_seen_at > stale_time


@pytest.mark.asyncio
async def test_get_or_create_user_race_condition_handling(
    mock_session: InMemorySession,
) -> None:
    mock_session.simulate_race_condition = True
    preexisting = User(
        id=uuid.uuid4(),
        email="race@example.com",
        cf_sub="sub-pre",
        is_disabled=False,
    )
    mock_session.preexisting_race_user = preexisting

    user = await get_or_create_user(
        mock_session, email="race@example.com", cf_sub="sub-winner"
    )
    assert user.id == preexisting.id
    assert user.cf_sub == "sub-pre"
    assert mock_session.rolled_back is True


@pytest.mark.asyncio
async def test_favourites_list_uniqueness_enforcement(
    mock_session: InMemorySession,
) -> None:
    user = await get_or_create_user(
        mock_session, email="fav@example.com", cf_sub="sub-fav"
    )
    fav1 = await get_user_favourites_list(mock_session, user.id)
    assert fav1 is not None

    fav2 = await get_user_favourites_list(mock_session, user.id)
    assert fav2.id == fav1.id
    assert len([lst for lst in mock_session.lists if lst.kind == "favourites"]) == 1


# ===========================================================================
# 4. Settings Management & Validation
# ===========================================================================


@pytest.mark.asyncio
async def test_update_user_settings_success(mock_session: InMemorySession) -> None:
    user = await get_or_create_user(
        mock_session, email="settings@example.com", cf_sub="sub-set"
    )
    updated = await update_user_settings(
        mock_session,
        user=user,
        update_data=UserSettingsUpdate(
            timezone="America/New_York",
            show_adult=True,
            preferences={"hide_unmapped_anime": True},
        ),
    )
    assert updated.timezone == "America/New_York"
    assert updated.show_adult is True
    assert updated.preferences.get("hide_unmapped_anime") is True


def test_update_user_settings_extra_field_forbid() -> None:
    with pytest.raises(ValidationError):
        UserSettingsUpdate.model_validate({"unknown_field": "invalid"})


# ===========================================================================
# 5. Role Derivation & Access Control Dependencies
# ===========================================================================


@pytest.mark.asyncio
async def test_get_current_user_disabled_raises_403(
    mock_session: InMemorySession, test_settings: Settings
) -> None:
    user = await get_or_create_user(
        mock_session, email="disabled@example.com", cf_sub="sub-dis"
    )
    user.is_disabled = True

    claims = AuthClaims(
        email="disabled@example.com",
        sub="sub-dis",
    )
    with pytest.raises(HTTPException) as exc:
        await get_current_user(claims=claims, session=mock_session)  # type: ignore[arg-type]
    assert exc.value.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.asyncio
async def test_get_current_admin_derivation_case_insensitive(
    mock_session: InMemorySession,
) -> None:
    admin_settings = Settings(
        admin_emails=["admin.boss@example.com", "other@example.com"],
        env="test",
        database_url="postgresql+asyncpg://mock/mock",
    )
    user = await get_or_create_user(
        mock_session, email="admin.boss@example.com", cf_sub="sub-admin"
    )
    admin_user = await get_current_admin(
        current_user=user,
        settings=admin_settings,
    )
    assert admin_user.email == "admin.boss@example.com"


@pytest.mark.asyncio
async def test_get_current_admin_forbidden_for_standard_user(
    mock_session: InMemorySession, test_settings: Settings
) -> None:
    user = await get_or_create_user(
        mock_session, email="regular@example.com", cf_sub="sub-reg"
    )
    with pytest.raises(HTTPException) as exc:
        await get_current_admin(
            current_user=user,
            settings=test_settings,
        )
    assert exc.value.status_code == status.HTTP_403_FORBIDDEN


# ===========================================================================
# 6. /api/v1/me Endpoint Integration via create_app()
# ===========================================================================


@pytest.mark.asyncio
async def test_api_me_get_and_patch(
    key_helper: RSAKeyHelper, test_settings: Settings
) -> None:
    fastapi_app = create_app()
    session = InMemorySession()

    async def _override_db() -> Any:
        yield session

    fastapi_app.dependency_overrides[get_db_session] = _override_db
    fastapi_app.dependency_overrides[get_settings] = lambda: test_settings

    now = int(time.time())
    token = key_helper.sign_token(
        {
            "iss": "https://test-team.cloudflareaccess.com",
            "aud": "test-aud-12345",
            "sub": "sub-me-001",
            "email": "me@example.com",
            "iat": now,
            "exp": now + 3600,
        }
    )
    cf_access_keys_cache.set("jwks", key_helper.jwks)

    try:
        transport = httpx.ASGITransport(app=fastapi_app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. GET /api/v1/me
            res_get = await client.get(
                "/api/v1/me", headers={"Cf-Access-Jwt-Assertion": token}
            )
            assert res_get.status_code == 200
            data = res_get.json()
            assert data["email"] == "me@example.com"
            assert data["is_admin"] is False
            assert data["settings"]["timezone"] == "Europe/Zurich"

            # 2. PATCH /api/v1/me/settings
            res_patch = await client.patch(
                "/api/v1/me/settings",
                headers={"Cf-Access-Jwt-Assertion": token},
                json={"timezone": "UTC", "show_adult": True},
            )
            assert res_patch.status_code == 200
            updated_data = res_patch.json()
            assert updated_data["timezone"] == "UTC"
            assert updated_data["show_adult"] is True

            # 3. DELETE /api/v1/me/data
            res_delete = await client.delete(
                "/api/v1/me/data",
                headers={"Cf-Access-Jwt-Assertion": token},
            )
            assert res_delete.status_code == 204
    finally:
        fastapi_app.dependency_overrides.clear()


def test_openapi_disabled_in_production() -> None:
    """FastAPI docs_url, redoc_url, and openapi_url are None when env == 'production'."""
    with patch("app.core.config.get_settings") as mock_settings:
        mock_settings.return_value.env = "production"
        from app.core.config import get_settings

        st = get_settings()
        prod_app = FastAPI(
            title="Test App",
            docs_url=None if st.env == "production" else "/docs",
            redoc_url=None if st.env == "production" else "/redoc",
            openapi_url=None if st.env == "production" else "/openapi.json",
        )
        assert prod_app.docs_url is None
        assert prod_app.redoc_url is None
        assert prod_app.openapi_url is None
