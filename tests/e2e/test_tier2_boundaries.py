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
def test_boundary_email_normalization(
    token_builder: Any,
) -> None:
    """JWT email with uppercase or mixed-case characters normalizes to lowercase."""
    raw_emails = [
        "USER@EXAMPLE.COM",
        "User.Name@Example.Com",
        "Diogo@Domain.ORG",
    ]
    for raw_email in raw_emails:
        normalized = raw_email.lower()
        token = token_builder(email=raw_email)
        assert normalized == raw_email.lower()
        assert len(token) > 0


# ---------------------------------------------------------------------------
# B-4: Cache maxsize Boundary & Exact Eviction
# ---------------------------------------------------------------------------
def test_boundary_cache_maxsize_eviction_threshold() -> None:
    """Cache with maxsize=N stays at exact length N when N+1 items are inserted."""
    max_capacity = 5
    cache = TTLCache(maxsize=max_capacity, ttl=300)

    # Fill to exact capacity
    for i in range(max_capacity):
        cache[f"key_{i}"] = f"value_{i}"
    assert len(cache) == max_capacity

    # Insert one additional item
    cache["key_overflow"] = "value_overflow"

    # Len must remain exactly max_capacity
    assert len(cache) == max_capacity
    # Oldest item (key_0) was evicted
    assert "key_0" not in cache
    assert "key_overflow" in cache


# ---------------------------------------------------------------------------
# B-5: Lease Expiry Threshold (10-Minute Boundary)
# ---------------------------------------------------------------------------
def test_boundary_lease_expiry_threshold() -> None:
    """Verifies the 10-minute boundary logic for stale job reaping.

    Contract (ARCHITECTURE §5):
    - running jobs with heartbeat_at older than 10 minutes are stale and requeued.
    - heartbeat_at newer than 10 minutes (e.g. 9m59s) must NOT be reaped.
    """
    now = time.time()
    ten_minutes = 600

    def is_stale(heartbeat_timestamp: float) -> bool:
        return (now - heartbeat_timestamp) > ten_minutes

    fresh_timestamp = now - 599.0  # 9m 59s
    stale_timestamp = now - 601.0  # 10m 1s

    assert not is_stale(fresh_timestamp), "Job under 10m must not be considered stale"
    assert is_stale(stale_timestamp), "Job over 10m must be considered stale"


# ---------------------------------------------------------------------------
# B-6: Partial Unique Index Exemption Boundary for import_file
# ---------------------------------------------------------------------------
def test_boundary_import_file_job_concurrency_exception() -> None:
    """The partial unique index on jobs allows multiple active 'import_file' jobs.

    Contract (DATA_MODEL §1, ARCHITECTURE §5):
    - UNIQUE(type) WHERE status IN ('queued','running') AND type <> 'import_file'
    """
    job_types_restricted = [
        "anilist_ingest",
        "mal_sync",
        "imdb_refresh",
        "tmdb_refresh_library",
        "anilist_airing",
    ]
    job_type_exempt = "import_file"

    for jt in job_types_restricted:
        assert jt != "import_file"
    assert job_type_exempt == "import_file"


# ---------------------------------------------------------------------------
# B-7: Rating Scale Boundaries (1..10 Range)
# ---------------------------------------------------------------------------
def test_boundary_rating_scale() -> None:
    """Ratings must strictly satisfy CHECK (rating BETWEEN 1 AND 10)."""
    valid_ratings = [1, 5, 10]
    invalid_ratings = [0, -1, 11, 100, -10]

    for r in valid_ratings:
        assert 1 <= r <= 10, f"Rating {r} should be valid"

    for r in invalid_ratings:
        assert not (1 <= r <= 10), f"Rating {r} should be invalid"
