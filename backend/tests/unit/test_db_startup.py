"""Unit tests for startup DB revision checks and runtime connection configuration."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.db import assert_db_at_head, check_db_revision
from app.main import create_app, lifespan


@pytest.fixture
def mock_script_dir() -> MagicMock:
    """Mock Alembic ScriptDirectory returning single head '0001_m0_scaffold'."""
    script = MagicMock()
    script.get_heads.return_value = ["0001_m0_scaffold"]
    return script


@pytest.fixture
def mock_engine() -> tuple[MagicMock, AsyncMock]:
    """Mock AsyncEngine with an async connection context manager."""
    engine = MagicMock()
    conn = AsyncMock()
    engine.connect.return_value.__aenter__.return_value = conn
    engine.url.render_as_string.return_value = "postgresql+asyncpg://mock:***@localhost/test"
    return engine, conn


@pytest.mark.asyncio
async def test_assert_db_at_head_success(
    mock_engine: tuple[MagicMock, AsyncMock],
    mock_script_dir: MagicMock,
) -> None:
    """DB matches script head: succeeds without exit."""
    engine, conn = mock_engine
    conn.run_sync.return_value = ("0001_m0_scaffold",)

    ok, msg = await check_db_revision(engine, script_dir=mock_script_dir)
    assert ok is True
    assert "is at head" in msg

    # Must complete without calling sys.exit
    await assert_db_at_head(engine, script_dir=mock_script_dir)


@pytest.mark.asyncio
async def test_assert_db_at_head_unmigrated_empty_db(
    mock_engine: tuple[MagicMock, AsyncMock],
    mock_script_dir: MagicMock,
) -> None:
    """DB is empty (no alembic_version rows): exits with code 1."""
    engine, conn = mock_engine
    conn.run_sync.return_value = ()

    ok, msg = await check_db_revision(engine, script_dir=mock_script_dir)
    assert ok is False
    assert "unmigrated" in msg

    with pytest.raises(SystemExit) as exc_info:
        await assert_db_at_head(engine, script_dir=mock_script_dir)
    assert exc_info.value.code == 1


@pytest.mark.asyncio
async def test_assert_db_at_head_revision_mismatch(
    mock_engine: tuple[MagicMock, AsyncMock],
    mock_script_dir: MagicMock,
) -> None:
    """DB has older or different revision: exits with code 1."""
    engine, conn = mock_engine
    conn.run_sync.return_value = ("0000_old_scaffold",)

    ok, msg = await check_db_revision(engine, script_dir=mock_script_dir)
    assert ok is False
    assert "mismatch" in msg

    with pytest.raises(SystemExit) as exc_info:
        await assert_db_at_head(engine, script_dir=mock_script_dir)
    assert exc_info.value.code == 1


@pytest.mark.asyncio
async def test_assert_db_at_head_db_unreachable(
    mock_engine: tuple[MagicMock, AsyncMock],
    mock_script_dir: MagicMock,
) -> None:
    """DB connection refused: exits with code 1."""
    engine, _ = mock_engine
    engine.connect.side_effect = OperationalError("connection refused", {}, None)

    ok, msg = await check_db_revision(engine, script_dir=mock_script_dir)
    assert ok is False
    assert "unreachable" in msg

    with pytest.raises(SystemExit) as exc_info:
        await assert_db_at_head(engine, script_dir=mock_script_dir)
    assert exc_info.value.code == 1


@pytest.mark.asyncio
async def test_assert_db_at_head_no_script_heads(
    mock_engine: tuple[MagicMock, AsyncMock],
) -> None:
    """ScriptDirectory has no revisions: exits with code 1."""
    engine, _ = mock_engine
    empty_script = MagicMock()
    empty_script.get_heads.return_value = []

    ok, msg = await check_db_revision(engine, script_dir=empty_script)
    assert ok is False
    assert "No migration revisions found" in msg

    with pytest.raises(SystemExit) as exc_info:
        await assert_db_at_head(engine, script_dir=empty_script)
    assert exc_info.value.code == 1


def test_settings_database_url_normalization() -> None:
    """Ensure DATABASE_URL normalizes postgres:// and postgresql:// to postgresql+asyncpg://."""
    s1 = Settings(database_url="postgres://user:pass@db:5432/app")
    assert s1.database_url == "postgresql+asyncpg://user:pass@db:5432/app"

    s2 = Settings(database_url="postgresql://user:pass@db:5432/app")
    assert s2.database_url == "postgresql+asyncpg://user:pass@db:5432/app"

    s3 = Settings(database_url="postgresql+asyncpg://user:pass@db:5432/app")
    assert s3.database_url == "postgresql+asyncpg://user:pass@db:5432/app"

    s4 = Settings(database_url="POSTGRESQL://user:pass@db:5432/app")
    assert s4.database_url == "postgresql+asyncpg://user:pass@db:5432/app"

    s5 = Settings(database_url="POSTGRES://user:pass@db:5432/app")
    assert s5.database_url == "postgresql+asyncpg://user:pass@db:5432/app"

    s6 = Settings(database_url="PostgreSQL://user:pass@db:5432/app")
    assert s6.database_url == "postgresql+asyncpg://user:pass@db:5432/app"

    s7 = Settings(database_url="POSTGRESQL+ASYNCPG://user:pass@db:5432/app")
    assert s7.database_url == "postgresql+asyncpg://user:pass@db:5432/app"


def test_settings_admin_emails_normalization() -> None:
    """Ensure ADMIN_EMAILS trims whitespace and lowercases emails."""
    s = Settings(admin_emails="Admin@Example.COM,  Second@test.org  ")
    assert s.admin_emails == ["admin@example.com", "second@test.org"]
    assert s.is_admin("ADMIN@EXAMPLE.COM") is True
    assert s.is_admin("unknown@example.com") is False
    assert s.is_admin(None) is False


def test_settings_dev_auth_rejection_in_production() -> None:
    """Ensure DEV_AUTH_EMAIL is forbidden when ENV=production."""
    with pytest.raises(ValueError, match="forbidden when ENV=production"):
        Settings(env="production", dev_auth_email="dev@example.com")


async def test_app_refuses_to_start_in_production_without_cf_access(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A missing CF_ACCESS_AUD must stop startup instead of weakening JWT checks (U-3)."""
    settings = Settings(
        env="production", cf_access_team_domain="team", cf_access_aud="", dev_auth_email=None
    )
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    with pytest.raises(RuntimeError, match="CF_ACCESS_AUD"):
        async with lifespan(create_app()):
            pass
