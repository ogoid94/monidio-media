"""Tier 2: Boundary & Corner Cases Test Suite.

Validates boundary conditions, extreme values, and adversarial edge cases:
- Empty, whitespace-only, and malformed JWT assertion headers
- Case-insensitivity and normalization of user email identity
- Exact cache maxsize boundary and eviction threshold
- Lease expiry threshold (10-minute stale boundary)
- Partial unique index exemption boundary for import_file
- Rating boundaries (1..10 range checks)
"""

from __future__ import annotations

import time
from typing import Any

from cachetools import TTLCache
import httpx
import pytest

pytestmark = pytest.mark.tier2


# ---------------------------------------------------------------------------
# B-1: Empty and Whitespace JWT Tokens
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("empty_val", ["", "   ", "\t", "\n", " \t \n "])
async def test_boundary_empty_and_whitespace_jwt_token(
    async_http_client: httpx.AsyncClient,
    empty_val: str,
) -> None:
    """Empty or whitespace-only Cf-Access-Jwt-Assertion headers return 401."""
    headers = {"Cf-Access-Jwt-Assertion": empty_val}
    res = await async_http_client.get("/api/v1/me", headers=headers)
    if res.status_code == 404:
        pytest.skip("/api/v1/me not yet mounted")
    assert res.status_code == 401, f"Expected 401 for whitespace token '{empty_val}', got {res.status_code}"


# ---------------------------------------------------------------------------
# B-2: Malformed JWT Structure
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "malformed_token",
    [
        "not-a-jwt",
        "header_only",
        "header.payload",  # Missing signature segment (2 segments)
        "header.payload.signature.extra",  # 4 segments
        "....",
        "eyJhbGciOiJSUzI1NiJ9.invalid-base64.signature",
    ],
)
async def test_boundary_malformed_jwt_structure(
    async_http_client: httpx.AsyncClient,
    malformed_token: str,
) -> None:
    """Malformed tokens without 3 valid base64url segments return 401."""
    headers = {"Cf-Access-Jwt-Assertion": malformed_token}
    res = await async_http_client.get("/api/v1/me", headers=headers)
    if res.status_code == 404:
        pytest.skip("/api/v1/me not yet mounted")
    assert res.status_code == 401, f"Expected 401 for malformed token '{malformed_token}', got {res.status_code}"


# ---------------------------------------------------------------------------
# B-3: Email Case Insensitivity and Normalization
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_boundary_email_normalization(
    async_http_client: httpx.AsyncClient,
    token_builder: Any,
) -> None:
    """B-3: Mixed-case JWT emails normalize to a single lowercase user record via /api/v1/me."""
    token_upper = token_builder(email="Mixed.User@Example.COM", sub="sub-norm-1")
    res1 = await async_http_client.get(
        "/api/v1/me", headers={"Cf-Access-Jwt-Assertion": token_upper}
    )
    assert res1.status_code == 200
    assert res1.json()["email"] == "mixed.user@example.com"


# ---------------------------------------------------------------------------
# B-4: Cache maxsize Boundary & Exact Eviction
# ---------------------------------------------------------------------------
def test_boundary_cache_maxsize_eviction_threshold() -> None:
    """B-4: Real BoundedTTLCache with maxsize=5 evicts LRU item on 6th insert."""
    from app.core.cache import BoundedTTLCache

    cache = BoundedTTLCache("b4_cache", maxsize=5, ttl=300.0)
    for i in range(5):
        cache.set(f"key_{i}", f"value_{i}")
    assert len(cache) == 5

    cache.set("key_overflow", "value_overflow")
    assert len(cache) == 5
    assert cache.get("key_0") is None
    assert cache.get("key_overflow") == "value_overflow"


# ---------------------------------------------------------------------------
# B-5: Lease Expiry Threshold (10-Minute Boundary)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_boundary_lease_expiry_threshold() -> None:
    """B-5: Real reap_stale_jobs spares 599s-old heartbeat and reaps 601s-old heartbeat."""
    from datetime import UTC, datetime, timedelta
    import uuid
    from app.core.jobs import Job, JobStatus, JobType, Lane, reap_stale_jobs
    from tests.e2e.conftest import E2EInMemorySession

    session = E2EInMemorySession()
    now = datetime.now(UTC)
    fresh_job = Job(
        id=uuid.uuid4(),
        type=JobType.ANILIST_INGEST.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=now - timedelta(seconds=599),
        lease_token=uuid.uuid4(),
    )
    stale_job = Job(
        id=uuid.uuid4(),
        type=JobType.MAL_SYNC.value,
        lane=Lane.BULK.value,
        status=JobStatus.RUNNING.value,
        attempts=1,
        heartbeat_at=now - timedelta(seconds=601),
        lease_token=uuid.uuid4(),
    )
    session.jobs[fresh_job.id] = fresh_job
    session.jobs[stale_job.id] = stale_job

    requeued, failed = await reap_stale_jobs(
        session, stale_threshold_seconds=600, now=now  # type: ignore[arg-type]
    )
    assert requeued == 1
    assert failed == 0
    assert fresh_job.status == JobStatus.RUNNING.value
    assert stale_job.status == JobStatus.QUEUED.value


# ---------------------------------------------------------------------------
# B-6: Partial Unique Index Exemption Boundary for import_file
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_boundary_import_file_job_concurrency_exception() -> None:
    """B-6: Real enqueue_job allows multiple concurrent 'import_file' jobs."""
    from app.core.jobs import JobType, enqueue_job
    from tests.e2e.conftest import E2EInMemorySession

    session = E2EInMemorySession()
    j1 = await enqueue_job(session, JobType.IMPORT_FILE, payload={"file": "a.zip"})  # type: ignore[arg-type]
    j2 = await enqueue_job(session, JobType.IMPORT_FILE, payload={"file": "b.zip"})  # type: ignore[arg-type]
    assert j1.id != j2.id
    assert len(session.jobs) == 2


# ---------------------------------------------------------------------------
# B-7: Rating Scale Boundaries (1..10 Range)
# ---------------------------------------------------------------------------
def test_boundary_rating_scale() -> None:
    """B-7: RatingUpsertRequest enforces 1..10 range via Pydantic validation."""
    import uuid
    from pydantic import ValidationError
    from app.tracking.schemas import RatingUpsertRequest

    mid = uuid.uuid4()
    for valid in (1, 5, 10):
        req = RatingUpsertRequest(media_id=mid, rating=valid)
        assert req.rating == valid

    for invalid in (0, -1, 11, 100):
        with pytest.raises(ValidationError):
            RatingUpsertRequest(media_id=mid, rating=invalid)
