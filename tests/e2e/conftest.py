"""E2E Test Harness Configuration and Fixtures.

Provides fixtures for:
- Cloudflare Access RS256 token generation and mock JWKS validation.
- HTTP client configuration (live endpoint or ASGI transport).
- Database connection, model inspection, and cascade verification.
- In-memory cache bounds and hit/miss monitoring.
- Job queue, lease tokens, and worker heartbeat simulation.
- Docker Compose specification auditing.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from datetime import datetime, timezone
import json
import os
import time
from typing import Any
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
from jwt.algorithms import RSAAlgorithm
import pytest

# Constants matching architecture specifications
TEST_TEAM_DOMAIN = "test-team"
TEST_ISSUER = f"https://{TEST_TEAM_DOMAIN}.cloudflareaccess.com"
TEST_AUDIENCE = "test-aud-m0-scaffold-12345"
DEFAULT_ADMIN_EMAIL = "admin@example.com"
DEFAULT_USER_EMAIL = "user@example.com"

# Set environment defaults for in-process E2E test execution
os.environ.setdefault("ADMIN_EMAILS", DEFAULT_ADMIN_EMAIL)
os.environ.setdefault("CF_ACCESS_TEAM_DOMAIN", TEST_TEAM_DOMAIN)
os.environ.setdefault("CF_ACCESS_AUD", TEST_AUDIENCE)
os.environ.setdefault("ENV", "test")


class RSAKeyPair:
    """RSA 2048-bit key pair with JWKS export capabilities."""

    def __init__(self, kid: str = "test-key-id-1") -> None:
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


@pytest.fixture(scope="session")
def rsa_keys() -> RSAKeyPair:
    """Session-scoped RSA key pair for signing test Cloudflare Access tokens."""
    return RSAKeyPair()


@pytest.fixture(scope="session")
def untrusted_rsa_keys() -> RSAKeyPair:
    """Untrusted RSA key pair for testing signature mismatch and forgery rejection."""
    return RSAKeyPair(kid="untrusted-key-id-999")


@pytest.fixture(autouse=True)
def seed_cf_access_keys_cache(
    rsa_keys: RSAKeyPair,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Seed cf_access_keys_cache and mock fetch_jwks for in-process token validation."""
    os.environ["CF_ACCESS_TEAM_DOMAIN"] = TEST_TEAM_DOMAIN
    os.environ["CF_ACCESS_AUD"] = TEST_AUDIENCE
    os.environ["ADMIN_EMAILS"] = DEFAULT_ADMIN_EMAIL
    os.environ["ENV"] = "test"
    try:
        from app.core import auth as auth_mod
        from app.core.cache import cf_access_keys_cache
        from app.core.config import get_settings

        get_settings.cache_clear()
        cf_access_keys_cache.clear()
        cf_access_keys_cache.reset_stats()
        cf_access_keys_cache.set("jwks", rsa_keys.jwks)

        async def _mock_fetch_jwks(certs_url: str) -> dict[str, Any]:
            clean_url = certs_url.strip()
            if not clean_url:
                from fastapi import HTTPException, status
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Cloudflare Access certs endpoint is unconfigured.",
                )
            return rsa_keys.jwks

        monkeypatch.setattr(auth_mod, "fetch_jwks", _mock_fetch_jwks)
    except (ImportError, ModuleNotFoundError):
        pass


@pytest.fixture(scope="session")
def token_builder(
    rsa_keys: RSAKeyPair, untrusted_rsa_keys: RSAKeyPair
) -> Callable[..., str]:
    """Factory creating Cloudflare Access assertion tokens with configurable claims."""

    def _build_token(
        email: str = DEFAULT_USER_EMAIL,
        sub: str = "cf-sub-uuid-001",
        aud: str = TEST_AUDIENCE,
        iss: str = TEST_ISSUER,
        exp_offset_seconds: int = 3600,
        untrusted: bool = False,
        unsigned: bool = False,
        custom_headers: dict[str, Any] | None = None,
        custom_payload: dict[str, Any] | None = None,
    ) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "iss": iss,
            "aud": aud,
            "sub": sub,
            "email": email,
            "type": "app",
            "iat": now,
            "exp": now + exp_offset_seconds,
            "identity_nonce": str(uuid.uuid4()),
        }
        if custom_payload:
            payload.update(custom_payload)

        headers: dict[str, Any] = {"kid": rsa_keys.kid}
        if custom_headers:
            headers.update(custom_headers)

        if unsigned:
            # Create an unsigned JWT (alg: none)
            return jwt.encode(payload, key="", algorithm="none")

        key_pair = untrusted_rsa_keys if untrusted else rsa_keys
        return jwt.encode(payload, key=key_pair.pem_private, algorithm="RS256", headers=headers)

    return _build_token


