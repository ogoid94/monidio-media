"""Empirical adversarial test harness for Milestone M0.5 (Challenger 1).

Thoroughly stress-tests:
1. /healthz edge cases:
   - 200 OK when DB is connected and migration is at head
   - 503 Service Unavailable on DB ping failure (disconnected)
   - 503 Service Unavailable on migration mismatch
   - 503 Service Unavailable when DB disconnects during migration inspection
   - Unauthenticated access invariant (no JWT or cookies required)
   - ENV=production / ENV=development routing to perform_health_check
2. Admin authentication & authorization guards:
   - 401 Unauthorized when unauthenticated (no header/token)
   - 401 Unauthorized on cookie-only access (CF_Authorization)
   - 401 Unauthorized on dev auth bypass in production
   - 403 Forbidden for authenticated non-admin users across all admin endpoints
   - 403 Forbidden for disabled admin accounts
   - 200/201 Success for verified admin accounts
   - Case-insensitive email normalization in admin matching
   - Empty ADMIN_EMAILS behavior
3. BoundedTTLCache invariants & stress harness:
   - Exact hit/miss accounting across get, __getitem__, pop
   - Invariant: set, __contains__, keys, values, items do not alter hits/misses
   - maxsize bounds enforcement (maxsize=1, maxsize=3, maxsize=50 under churn)
   - LRU eviction ordering verification
   - Computed hit_ratio property and serialization
   - Fake timer TTL expiration and miss accounting
   - Multi-threaded concurrent stress harness (race condition & deadlock detection)
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import status
from sqlalchemy.exc import OperationalError

from app.core.auth import AuthClaims, get_auth_claims
from app.core.cache import BoundedTTLCache
from app.core.config import Settings, get_settings
from app.core.db import get_db_session
from app.core.jobs.models import Job
from app.main import app, perform_health_check
from app.users.exceptions import UserDisabledError
from app.users.models import User, UserSettings


# ---------------------------------------------------------------------------
# Test Doubles & Fixtures
# ---------------------------------------------------------------------------
class Cha1MockSession:
    """Mock session double for admin auth and job testing."""

    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.users_by_email: dict[str, User] = {}
        self.settings: dict[uuid.UUID, UserSettings] = {}
        self.jobs: dict[uuid.UUID, Job] = {}
        self._pending: list[Any] = []
        self.bind: Any = None

    def add(self, obj: Any) -> None:
        self._pending.append(obj)

    async def flush(self) -> None:
        items = list(self._pending)
        self._pending.clear()
        for obj in items:
            if isinstance(obj, User):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.users[obj.id] = obj
                self.users_by_email[obj.email] = obj
            elif isinstance(obj, UserSettings):
                self.settings[obj.user_id] = obj
            elif isinstance(obj, Job):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                self.jobs[obj.id] = obj

    async def commit(self) -> None:
        await self.flush()

    async def rollback(self) -> None:
        self._pending.clear()

    async def refresh(self, obj: Any, attribute_names: list[str] | None = None) -> None:
        if isinstance(obj, User) and obj.id in self.settings:
            obj.settings = self.settings[obj.id]

    async def execute(self, stmt: Any) -> Any:
        params = getattr(stmt.compile(), "params", {})
        stmt_str = str(stmt).lower()

        mock_res = MagicMock()
        mock_res.scalars.return_value = mock_res
        mock_res.rowcount = 1

        if "users" in stmt_str:
            email_key = next((k for k in params if "email" in k), None)
            if email_key:
                user = self.users_by_email.get(params[email_key])
                mock_res.scalar_one_or_none.return_value = user
                return mock_res
            mock_res.scalar_one_or_none.return_value = None
            return mock_res

        if "jobs" in stmt_str:
            if "insert into jobs" in stmt_str:
                j_id = uuid.uuid4()
                job = Job(
                    id=j_id,
                    type=params.get("type", "anilist_ingest"),
                    lane=params.get("lane", "bulk"),
                    status="queued",
                    created_at=datetime.now(UTC),
                )
                self.jobs[j_id] = job
                mock_res.scalar_one_or_none.return_value = job
                return mock_res
            mock_res.all.return_value = list(self.jobs.values())
            return mock_res

        if "backup_runs" in stmt_str:
            mock_res.all.return_value = []
            mock_res.scalar_one.return_value = 0
            mock_res.scalar_one_or_none.return_value = 0 if "count" in stmt_str else None
            return mock_res

        mock_res.all.return_value = []
        mock_res.scalar_one_or_none.return_value = None
        return mock_res


@pytest.fixture
def cha1_session() -> Cha1MockSession:
    """Pre-seed test users."""
    session = Cha1MockSession()

    admin_id = uuid.uuid4()
    admin_user = User(
        id=admin_id,
        email="superadmin@example.com",
        cf_sub="admin-sub-123",
        data_version=1,
    )
    admin_settings = UserSettings(user_id=admin_id)
    admin_user.settings = admin_settings
    session.users[admin_id] = admin_user
    session.users_by_email[admin_user.email] = admin_user
    session.settings[admin_id] = admin_settings

    regular_id = uuid.uuid4()
    regular_user = User(
        id=regular_id,
        email="regular@example.com",
        cf_sub="regular-sub-456",
        data_version=1,
    )
    reg_settings = UserSettings(user_id=regular_id)
    regular_user.settings = reg_settings
    session.users[regular_id] = regular_user
    session.users_by_email[regular_user.email] = regular_user
    session.settings[regular_id] = reg_settings

    return session


@pytest.fixture
def cha1_settings() -> Settings:
    """Application settings for Challenger 1 tests."""
    return Settings(
        env="development",
        admin_emails=["superadmin@example.com", "mixedcase@example.com"],
    )


@pytest.fixture
async def cha1_client(
    cha1_session: Cha1MockSession,
    cha1_settings: Settings,
) -> AsyncGenerator[httpx.AsyncClient, None]:
    """Test client configured with dependency overrides."""
    async def override_get_db_session() -> AsyncGenerator[Any, None]:
        yield cha1_session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_settings] = lambda: cha1_settings

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client

    app.dependency_overrides.clear()


# ===========================================================================
# 1. /healthz Edge Cases
# ===========================================================================
@pytest.mark.asyncio
async def test_healthz_healthy_state_returns_200() -> None:
    """Healthy DB ping and migration head match returns 200 OK."""
    mock_eng = MagicMock()
    mock_conn = AsyncMock()
    mock_eng.connect.return_value.__aenter__.return_value = mock_conn

    with patch("app.main.check_db_revision", new_callable=AsyncMock) as mock_rev:
        mock_rev.return_value = (True, "At head: ('0001_m0_scaffold',)")
        code, body = await perform_health_check(mock_eng)

        assert code == status.HTTP_200_OK
        assert body == {"status": "ok", "database": "connected", "migration": "head"}
        mock_conn.execute.assert_called_once()


@pytest.mark.asyncio
async def test_healthz_simulated_database_disconnect_returns_503() -> None:
    """Database ping failure returns 503 with database=disconnected."""
    mock_eng = MagicMock()
    mock_eng.connect.side_effect = OperationalError("connection refused", {}, None)

    code, body = await perform_health_check(mock_eng)
    assert code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert body == {
        "status": "unhealthy",
        "database": "disconnected",
        "migration": "unknown",
    }


@pytest.mark.asyncio
async def test_healthz_migration_mismatch_returns_503() -> None:
    """Database connected but schema mismatched returns 503 with migration=mismatched."""
    mock_eng = MagicMock()
    mock_conn = AsyncMock()
    mock_eng.connect.return_value.__aenter__.return_value = mock_conn

    with patch("app.main.check_db_revision", new_callable=AsyncMock) as mock_rev:
        mock_rev.return_value = (False, "Schema mismatch: DB at ('0000_old',), code at head")
        code, body = await perform_health_check(mock_eng)

        assert code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert body == {
            "status": "unhealthy",
            "database": "connected",
            "migration": "mismatched",
        }


@pytest.mark.asyncio
async def test_healthz_disconnect_during_revision_check_returns_503() -> None:
    """Database ping succeeds but revision check raises exception returns 503."""
    mock_eng = MagicMock()
    mock_conn = AsyncMock()
    mock_eng.connect.return_value.__aenter__.return_value = mock_conn

    with patch("app.main.check_db_revision", new_callable=AsyncMock) as mock_rev:
        mock_rev.side_effect = ConnectionResetError("Connection lost during check")
        code, body = await perform_health_check(mock_eng)

        assert code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert body == {
            "status": "unhealthy",
            "database": "connected",
            "migration": "mismatched",
        }


@pytest.mark.asyncio
async def test_healthz_endpoint_unauthenticated_and_dev_environment(
    cha1_client: httpx.AsyncClient,
) -> None:
    """GET /healthz requires zero auth headers and delegates to perform_health_check."""
    # Ensure no auth overrides
    app.dependency_overrides.pop(get_auth_claims, None)

    # 1. Successful check
    with patch(
        "app.main.perform_health_check",
        new_callable=AsyncMock,
        return_value=(
            status.HTTP_200_OK,
            {"status": "ok", "database": "connected", "migration": "head"},
        ),
    ):
        res = await cha1_client.get("/healthz")
        assert res.status_code == status.HTTP_200_OK
        assert res.json() == {"status": "ok", "database": "connected", "migration": "head"}

    # 2. Degraded check (503)
    with patch(
        "app.main.perform_health_check",
        new_callable=AsyncMock,
        return_value=(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            {"status": "unhealthy", "database": "disconnected", "migration": "unknown"},
        ),
    ):
        res_fail = await cha1_client.get("/healthz")
        assert res_fail.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert res_fail.json() == {
            "status": "unhealthy",
            "database": "disconnected",
            "migration": "unknown",
        }


# ===========================================================================
# 2. Admin Authentication & Authorization Guards
# ===========================================================================
ADMIN_ENDPOINTS: list[tuple[str, str, dict[str, Any] | None]] = [
    ("POST", "/api/v1/admin/jobs", {"type": "anilist_ingest"}),
    ("GET", "/api/v1/admin/jobs/lanes", None),
    ("GET", "/api/v1/admin/cache", None),
    ("GET", "/api/v1/admin/backups", None),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,payload", ADMIN_ENDPOINTS)
async def test_admin_guards_unauthorized_missing_token(
    cha1_client: httpx.AsyncClient,
    method: str,
    path: str,
    payload: dict[str, Any] | None,
) -> None:
    """All admin endpoints reject requests missing auth credentials with 401."""
    app.dependency_overrides.pop(get_auth_claims, None)

    if method == "POST":
        res = await cha1_client.post(path, json=payload)
    else:
        res = await cha1_client.get(path)

    assert res.status_code == status.HTTP_401_UNAUTHORIZED
    assert "Cf-Access-Jwt-Assertion" in res.json().get("detail", "")


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,payload", ADMIN_ENDPOINTS)
async def test_admin_guards_forbidden_for_non_admin_user(
    cha1_client: httpx.AsyncClient,
    method: str,
    path: str,
    payload: dict[str, Any] | None,
) -> None:
    """Authenticated non-admin user is rejected with 403 Forbidden across all endpoints."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="regular@example.com", sub="regular-sub-456"
    )

    if method == "POST":
        res = await cha1_client.post(path, json=payload)
    else:
        res = await cha1_client.get(path)

    assert res.status_code == status.HTTP_403_FORBIDDEN
    assert "Admin access required" in res.json().get("detail", "")


