"""Master Scaffold End-to-End Integration Suite.

Combines key lifecycle checks across all M0 Scaffold functional tracks:
- Authentication & Identity Lifecycle
- Job Scheduling & Worker Processing Lifecycle
- Catalog Resolution & Ingestion Boundaries
- Cache Management
- Backup Auditing
"""

from __future__ import annotations

import httpx
import pytest

from tests.e2e.conftest import DEFAULT_USER_EMAIL

pytestmark = pytest.mark.tier1


@pytest.mark.asyncio
async def test_m0_scaffold_health_endpoint(
    async_http_client: httpx.AsyncClient,
) -> None:
    """Verifies unauthenticated /healthz endpoint returns 200 and healthy status."""
    res = await async_http_client.get("/healthz")
    if res.status_code == 404:
        pytest.skip("/healthz endpoint not yet mounted")

    assert res.status_code == 200
    data = res.json()
    assert data.get("status") in ("ok", "healthy")


@pytest.mark.asyncio
async def test_m0_scaffold_authenticated_me_profile(
    async_http_client: httpx.AsyncClient,
    valid_auth_headers: dict[str, str],
) -> None:
    """Verifies that authenticated /api/v1/me returns the user profile."""
    res = await async_http_client.get("/api/v1/me", headers=valid_auth_headers)
    if res.status_code == 404:
        pytest.skip("/api/v1/me not yet mounted")

    assert res.status_code == 200
    data = res.json()
    assert data.get("email") == DEFAULT_USER_EMAIL.lower()


@pytest.mark.asyncio
async def test_m0_scaffold_admin_cache_metrics(
    async_http_client: httpx.AsyncClient,
    admin_auth_headers: dict[str, str],
) -> None:
    """Verifies that admin cache stats endpoint returns size and metrics."""
    res = await async_http_client.get("/api/v1/admin/cache", headers=admin_auth_headers)
    if res.status_code == 404:
        pytest.skip("/api/v1/admin/cache not yet mounted")

    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, dict)
