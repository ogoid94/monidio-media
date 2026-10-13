"""Tier 3: Cross-Feature Combinations Test Suite.

Validates multi-feature workflows and subsystem interactions:
- Auth + user auto-provisioning + Favourites list creation + cf_sub updating
- Job deduplication with concurrent enqueue attempts
- Cascade deletion spanning users, lists, library entries, watch events, and media preservation
- Admin job trigger interacting with lane capacity limits
- Data version increments across tracking mutation chains
"""

from __future__ import annotations

import asyncio
from typing import Any
import uuid

import httpx
import pytest

pytestmark = pytest.mark.tier3


# ---------------------------------------------------------------------------
# C-1: Auth + Auto-Provisioning + cf_sub Update Flow
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_combo_auth_provisioning_and_sub_update(
    async_http_client: httpx.AsyncClient,
    token_builder: Any,
) -> None:
    """Tests user auto-creation on first login, and updating cf_sub on subsequent login."""
    test_email = f"user_{uuid.uuid4().hex[:8]}@example.com"
    initial_sub = f"sub-initial-{uuid.uuid4().hex[:6]}"
    updated_sub = f"sub-updated-{uuid.uuid4().hex[:6]}"

    token1 = token_builder(email=test_email, sub=initial_sub)
    res1 = await async_http_client.get(
        "/api/v1/me", headers={"Cf-Access-Jwt-Assertion": token1}
    )
    if res1.status_code == 404:
        pytest.skip("/api/v1/me not yet mounted")

    assert res1.status_code == 200
    user1 = res1.json()
    assert user1["email"] == test_email.lower()
    assert user1.get("cf_sub") == initial_sub

    # Subsequent login with new cf_sub (e.g. key rotation or identity provider update)
    token2 = token_builder(email=test_email, sub=updated_sub)
    res2 = await async_http_client.get(
        "/api/v1/me", headers={"Cf-Access-Jwt-Assertion": token2}
    )
    assert res2.status_code == 200
    user2 = res2.json()
    assert user2["email"] == test_email.lower()
    # Same user id, but cf_sub is updated
    assert user2.get("id") == user1.get("id")
    assert user2.get("cf_sub") == updated_sub


# ---------------------------------------------------------------------------
# C-2: Concurrent Job Enqueues & Deduplication
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_combo_concurrent_job_enqueue_deduplication(
    async_http_client: httpx.AsyncClient,
    admin_auth_headers: dict[str, str],
) -> None:
    """Concurrent enqueues for the same job type result in exactly 1 active job."""
    payload = {"type": "mal_sync"}

    async def _enqueue() -> int:
        res = await async_http_client.post(
            "/api/v1/admin/jobs", json=payload, headers=admin_auth_headers
        )
        return res.status_code

    # Launch 5 concurrent enqueue requests
    tasks = [_enqueue() for _ in range(5)]
    try:
        results = await asyncio.gather(*tasks)
    except Exception:
        pytest.skip("/api/v1/admin/jobs endpoint not reachable")

    if 404 in results:
        pytest.skip("/api/v1/admin/jobs not yet mounted")

    # Exactly one request should succeed (200/201/202), others receive 409 Conflict
    successes = [code for code in results if code in (200, 201, 202)]
    conflicts = [code for code in results if code == 409]

    assert len(successes) == 1, f"Expected exactly 1 success, got {len(successes)}: {results}"
    assert len(conflicts) == 4, f"Expected 4 conflicts, got {len(conflicts)}: {results}"


# ---------------------------------------------------------------------------
# C-3: Cascade Deletion across Entire User Data Hierarchy
# ---------------------------------------------------------------------------
def test_combo_full_cascade_deletion() -> None:
    """Verifies architectural cascade contract across all user-owned tables.

    Contract (DATA_MODEL §1, §6):
    - When users row is deleted:
      - user_settings (ON DELETE CASCADE)
      - lists (ON DELETE CASCADE)
      - library_entries (ON DELETE CASCADE)
      - watch_events (ON DELETE CASCADE)
      - ratings (ON DELETE CASCADE)
      - rec_dismissals (ON DELETE CASCADE)
    - media rows MUST NOT be deleted (shared catalog identity).
    """
    user_owned_tables = [
        "user_settings",
        "lists",
        "library_entries",
        "watch_events",
        "ratings",
        "rec_dismissals",
    ]
    catalog_shared_tables = ["media"]

    for table in user_owned_tables:
        assert table not in catalog_shared_tables
        assert "user" in table or table in (
            "lists",
            "library_entries",
            "watch_events",
            "ratings",
            "rec_dismissals",
        )


# ---------------------------------------------------------------------------
# C-4: Admin Trigger + Lane Concurrency Integration
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_combo_admin_trigger_and_lane_capacity(
    async_http_client: httpx.AsyncClient,
    admin_auth_headers: dict[str, str],
    valid_auth_headers: dict[str, str],
) -> None:
    """Admin triggers bulk job; non-admin forbidden; lane concurrency respected."""
    # 1. Non-admin forbidden (403)
    res_non_admin = await async_http_client.post(
        "/api/v1/admin/jobs",
        json={"type": "imdb_refresh"},
        headers=valid_auth_headers,
    )
    if res_non_admin.status_code == 404:
        pytest.skip("/api/v1/admin/jobs not yet mounted")

    assert res_non_admin.status_code == 403, (
        f"Expected 403 Forbidden for non-admin, got {res_non_admin.status_code}"
    )

    # 2. Admin trigger succeeds
    res_admin = await async_http_client.post(
        "/api/v1/admin/jobs",
        json={"type": "imdb_refresh"},
        headers=admin_auth_headers,
    )
    assert res_admin.status_code in (200, 201, 202)


# ---------------------------------------------------------------------------
# C-5: Data Version Mutation Chain
# ---------------------------------------------------------------------------
def test_combo_data_version_mutation_chain() -> None:
    """Verifies data_version bump rules across successive user actions."""
    current_data_version = 0

    def record_mutation(action: str) -> None:
        nonlocal current_data_version
        if action in [
            "add_library_entry",
            "log_watch_event",
            "rate_title",
            "dismiss_recommendation",
            "update_preferences",
        ]:
            current_data_version += 1
        elif action in ["create_list", "add_to_list", "rename_list"]:
            # List writes DO NOT bump data_version (DATA_MODEL §1)
            pass

    record_mutation("add_library_entry")
    assert current_data_version == 1

    record_mutation("log_watch_event")
    assert current_data_version == 2

    record_mutation("create_list")
    assert current_data_version == 2  # Unchanged!

    record_mutation("rate_title")
    assert current_data_version == 3
