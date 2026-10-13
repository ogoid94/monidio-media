"""Adversarial empirical challenge test suite for Milestone M0.2 (Auth & User Management).

Validates:
1. Auto-provisioning atomicity, foreign keys, and defaults (U-4 / AC-4)
2. Partial unique index uq_lists_user_favourites rejection of duplicate favourites (Challenge 3)
3. Case-insensitive email identity across permutations (U-1 / U-4)
4. cf_sub rotation tracking without ID mutation (Challenge 5)
5. Data versioning increments on settings updates and immutability on list ops (AC-8)
6. Disabled account enforcement with HTTP 403 (Challenge 8)
7. Admin role derivation strictly from ADMIN_EMAILS with case-insensitivity (U-5 / AC-6)
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError

from app.core.auth import AuthClaims
from app.core.config import Settings
from app.core.db import Base
from app.users.dependencies import get_current_admin, get_current_user
from app.users.exceptions import UserDisabledError
from app.users.models import List as UserList
from app.users.models import User, UserSettings
from app.users.schemas import UserPreferences, UserSettingsUpdate
from app.users.service import (
    get_or_create_user,
    get_user_favourites_list,
    update_user_settings,
)
from tests.unit.test_users import InMemorySession


class AdversarialTestSession(InMemorySession):
    """Enhanced in-memory session enforcing partial unique indexes and DB constraints."""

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
            elif isinstance(obj, UserList):
                if obj.id is None:
                    obj.id = uuid.uuid4()
                # Partial unique index: uq_lists_user_favourites (user_id, kind)
                # WHERE kind = 'favourites'
                if obj.kind == "favourites":
                    existing_fav = next(
                        (
                            item
                            for item in self.lists
                            if item.user_id == obj.user_id and item.kind == "favourites"
                        ),
                        None,
                    )
                    if existing_fav is not None:
                        raise IntegrityError(
                            "duplicate key value violates unique constraint "
                            "'uq_lists_user_favourites'",
                            {},
                            None,
                        )
                self.lists.append(obj)
                user = self.users.get(obj.user_id)
                if user is not None:
                    if getattr(user, "lists", None) is None:
                        user.lists = []
                    user.lists.append(obj)


@pytest.fixture
def adv_session() -> AdversarialTestSession:
    """Fixture providing adversarial test session with constraint checking."""
    return AdversarialTestSession()


@pytest.fixture
def test_settings() -> Settings:
    """Application settings for user tests."""
    return Settings(
        env="development",
        admin_emails=["admin@example.com", "root@example.com"],
    )


# ---------------------------------------------------------------------------
# Challenge 1 & 2: Auto-Provisioning Atomicity, FK Linking & Defaults
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_challenge_1_and_2_cold_start_atomicity_and_defaults(
    adv_session: AdversarialTestSession,
) -> None:
    """Verify cold start creates User, UserSettings, and Favourites list atomically.

    Verifies exact defaults on all models.
    """
    user = await get_or_create_user(
        adv_session,
        email="challenger@domain.tld",
        cf_sub="cf-sub-unique-123",
        display_name="Challenger",
    )

    # 1. User Entity verification
    assert user is not None
    assert isinstance(user.id, uuid.UUID)
    assert user.email == "challenger@domain.tld"
    assert user.cf_sub == "cf-sub-unique-123"
    assert user.display_name == "Challenger"
    assert user.is_disabled is False
    assert user.data_version == 1
    assert user.created_at is not None
    assert user.last_seen_at is not None

    # 2. Settings Entity & Foreign Key linking
    assert user.settings is not None
    assert user.settings.user_id == user.id
    assert user.settings.timezone == "Europe/Zurich"
    assert user.settings.theme == "system"
    assert user.settings.default_page == "/anime"
    assert user.settings.show_adult is False
    assert user.settings.preferences == UserPreferences().model_dump()

    # 3. Built-in Favourites List & Foreign Key linking
    fav = await get_user_favourites_list(adv_session, user.id)
    assert fav is not None
    assert fav.user_id == user.id
    assert fav.name == "Favourites"
    assert fav.kind == "favourites"
    assert fav.description == "Built-in favourites list"


# ---------------------------------------------------------------------------
# Challenge 3: Partial Unique Index uq_lists_user_favourites Rejection
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_challenge_3_partial_unique_index_rejects_second_favourites(
    adv_session: AdversarialTestSession,
) -> None:
    """Verify that a second list with kind='favourites' is rejected by partial unique index."""
    # First user auto-provisioned (creates built-in favourites list)
    user = await get_or_create_user(
        adv_session,
        email="favtest@example.com",
        cf_sub="fav-sub-001",
    )

    # Attempt to create a second favourites list for the same user
    duplicate_fav = UserList(
        user_id=user.id,
        name="Second Favourites",
        kind="favourites",
    )
    adv_session.add(duplicate_fav)

    with pytest.raises(IntegrityError, match="uq_lists_user_favourites"):
        await adv_session.flush()

    # Verify multiple custom lists for the same user are ALLOWED
    # (partial index only filters favourites)
    custom_list_1 = UserList(
        user_id=user.id,
        name="Custom List 1",
        kind="custom",
    )
    custom_list_2 = UserList(
        user_id=user.id,
        name="Custom List 2",
        kind="custom",
    )
    adv_session.add(custom_list_1)
    adv_session.add(custom_list_2)
    await adv_session.flush()

    custom_lists = [
        item for item in adv_session.lists if item.user_id == user.id and item.kind == "custom"
    ]
    assert len(custom_lists) == 2


def test_challenge_3_declarative_schema_partial_unique_index() -> None:
    """Verify Base.metadata declares uq_lists_user_favourites partial unique index with
    exact where clause.
    """
    lists_table = Base.metadata.tables["lists"]
    index_names = {idx.name for idx in lists_table.indexes}
    assert "uq_lists_user_favourites" in index_names

    fav_idx = next(idx for idx in lists_table.indexes if idx.name == "uq_lists_user_favourites")
    assert fav_idx.unique is True
    # Verify index targets user_id and kind columns
    indexed_columns = [col.name for col in fav_idx.columns]
    assert indexed_columns == ["user_id", "kind"]
    # Verify postgresql_where clause filters for kind = 'favourites'
    where_clause = str(fav_idx.dialect_options["postgresql"]["where"])
    assert "kind = 'favourites'" in where_clause


# ---------------------------------------------------------------------------
# Challenge 4: Case-Insensitive Email Identity
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_challenge_4_case_insensitive_email_permutations(
    adv_session: AdversarialTestSession,
) -> None:
    """Provision with User@Example.COM. Subsequent requests with variations resolve to
    the exact same UUID.
    """
    user1 = await get_or_create_user(
        adv_session,
        email="User@Example.COM",
        cf_sub="sub-initial",
    )
    assert user1.email == "user@example.com"
    initial_id = user1.id

    permutations = [
        "user@example.com",
        "USER@EXAMPLE.COM",
        "   User@Example.COM   ",
        "uSeR@eXaMpLe.CoM",
    ]

    for email_perm in permutations:
        user_resolved = await get_or_create_user(
            adv_session,
            email=email_perm,
            cf_sub="sub-initial",
        )
        assert user_resolved.id == initial_id
        assert user_resolved.email == "user@example.com"

    # Verify no duplicate user records exist in the database
    assert len(adv_session.users) == 1
    assert len(adv_session.users_by_email) == 1


# ---------------------------------------------------------------------------
# Challenge 5: cf_sub Rotation Tracking
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_challenge_5_cf_sub_rotation_without_id_change(
    adv_session: AdversarialTestSession,
) -> None:
    """Same email authenticating with a rotated sub claim updates user.cf_sub without
    changing user.id.
    """
    user = await get_or_create_user(
        adv_session,
        email="rotated@example.com",
        cf_sub="initial-sub-claim-1",
    )
    original_id = user.id
    assert user.cf_sub == "initial-sub-claim-1"

    # Authenticate with rotated sub claim
    updated_user = await get_or_create_user(
        adv_session,
        email="rotated@example.com",
        cf_sub="new-rotated-sub-claim-2",
    )

    assert updated_user.id == original_id
    assert updated_user.cf_sub == "new-rotated-sub-claim-2"
    assert adv_session.committed is True


# ---------------------------------------------------------------------------
# Challenge 6 & 7: Data Versioning Increments and Boundaries
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_challenge_6_user_settings_update_increments_data_version(
    adv_session: AdversarialTestSession,
) -> None:
    """PATCH settings updates increment users.data_version by 1 per modification."""
    user = await get_or_create_user(
        adv_session,
        email="versioner@example.com",
        cf_sub="sub-ver",
    )
    assert user.data_version == 1

    # Modification 1: change theme
    await update_user_settings(
        adv_session,
        user=user,
        update_data=UserSettingsUpdate(theme="dark"),
    )
    assert user.data_version == 2

    # Modification 2: change timezone and default_page
    await update_user_settings(
        adv_session,
        user=user,
        update_data=UserSettingsUpdate(timezone="UTC", default_page="/movies"),
    )
    assert user.data_version == 3

    # Modification 3: empty update does NOT increment data_version
    await update_user_settings(
        adv_session,
        user=user,
        update_data=UserSettingsUpdate(),
    )
    assert user.data_version == 3


@pytest.mark.asyncio
async def test_challenge_7_list_operations_do_not_increment_data_version(
    adv_session: AdversarialTestSession,
) -> None:
    """List creation or queries must NOT increment user.data_version."""
    user = await get_or_create_user(
        adv_session,
        email="listmaker@example.com",
        cf_sub="sub-lm",
    )
    assert user.data_version == 1

    # Query built-in favourites list
    fav = await get_user_favourites_list(adv_session, user.id)
    assert fav is not None
    assert user.data_version == 1

    # Create new custom list
    custom = UserList(user_id=user.id, name="Watch Later Anime", kind="custom")
    adv_session.add(custom)
    await adv_session.commit()

    assert user.data_version == 1


# ---------------------------------------------------------------------------
# Challenge 8: Disabled Account Enforcement (HTTP 403 Forbidden)
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_challenge_8_disabled_account_rejected_with_403(
    adv_session: AdversarialTestSession,
) -> None:
    """Disabled accounts raise UserDisabledError in service and 403 in dependency."""
    user = await get_or_create_user(
        adv_session,
        email="disabled.challenger@example.com",
        cf_sub="sub-banned",
    )
    user.is_disabled = True

    # 1. Service layer raises UserDisabledError
    with pytest.raises(UserDisabledError, match="disabled"):
        await get_or_create_user(
            adv_session,
            email="disabled.challenger@example.com",
            cf_sub="sub-banned",
        )

    # 2. Dependency layer raises HTTP 403 Forbidden
    claims = AuthClaims(email="disabled.challenger@example.com", sub="sub-banned")
    with pytest.raises(HTTPException) as exc_info:
        await get_current_user(claims=claims, session=adv_session)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert "disabled" in exc_info.value.detail.lower()


# ---------------------------------------------------------------------------
# Challenge 9: Admin Role Evaluation & Boundary Enforcement
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_challenge_9_admin_role_evaluation_and_boundaries(
    adv_session: AdversarialTestSession,
    test_settings: Settings,
) -> None:
    """Admin in ADMIN_EMAILS passes get_current_admin; non-admin receives 403 Forbidden."""
    # Test case-insensitivity: admin email in list is admin@example.com
    admin_user = await get_or_create_user(
        adv_session,
        email="Admin@Example.COM",
        cf_sub="admin-sub",
    )
    normal_user = await get_or_create_user(
        adv_session,
        email="regular@example.com",
        cf_sub="reg-sub",
    )

    # Admin check evaluation
    assert test_settings.is_admin(admin_user.email) is True
    assert test_settings.is_admin("ADMIN@EXAMPLE.COM") is True
    assert test_settings.is_admin(normal_user.email) is False
    assert test_settings.is_admin(None) is False
    assert test_settings.is_admin("") is False

    # Dependency check for admin user
    admin_auth = await get_current_admin(current_user=admin_user, settings=test_settings)
    assert admin_auth.id == admin_user.id

    # Dependency check for non-admin user (must raise HTTP 403 Forbidden)
    with pytest.raises(HTTPException) as exc_info:
        await get_current_admin(current_user=normal_user, settings=test_settings)
    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert "Admin access required" in exc_info.value.detail
