"""One sync run of one connected account (SY-1 to SY-8)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.anibridge import AniBridgeDatasetMeta, AniBridgeMapping
from app.core.errors import DomainError
from app.screen.service import TmdbApiClient
from app.sync.accounts import Account, NuvioAccount, StremioAccount
from app.sync.cinemeta import CinemetaClient
from app.sync.ledger import ConnectionChangedError, Ledger
from app.sync.models import SyncConnection
from app.sync.nuvio import NuvioClient, Tokens
from app.sync.pull import Puller
from app.sync.push import Pusher
from app.sync.remote import SignedOutError
from app.sync.stremio import StremioClient

logger = logging.getLogger(__name__)

SYNC_INTERVAL = timedelta(minutes=30)
#: How often titles without a match are looked up again
FULL_SYNC_INTERVAL = timedelta(hours=24)
#: The first sync starts before the anime mappings have been loaded
WAIT_FOR_MAPPINGS = timedelta(minutes=5)
HTTP_TIMEOUT = httpx.Timeout(20.0, connect=5.0)

#: Nothing to sync until the user has done something
NEEDS_USER = ("signed_out", "choose_profile")

type Maker = async_sessionmaker[AsyncSession]


@asynccontextmanager
async def open_http() -> AsyncGenerator[httpx.AsyncClient, None]:
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as http:
        yield http


async def _update(maker: Maker, connection_id: uuid.UUID, **values: Any) -> None:
    async with maker() as session:
        await session.execute(
            update(SyncConnection).where(SyncConnection.id == connection_id).values(**values)
        )
        await session.commit()


async def has_tvdb_mappings(session: AsyncSession) -> bool:
    """False until AniBridge was synced by a version that stores TVDB numbers (SY-6)."""
    stmt = select(exists().where(AniBridgeMapping.source_provider == "tvdb_show"))
    return bool(await session.scalar(stmt))


async def _finish(maker: Maker, connection: SyncConnection, values: dict[str, Any]) -> None:
    """Save the outcome, unless the user switched the account or profile meanwhile."""
    async with maker() as session:
        current = await session.get(SyncConnection, connection.id, with_for_update=True)
        if current is None or current.profile_id != connection.profile_id:
            return
        if values["status"] == "signed_out" and current.credentials != connection.credentials:
            # Only the sign-in that this sync started with has ended; there is a newer one
            values = {"status": "waiting", "error": None, "next_sync_at": datetime.now(UTC)}
        if current.next_sync_at is not None:  # asked for again while this one was running
            for name in ("next_sync_at", "last_full_sync_at"):
                values.pop(name, None)
            values |= {"status": "waiting", "error": None}
        for name, value in values.items():
            setattr(current, name, value)
        current.progress = None
        await session.commit()


def open_account(
    maker: Maker, connection: SyncConnection, http: httpx.AsyncClient, cinemeta: CinemetaClient
) -> Account:
    """Return the account of a connection. New Nuvio tokens are saved as soon as they exist."""
    if connection.service == "stremio":
        return StremioAccount(StremioClient(http), cinemeta, connection.credentials["key"])

    async def save_tokens(tokens: Tokens) -> None:
        async with maker() as session:
            current = await session.get(SyncConnection, connection.id, with_for_update=True)
            if current is None:  # disconnected: the tokens are only needed to sign out
                return
            if current.credentials != connection.credentials:
                raise ConnectionChangedError  # the user has signed in again meanwhile
            current.credentials = connection.credentials = tokens.to_json()
            await session.commit()

    client = NuvioClient(http, Tokens.from_json(connection.credentials), on_refresh=save_tokens)
    return NuvioAccount(client, connection.profile_id or 1)


async def _is_full_sync(session: AsyncSession, connection: SyncConnection, now: datetime) -> bool:
    """Once a day, after new anime mappings, and when the user asked for it."""
    last = connection.last_full_sync_at
    if last is None or now - last >= FULL_SYNC_INTERVAL:
        return True
    mappings = await session.scalar(select(AniBridgeDatasetMeta.updated_at))
    return mappings is not None and mappings > last


async def sync_connection(
    maker: Maker,
    connection_id: uuid.UUID,
    *,
    http: httpx.AsyncClient,
    tmdb_client: TmdbApiClient | None = None,
) -> None:
    """Sync one account and record how it went. Only a lost lease or a crash gets out."""
    now = datetime.now(UTC)
    async with maker() as session:
        connection = await session.get(SyncConnection, connection_id, with_for_update=True)
        if connection is None or connection.status in NEEDS_USER:
            return
        is_full = await _is_full_sync(session, connection, now)
        connection.status, connection.error, connection.progress = "running", None, None
        connection.next_sync_at = None
        await session.commit()
    try:
        values = await _run(maker, connection, http, tmdb_client, is_full=is_full, now=now)
    except ConnectionChangedError:
        logger.info("Sync %s stopped: the account was changed meanwhile.", connection_id)
        return
    except SignedOutError as exc:
        values = {"status": "signed_out", "error": exc.message, "next_sync_at": None}
    except DomainError as exc:
        values = {"status": "error", "error": exc.message}
    except Exception:
        logger.exception("Sync of %s failed", connection.service)
        values = {
            "status": "error",
            "error": "Something went wrong. The details are in the worker's log.",
        }
    values.setdefault("next_sync_at", datetime.now(UTC) + SYNC_INTERVAL)
    await _finish(maker, connection, values)


async def _run(
    maker: Maker,
    connection: SyncConnection,
    http: httpx.AsyncClient,
    tmdb_client: TmdbApiClient | None,
    *,
    is_full: bool,
    now: datetime,
) -> dict[str, Any]:
    """Do the work and return the new column values of the connection."""
    ledger = await Ledger.load(maker, connection)
    cinemeta = CinemetaClient(http)
    account = open_account(maker, connection, http, cinemeta)
    cursor = dict(connection.cursor or {})

    async def show_progress(done: int, total: int) -> None:
        await _update(maker, connection.id, progress={"done": done, "total": total})

    reading = await account.read(
        ledger, is_full=is_full, cursor=cursor, synced_at=connection.last_synced_at, now=now
    )
    puller = Puller(maker, ledger, tmdb_client=tmdb_client, on_progress=show_progress, now=now)
    await puller.run(reading.titles)
    postponed = reading.postponed + puller.result.postponed

    sent = postponed_sends = 0
    if connection.send_changes:
        pusher = Pusher(maker, ledger, account, cinemeta, tmdb_client=tmdb_client, now=now)
        since = None if is_full or not cursor.get("sent_at") else cursor["sent_at"]
        sent = await pusher.run(datetime.fromisoformat(since) if since else None)
        postponed_sends = pusher.postponed
        if not postponed_sends:
            cursor["sent_at"] = now.isoformat()
        elif is_full:
            cursor.pop("sent_at", None)  # any title may be among them: compare all again

    if reading.cursor and not postponed:
        cursor |= reading.cursor
    result = {"watches": puller.result.watches, "titles": puller.result.titles, "sent": sent}
    values: dict[str, Any] = {
        "status": "ok",
        "error": None,
        "cursor": cursor,
        "last_result": result,
        "last_synced_at": now,
    }
    async with maker() as session:
        if not await has_tvdb_mappings(session):
            values["next_sync_at"] = datetime.now(UTC) + WAIT_FOR_MAPPINGS
    if postponed or postponed_sends:
        values |= {
            "status": "error",
            "error": (
                f"{postponed + postponed_sends} titles could not be looked up right now. "
                "The next sync tries them again."
            ),
        }
    if is_full and not postponed:
        values["last_full_sync_at"] = now
    return values