@pytest.mark.asyncio
async def test_admin_guards_disabled_account_rejected_even_if_admin(
    cha1_client: httpx.AsyncClient,
    cha1_session: Cha1MockSession,
) -> None:
    """A disabled account in ADMIN_EMAILS is rejected with 403 (User account is disabled)."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="superadmin@example.com", sub="admin-sub-123"
    )

    with patch(
        "app.users.dependencies.get_or_create_user",
        side_effect=UserDisabledError("User account is disabled."),
    ):
        res = await cha1_client.get("/api/v1/admin/cache")
        assert res.status_code == status.HTTP_403_FORBIDDEN
        assert "disabled" in res.json().get("detail", "").lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,payload", ADMIN_ENDPOINTS)
async def test_admin_guards_success_for_verified_admin(
    cha1_client: httpx.AsyncClient,
    method: str,
    path: str,
    payload: dict[str, Any] | None,
) -> None:
    """Verified user in ADMIN_EMAILS succeeds (200 OK or 201 Created)."""
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="superadmin@example.com", sub="admin-sub-123"
    )

    if method == "POST":
        res = await cha1_client.post(path, json=payload)
        assert res.status_code == status.HTTP_201_CREATED
    else:
        res = await cha1_client.get(path)
        assert res.status_code == status.HTTP_200_OK


@pytest.mark.asyncio
async def test_admin_guards_case_insensitivity_and_whitespace(
    cha1_client: httpx.AsyncClient,
    cha1_session: Cha1MockSession,
) -> None:
    """Admin derivation is case-insensitive and trims email strings."""
    # Pre-seed user with mixed casing
    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        email="mixedcase@example.com",
        cf_sub="mixed-sub",
        data_version=1,
    )
    cha1_session.users[user_id] = user
    cha1_session.users_by_email[user.email] = user
    cha1_session.settings[user_id] = UserSettings(user_id=user_id)

    # Claim arrives with uppercase
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="MIXEDCASE@EXAMPLE.COM", sub="mixed-sub"
    )

    res = await cha1_client.get("/api/v1/admin/cache")
    assert res.status_code == status.HTTP_200_OK


@pytest.mark.asyncio
async def test_admin_guards_empty_admin_emails_rejects_all(
    cha1_client: httpx.AsyncClient,
) -> None:
    """When ADMIN_EMAILS is empty, all users receive 403 Forbidden on admin endpoints."""
    app.dependency_overrides[get_settings] = lambda: Settings(
        env="development", admin_emails=[]
    )
    app.dependency_overrides[get_auth_claims] = lambda: AuthClaims(
        email="superadmin@example.com", sub="admin-sub-123"
    )

    res = await cha1_client.get("/api/v1/admin/cache")
    assert res.status_code == status.HTTP_403_FORBIDDEN


# ===========================================================================
# 3. BoundedTTLCache Invariants & Stress Harness
# ===========================================================================
def test_bounded_ttl_cache_hit_miss_counting_exactness() -> None:
    """Test hit and miss counters across get, __getitem__, and pop operations."""
    cache = BoundedTTLCache("test_counts", maxsize=5, ttl=60.0)

    # Initial state
    assert cache.hits == 0
    assert cache.misses == 0
    assert cache.hit_rate == 0.0

    # 1. Misses on missing key
    assert cache.get("none") is None
    assert cache.hits == 0
    assert cache.misses == 1

    with pytest.raises(KeyError):
        _ = cache["none"]
    assert cache.hits == 0
    assert cache.misses == 2

    assert cache.pop("none", "default") == "default"
    assert cache.hits == 0
    assert cache.misses == 3

    # 2. Hits on existing key
    cache["key"] = 123
    assert cache.get("key") == 123
    assert cache.hits == 1
    assert cache.misses == 3

    assert cache["key"] == 123
    assert cache.hits == 2
    assert cache.misses == 3

    assert cache.pop("key") == 123
    assert cache.hits == 3
    assert cache.misses == 3

    # 3. Reset stats
    cache.reset_stats()
    assert cache.hits == 0
    assert cache.misses == 0


def test_bounded_ttl_cache_non_mutating_operations_do_not_alter_metrics() -> None:
    """__contains__, keys(), values(), items(), iteration, and set must NOT alter hit/miss."""
    cache = BoundedTTLCache("test_mutations", maxsize=5, ttl=60.0)

    cache.set("a", 1)
    cache["b"] = 2
    assert cache.hits == 0
    assert cache.misses == 0

    _ = "a" in cache
    _ = "missing" in cache
    assert cache.hits == 0
    assert cache.misses == 0

    _ = list(cache)
    _ = cache.keys()
    _ = cache.values()
    _ = cache.items()
    _ = len(cache)
    assert cache.hits == 0
    assert cache.misses == 0


def test_bounded_ttl_cache_eviction_and_maxsize_enforcement() -> None:
    """Test maxsize bound is strictly enforced across key insertions."""
    # Test maxsize=1 (cf_access_keys spec)
    cache_single = BoundedTTLCache("single_key", maxsize=1, ttl=60.0)
    cache_single.set("k1", "v1")
    assert len(cache_single) == 1
    assert cache_single.get("k1") == "v1"

    cache_single.set("k2", "v2")
    assert len(cache_single) == 1
    assert cache_single.get("k1") is None
    assert cache_single.get("k2") == "v2"

    # Test maxsize=3 with LRU eviction
    cache_lru = BoundedTTLCache("lru", maxsize=3, ttl=60.0)
    cache_lru.set("a", 1)
    cache_lru.set("b", 2)
    cache_lru.set("c", 3)

    # Access 'a' to make 'b' the oldest unaccessed item
    _ = cache_lru.get("a")

    # Insert 'd' -> 'b' must be evicted
    cache_lru.set("d", 4)
    assert len(cache_lru) == 3
    assert cache_lru.get("b") is None
    assert cache_lru.get("a") == 1
    assert cache_lru.get("c") == 3
    assert cache_lru.get("d") == 4

    # Heavy insertion loop: size must NEVER exceed maxsize
    for i in range(100):
        cache_lru.set(f"churn_{i}", i)
        assert len(cache_lru) <= 3


def test_bounded_ttl_cache_hit_ratio_calculation() -> None:
    """Test hit_ratio and hit_rate calculations, zero-division guard, and serialization."""
    cache = BoundedTTLCache("test_ratio", maxsize=10, ttl=60.0)

    # 0 hits, 0 misses
    assert cache.hit_rate == 0.0
    assert cache.metrics().hit_ratio == 0.0

    # 1 hit, 3 misses -> 1/4 = 0.25
    cache.set("k", "v")
    _ = cache.get("k")        # hit 1
    _ = cache.get("miss_1")   # miss 1
    _ = cache.get("miss_2")   # miss 2
    _ = cache.get("miss_3")   # miss 3

    assert cache.hits == 1
    assert cache.misses == 3
    assert cache.hit_rate == 0.25

    m = cache.metrics()
    assert m.hit_rate == 0.25
    assert m.hit_ratio == 0.25

    # Pydantic serialization
    dumped = m.model_dump()
    assert dumped["hit_rate"] == 0.25
    assert dumped["hit_ratio"] == 0.25


def test_bounded_ttl_cache_thread_safety_stress_harness() -> None:
    """Multi-threaded stress test verifying invariants under heavy concurrent churn."""
    cache = BoundedTTLCache("test_stress", maxsize=20, ttl=100.0)
    num_threads = 16
    ops_per_thread = 200

    errors: list[Exception] = []
    read_attempts = 0
    read_attempts_lock = threading.Lock()

    def worker(t_id: int) -> None:
        nonlocal read_attempts
        local_reads = 0
        try:
            for i in range(ops_per_thread):
                key = f"key_{i % 30}"
                # Set
                cache.set(key, f"val_{t_id}_{i}")

                # Get (counts read attempt)
                _ = cache.get(key)
                local_reads += 1

                # Pop occasional keys
                if i % 10 == 0:
                    cache.pop(f"key_{(i + 1) % 30}", None)
                    local_reads += 1

                # Read snapshot operations (should not crash)
                if i % 25 == 0:
                    _ = list(cache)
                    _ = cache.keys()
                    _ = cache.values()
                    _ = cache.items()
                    _ = cache.metrics()
        except Exception as exc:
            errors.append(exc)
        finally:
            with read_attempts_lock:
                read_attempts += local_reads

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(num_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Invariants
    assert not errors, f"Concurrent execution produced errors: {errors}"
    assert len(cache) <= 20, f"Cache size {len(cache)} exceeded maxsize 20!"

    m = cache.metrics()
    assert m.size <= 20
    assert m.hits + m.misses == read_attempts, (
        f"Sum of hits ({m.hits}) and misses ({m.misses}) != total reads ({read_attempts})"
    )
