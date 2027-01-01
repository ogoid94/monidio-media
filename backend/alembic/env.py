import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.anime.models import (
    AniBridgeDatasetMeta,
    AniBridgeMapping,
    AnimeEntry,
    AnimeRecommendation,
    AnimeRelation,
    AnimeTag,
    MalStat,
)
from app.boardgames.models import BoardGame
from app.books.models import Book
from app.catalog.models import Media
from app.core.app_settings import AppSettings
from app.core.backup.models import BackupRun
from app.core.config import get_settings
from app.core.db import Base
from app.core.jobs.models import Job
from app.games.models import Game
from app.imports.models import ImportRun, UserSourceSync
from app.ingestion.models import IngestionRun
from app.screen.models import (
    Episode,
    ImdbEpisode,
    ImdbRating,
    ImdbTitle,
    ImdbTmdbMap,
    Movie,
    Season,
    Show,
    TmdbExternal,
    TmdbOverride,
)
from app.sync.models import SyncConnection, SyncItem
from app.tracking.models import LibraryEntry, ListItem, Rating, WatchEvent
from app.users.models import List, User, UserSettings

# Explicitly reference imported models to populate Base.metadata
_models = (
    AppSettings,
    AniBridgeDatasetMeta,
    AniBridgeMapping,
    AnimeEntry,
    AnimeRecommendation,
    AnimeRelation,
    AnimeTag,
    MalStat,
    IngestionRun,
    Media,
    Book,
    BoardGame,
    Game,
    BackupRun,
    Job,
    Movie,
    Show,
    Season,
    Episode,
    TmdbOverride,
    TmdbExternal,
    ImdbRating,
    ImdbTitle,
    ImdbEpisode,
    ImdbTmdbMap,
    LibraryEntry,
    WatchEvent,
    Rating,
    ListItem,
    List,
    User,
    UserSettings,
    ImportRun,
    UserSourceSync,
    SyncConnection,
    SyncItem,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

configured_url = config.get_main_option("sqlalchemy.url")
if not configured_url:
    settings = get_settings()
    configured_url = settings.database_url

if configured_url.startswith("postgresql://"):
    configured_url = configured_url.replace("postgresql://", "postgresql+asyncpg://", 1)
elif configured_url.startswith("postgres://"):
    configured_url = configured_url.replace("postgres://", "postgresql+asyncpg://", 1)

config.set_main_option("sqlalchemy.url", configured_url)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        output_buffer=getattr(context.config, "output_buffer", None) or context.config.stdout,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    section = dict(config.get_section(config.config_ini_section, {}) or {})
    section["sqlalchemy.url"] = config.get_main_option("sqlalchemy.url")
    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
