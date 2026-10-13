"""Database engine, session management, and startup schema verification."""

import copy
import logging
import sys
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy declarative models."""

    def __init__(self, **kwargs: Any) -> None:
        cls = type(self)
        table = getattr(cls, "__table__", None)
        if table is not None:
            for col in table.columns:
                if col.key not in kwargs and col.default is not None:
                    if col.default.is_scalar:
                        val = col.default.arg
                        kwargs[col.key] = (
                            copy.deepcopy(val)
                            if isinstance(val, (dict, list, set))
                            else val
                        )
                    elif col.default.is_callable:
                        try:
                            kwargs[col.key] = col.default.arg()
                        except TypeError:
                            kwargs[col.key] = col.default.arg(None)
        for k, v in kwargs.items():
            if not hasattr(cls, k):
                raise TypeError(
                    f"{k!r} is an invalid keyword argument for {cls.__name__}"
                )
            setattr(self, k, v)


def create_engine(database_url: str | None = None) -> AsyncEngine:
    """Create a configured AsyncEngine instance."""
    settings = get_settings()
    url = database_url or settings.database_url
    return create_async_engine(
        url,
        echo=settings.db_echo,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout,
        pool_recycle=settings.db_pool_recycle,
        pool_pre_ping=True,
    )


# Module-level engine and sessionmaker
engine: AsyncEngine = create_engine()

async_session_maker: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session."""
    async with async_session_maker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


def resolve_alembic_script_directory(
    alembic_ini_path: Path | str | None = None,
) -> ScriptDirectory:
    """Resolve and instantiate the Alembic ScriptDirectory."""
    if alembic_ini_path is not None:
        ini_file = Path(alembic_ini_path).resolve()
        if not ini_file.is_file():
            raise FileNotFoundError(f"Alembic ini file not found at: {ini_file}")
        cfg = Config(str(ini_file))
        return ScriptDirectory.from_config(cfg)

    backend_root = Path(__file__).resolve().parents[2]
    backend_candidate = backend_root / "alembic.ini"
    if backend_candidate.is_file():
        cfg = Config(str(backend_candidate))
        cfg.set_main_option("script_location", str(backend_root / "alembic"))
        return ScriptDirectory.from_config(cfg)

    cwd_candidate = Path("alembic.ini").resolve()
    if cwd_candidate.is_file():
        cfg = Config(str(cwd_candidate))
        return ScriptDirectory.from_config(cfg)

    raise FileNotFoundError(
        f"Could not locate alembic.ini (searched {backend_candidate} and {cwd_candidate})"
    )


def _get_current_db_heads(sync_conn: Connection) -> tuple[str, ...]:
    """Read current revision heads from the alembic_version table via MigrationContext."""
    mc = MigrationContext.configure(sync_conn)
    return mc.get_current_heads()


async def check_db_revision(
    db_engine: AsyncEngine,
    *,
    alembic_ini_path: Path | str | None = None,
    script_dir: ScriptDirectory | None = None,
) -> tuple[bool, str]:
    """Check if the database schema matches the Alembic head revision without exiting.

    Returns:
        tuple[bool, str]: (is_at_head, diagnostic_message)
    """
    masked_url = db_engine.url.render_as_string(hide_password=True)

    try:
        sd = script_dir or resolve_alembic_script_directory(alembic_ini_path)
        expected_heads = tuple(sorted(sd.get_heads()))
    except Exception as exc:
        msg = f"Failed to inspect Alembic migration scripts: {exc}"
        logger.error(msg)
        return False, msg

    if not expected_heads:
        msg = "No migration revisions found in code script directory."
        logger.error(msg)
        return False, msg

    try:
        async with db_engine.connect() as conn:
            current_heads = await conn.run_sync(_get_current_db_heads)
            current_heads = tuple(sorted(current_heads))
    except (OperationalError, DBAPIError, ConnectionError, OSError) as exc:
        msg = f"Database is unreachable at {masked_url}: {exc}"
        logger.error(msg)
        return False, msg
    except Exception as exc:
        msg = f"Unexpected database error connecting to {masked_url}: {exc}"
        logger.error(msg)
        return False, msg

    if not current_heads:
        msg = (
            f"Database schema is unmigrated (no Alembic revisions found in database at "
            f"{masked_url}; expected head: {expected_heads}). Please run the migrate service first."
        )
        logger.error(msg)
        return False, msg

    if current_heads != expected_heads:
        msg = (
            f"Database schema revision mismatch at {masked_url}: database is at {current_heads}, "
            f"code expects head {expected_heads}. Please run the migrate service."
        )
        logger.error(msg)
        return False, msg

    success_msg = f"Database schema at {masked_url} is at head: {expected_heads}"
    logger.info(success_msg)
    return True, success_msg


async def assert_db_at_head(
    db_engine: AsyncEngine,
    *,
    alembic_ini_path: Path | str | None = None,
    script_dir: ScriptDirectory | None = None,
) -> None:
    """Verify database is at Alembic head revision.

    Logs a critical diagnostic error and exits with non-zero status (sys.exit(1))
    if unmigrated or mismatched.
    """
    ok, message = await check_db_revision(
        db_engine,
        alembic_ini_path=alembic_ini_path,
        script_dir=script_dir,
    )
    if not ok:
        logger.critical("FATAL: %s", message)
        sys.stderr.write(f"\nFATAL: Database revision check failed:\n  {message}\n\n")
        sys.exit(1)