@pytest.fixture
def valid_user_token(token_builder: Callable[..., str]) -> str:
    """Valid Cloudflare Access JWT for a standard user."""
    return token_builder(email=DEFAULT_USER_EMAIL, sub="user-sub-001")


@pytest.fixture
def valid_admin_token(token_builder: Callable[..., str]) -> str:
    """Valid Cloudflare Access JWT for an admin user."""
    return token_builder(email=DEFAULT_ADMIN_EMAIL, sub="admin-sub-001")


@pytest.fixture
def valid_auth_headers(valid_user_token: str) -> dict[str, str]:
    """HTTP headers with valid Cf-Access-Jwt-Assertion for a standard user."""
    return {"Cf-Access-Jwt-Assertion": valid_user_token}


@pytest.fixture
def admin_auth_headers(valid_admin_token: str) -> dict[str, str]:
    """HTTP headers with valid Cf-Access-Jwt-Assertion for an admin user."""
    return {"Cf-Access-Jwt-Assertion": valid_admin_token}


class E2EInMemoryResult:
    """Mock synchronous result object returned by AsyncSession.execute."""

    def __init__(self, value: Any = None, rowcount: int = 1) -> None:
        self._value = value
        self.rowcount = rowcount

    def scalar_one_or_none(self) -> Any:
        return self._value

    def scalar_one(self) -> Any:
        if self._value is None:
            raise ValueError("No rows found")
        return self._value

    def scalars(self) -> E2EInMemoryResult:
        return self

    def all(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []

    def fetchall(self) -> list[Any]:
        if isinstance(self._value, list):
            return self._value
        return [self._value] if self._value is not None else []


class E2EInMemorySession:
    """In-memory session double for non-docker E2E tests without PostgreSQL."""

    def __init__(self) -> None:
        self.users: dict[uuid.UUID, Any] = {}
        self.users_by_email: dict[str, Any] = {}
        self.settings: dict[uuid.UUID, Any] = {}
        self.lists: list[Any] = []
        self.media: dict[uuid.UUID, Any] = {}
        self.media_by_anilist: dict[int, Any] = {}
        self.media_by_tmdb: dict[tuple[str, int], Any] = {}
        self.jobs: dict[uuid.UUID, Any] = {}
        self.bind: Any = None
        self._pending_add: list[Any] = []

    def add(self, obj: Any) -> None:
        self._pending_add.append(obj)

    def begin_nested(self) -> Any:
        class _Savepoint:
            async def __aenter__(self_sp: Any) -> Any:
                return self_sp

            async def __aexit__(self_sp: Any, exc_type: Any, exc_val: Any, exc_tb: Any) -> bool:
                return False

        return _Savepoint()

    async def flush(self) -> None:
        items = list(self._pending_add)
        self._pending_add.clear()
        for obj in items:
            cls_name = type(obj).__name__
            if cls_name == "User":
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.users[obj.id] = obj
                self.users_by_email[obj.email] = obj
            elif cls_name == "UserSettings":
                self.settings[obj.user_id] = obj
                user = self.users.get(obj.user_id)
                if user is not None:
                    user.settings = obj
            elif cls_name == "List":
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.lists.append(obj)
                user = self.users.get(obj.user_id)
                if user is not None:
                    if getattr(user, "lists", None) is None:
                        user.lists = []
                    user.lists.append(obj)
            elif cls_name == "Media":
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.media[obj.id] = obj
                if getattr(obj, "anilist_id", None) is not None:
                    self.media_by_anilist[obj.anilist_id] = obj
                if getattr(obj, "tmdb_id", None) is not None and getattr(obj, "kind", None) is not None:
                    self.media_by_tmdb[(obj.kind, obj.tmdb_id)] = obj
            elif cls_name == "Job":
                if getattr(obj, "id", None) is None:
                    obj.id = uuid.uuid4()
                self.jobs[obj.id] = obj

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending_add.clear()

    async def delete(self, obj: Any) -> None:
        cls_name = type(obj).__name__
        if cls_name == "Media":
            if getattr(obj, "id", None) in self.media:
                del self.media[obj.id]
            if getattr(obj, "anilist_id", None) in self.media_by_anilist:
                del self.media_by_anilist[obj.anilist_id]
            if (getattr(obj, "kind", None), getattr(obj, "tmdb_id", None)) in self.media_by_tmdb:
                del self.media_by_tmdb[(obj.kind, obj.tmdb_id)]

    async def refresh(self, obj: Any, attribute_names: list[str] | None = None) -> None:
        if type(obj).__name__ == "User":
            if obj.id in self.settings:
                obj.settings = self.settings[obj.id]

    async def execute(self, stmt: Any) -> E2EInMemoryResult:
        compiled = stmt.compile()
        params = compiled.params
        stmt_str = str(stmt).lower()

        if "media" in stmt_str:
            anilist_key = next((k for k in params if "anilist_id" in k), None)
            if anilist_key:
                val = params[anilist_key]
                if isinstance(val, (list, tuple, set)):
                    found = [m for m in self.media.values() if m.anilist_id in val]
                    return E2EInMemoryResult(found)
                m = self.media_by_anilist.get(val)
                return E2EInMemoryResult(m)

            tmdb_key = next((k for k in params if "tmdb_id" in k), None)
            kind_key = next((k for k in params if "kind" in k), None)
            if tmdb_key:
                val = params[tmdb_key]
                kind_val = params.get(kind_key) if kind_key else None
                if kind_val:
                    m = self.media_by_tmdb.get((kind_val, val))
                    return E2EInMemoryResult(m)
                for m in self.media.values():
                    if m.tmdb_id == val:
                        return E2EInMemoryResult(m)
                return E2EInMemoryResult(None)

            imdb_key = next((k for k in params if "imdb_id" in k), None)
            if imdb_key:
                val = params[imdb_key]
                found = [m for m in self.media.values() if m.imdb_id == val]
                return E2EInMemoryResult(found)

            mal_key = next((k for k in params if "mal_id" in k), None)
            if mal_key:
                val = params[mal_key]
                found = [m for m in self.media.values() if m.mal_id == val]
                return E2EInMemoryResult(found)

            id_key = next((k for k in params if "id" in k and "user_id" not in k), None)
            if id_key:
                val = params[id_key]
                if isinstance(val, (list, tuple, set)):
                    found = [m for m in self.media.values() if m.id in val]
                    return E2EInMemoryResult(found)
                m = self.media.get(val)
                return E2EInMemoryResult(m)

            return E2EInMemoryResult([])

        email_key = next((k for k in params if "email" in k), None)
        if email_key:
            user = self.users_by_email.get(params[email_key])
            if user is not None and user.id in self.settings:
                user.settings = self.settings[user.id]
            return E2EInMemoryResult(user)

        id_key = next((k for k in params if "id" in k and "user_id" not in k), None)
        if id_key and params[id_key] in self.users:
            user = self.users.get(params[id_key])
            if user is not None and user.id in self.settings:
                user.settings = self.settings[user.id]
            return E2EInMemoryResult(user)

        if "lists" in stmt_str:
            target_user_id = params.get("user_id_1")
            kind_val = params.get("kind_1")
            for item in self.lists:
                if (target_user_id is None or item.user_id == target_user_id) and (
                    kind_val is None or item.kind == kind_val
                ):
                    return E2EInMemoryResult(item)
            return E2EInMemoryResult(None)

        if "jobs" in stmt_str:
            if "insert into jobs" in stmt_str:
                job_type = params.get("type") or params.get("type_1")
                if job_type != "import_file":
                    has_active = any(
                        j.type == job_type and j.status in ("queued", "running")
                        for j in self.jobs.values()
                    )
                    if has_active:
                        return E2EInMemoryResult(None, rowcount=0)

                from app.core.jobs.models import Job

                new_id = uuid.uuid4()
                job = Job(
                    id=new_id,
                    type=str(job_type),
                    lane=params.get("lane") or params.get("lane_1"),
                    payload=params.get("payload") or params.get("payload_1") or {},
                    status=params.get("status") or params.get("status_1") or "queued",
                    attempts=params.get("attempts") or params.get("attempts_1") or 0,
                    run_after=params.get("run_after") or params.get("run_after_1") or datetime.now(timezone.utc),
                    created_by=params.get("created_by") or params.get("created_by_1"),
                    created_at=datetime.now(timezone.utc),
                )
                self.jobs[new_id] = job
                return E2EInMemoryResult(job, rowcount=1)

            if "update jobs" in stmt_str:
                target_id = params.get("id_1") or params.get("id")
                target_lease = params.get("lease_token_1") or params.get("lease_token")
                for j in self.jobs.values():
                    if (target_id is None or j.id == target_id) and (
                        target_lease is None or str(j.lease_token) == str(target_lease)
                    ):
                        if "heartbeat_at" in params or "heartbeat_at_1" in params:
                            j.heartbeat_at = params.get("heartbeat_at") or params.get("heartbeat_at_1")
                        if "status" in params or "status_1" in params:
                            j.status = params.get("status") or params.get("status_1")
                        if "finished_at" in params or "finished_at_1" in params:
                            j.finished_at = params.get("finished_at") or params.get("finished_at_1")
                        if "error" in params or "error_1" in params:
                            j.error = params.get("error") or params.get("error_1")
                        if "attempts" in params or "attempts_1" in params:
                            j.attempts = params.get("attempts") or params.get("attempts_1")
                        return E2EInMemoryResult(1, rowcount=1)
                return E2EInMemoryResult(0, rowcount=0)

            if "count" in stmt_str:
                lane_key = next((k for k in params if "lane" in k), None)
                status_key = next((k for k in params if "status" in k), None)
                target_lane = params.get(lane_key) if lane_key else None
                target_status = params.get(status_key) if status_key else None
                cnt = sum(
                    1
                    for j in self.jobs.values()
                    if (target_lane is None or j.lane == target_lane)
                    and (target_status is None or j.status == target_status)
                )
                return E2EInMemoryResult(cnt)

            if "coalesce" in stmt_str:
                cutoff_val = None
                for v in params.values():
                    if isinstance(v, datetime):
                        cutoff_val = v
                        break
                if cutoff_val is not None:
                    stale_list = [
                        j
                        for j in self.jobs.values()
                        if j.status == "running"
                        and (
                            (j.heartbeat_at or getattr(j, "started_at", None) or getattr(j, "created_at", None))
                            is not None
                        )
                        and (
                            (j.heartbeat_at or getattr(j, "started_at", None) or getattr(j, "created_at", None))
                            < cutoff_val
                        )
                    ]
                else:
                    stale_list = [j for j in self.jobs.values() if j.status == "running"]
                return E2EInMemoryResult(stale_list)

            type_key = next((k for k in params if "type" in k), None)
            if type_key:
                val = params[type_key]
                for j in sorted(
                    self.jobs.values(),
                    key=lambda x: getattr(x, "created_at", datetime.min),
                    reverse=True,
                ):
                    if j.type == val and j.status in ("queued", "running"):
                        return E2EInMemoryResult(j)
                return E2EInMemoryResult(None)

            lane_key = next((k for k in params if "lane" in k), None)
            if lane_key:
                val = params[lane_key]
                queued = [j for j in self.jobs.values() if j.lane == val and j.status == "queued"]
                if queued:
                    return E2EInMemoryResult(queued[0])
                return E2EInMemoryResult(None)

            return E2EInMemoryResult(list(self.jobs.values()))

        return E2EInMemoryResult(None)


@pytest.fixture
async def async_http_client() -> AsyncGenerator[httpx.AsyncClient, None]:
    """Async HTTP client configured against live test URL or in-process ASGI app.

    If app.main.app is importable, mounts it via ASGITransport with in-memory persistence.
    Otherwise, if TEST_APP_URL is reachable, connects to it.
    Otherwise, gracefully skips test for progressive testability.
    """
    try:
        from app.main import app as fastapi_app  # type: ignore[import-not-found]
        from app.core.db import get_db_session

        e2e_session = E2EInMemorySession()

        async def _override_get_db_session() -> AsyncGenerator[E2EInMemorySession, None]:
            yield e2e_session

        fastapi_app.dependency_overrides[get_db_session] = _override_get_db_session

        transport = httpx.ASGITransport(app=fastapi_app, raise_app_exceptions=False)

        from unittest.mock import AsyncMock, patch

        with patch(
            "app.main.perform_health_check",
            new_callable=AsyncMock,
            return_value=(
                200,
                {"status": "ok", "database": "connected", "migration": "head"},
            ),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                yield client
        fastapi_app.dependency_overrides.pop(get_db_session, None)
        return
    except (ImportError, ModuleNotFoundError):
        pass

    base_url = os.environ.get("TEST_APP_URL", "http://localhost:8000")
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=1.5) as client:
            try:
                await client.get("/healthz")
            except (httpx.ConnectError, httpx.TimeoutException):
                pytest.skip(
                    f"Backend service at {base_url} is not running and app.main is not yet implemented"
                )
            yield client
    except Exception as e:
        pytest.skip(f"Could not connect to {base_url}: {e}")


@pytest.fixture(scope="session")
def compose_file_content() -> str | None:
    """Reads docker-compose.yml from project root if it exists."""
    compose_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "docker-compose.yml"
    )
    if os.path.exists(compose_path):
        with open(compose_path, encoding="utf-8") as f:
            return f.read()
    return None
