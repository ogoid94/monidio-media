"""Connect, show, change and disconnect accounts (SY-1, SY-8)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import async_session_maker
from app.core.errors import ConflictError, DomainError
from app.core.upstream import UpstreamNotFoundError
from app.sync.cinemeta import CinemetaClient
from app.sync.engine import open_account
from app.sync.job import (
    enqueue_due_sync,
    request_anime_mappings,
    request_sync,
    run_remote_sync,
)
from app.sync.models import SyncConnection, SyncItem
from app.sync.nuvio import NuvioClient
from app.sync.schemas import (
    ConnectionResponse,
    ConnectionUpdateRequest,
    StremioLinkResponse,
    SyncProblem,
    SyncProfile,
    SyncProgress,
    SyncResult,
    SyncService,
)
from app.sync.stremio import StremioClient

__all__ = [
    "connect_nuvio",
    "connect_stremio",
    "create_stremio_link",
    "disconnect",
    "enqueue_due_sync",
    "list_connections",
    "run_remote_sync",
    "sync_now",
    "update_connection",
]

logger = logging.getLogger(__name__)

MAX_PROBLEMS_SHOWN = 100


async def _get(
    session: AsyncSession, user_id: uuid.UUID, service: SyncService
) -> SyncConnection | None:
    connection: SyncConnection | None = await session.scalar(
        select(SyncConnection)
        .where(SyncConnection.user_id == user_id, SyncConnection.service == service)
        .with_for_update()
    )
    return connection


async def _require(
    session: AsyncSession, user_id: uuid.UUID, service: SyncService
) -> SyncConnection:
    connection = await _get(session, user_id, service)
    if connection is None:
        raise UpstreamNotFoundError(f"{service.capitalize()} is not connected.")
    return connection


async def _describe(session: AsyncSession, connection: SyncConnection) -> ConnectionResponse:
    of_connection = SyncItem.connection_id == connection.id
    has_problem = SyncItem.problem.is_not(None)
    titles, problems = (
        await session.execute(
            select(
                func.count().filter(or_(SyncItem.in_library, SyncItem.watched != {}, has_problem)),
                func.count().filter(has_problem),
            ).where(of_connection)
        )
    ).one()
    listed = await session.scalars(
        select(SyncItem)
        .where(of_connection, has_problem)
        .order_by(func.lower(SyncItem.title), SyncItem.external_id)
        .limit(MAX_PROBLEMS_SHOWN)
    )
    progress, result = connection.progress, connection.last_result
    return ConnectionResponse(
        service=connection.service,
        account_name=connection.account_name,
        status=connection.status,
        error=connection.error,
        progress=SyncProgress(**progress) if progress else None,
        profiles=[SyncProfile(**profile) for profile in connection.profiles or []],
        profile_id=connection.profile_id,
        send_changes=connection.send_changes,
        last_synced_at=connection.last_synced_at,
        next_sync_at=connection.next_sync_at,
        last_result=SyncResult(**result) if result else None,
        title_count=titles,
        problem_count=problems,
        problems=[
            SyncProblem(title=i.title, external_id=i.external_id, reason=i.problem or "")
            for i in listed
        ],
    )


async def list_connections(session: AsyncSession, user_id: uuid.UUID) -> list[ConnectionResponse]:
    connections = await session.scalars(
        select(SyncConnection)
        .where(SyncConnection.user_id == user_id)
        .order_by(SyncConnection.service.desc())
    )
    return [await _describe(session, connection) for connection in connections.all()]


async def _start(session: AsyncSession, connection: SyncConnection) -> None:
    """Sync as soon as the worker is free, everything that is still open included."""
    connection.status, connection.error, connection.progress = "waiting", None, None
    connection.next_sync_at = datetime.now(UTC)
    connection.last_full_sync_at = None
    await session.flush()
    await request_sync(session)


async def _save(
    session: AsyncSession,
    user_id: uuid.UUID,
    service: SyncService,
    *,
    account: tuple[str, str],
    credentials: dict[str, Any],
    profiles: list[dict[str, Any]] | None = None,
) -> ConnectionResponse:
    """Store the sign-in. The same account again keeps what the sync knows about it."""
    account_id, account_name = account
    connection = await _get(session, user_id, service)
    if connection is not None and connection.account_id != account_id:
        await session.delete(connection)
        await session.flush()
        connection = None
    if connection is None:
        connection = SyncConnection(user_id=user_id, service=service, account_id=account_id)
        session.add(connection)
    connection.account_name = account_name
    connection.credentials = credentials
    if profiles is not None:
        connection.profiles = profiles
        if connection.profile_id not in {profile["id"] for profile in profiles}:
            connection.profile_id = profiles[0]["id"] if len(profiles) == 1 else None
    if profiles is not None and connection.profile_id is None:
        connection.status, connection.error = "choose_profile", None
        await session.flush()
    else:
        await _start(session, connection)
    await request_anime_mappings(session)
    await session.commit()
    return await _describe(session, connection)


async def create_stremio_link(http: httpx.AsyncClient) -> StremioLinkResponse:
    code, link = await StremioClient(http).create_link()
    return StremioLinkResponse(code=code, link=link)


async def connect_stremio(
    session: AsyncSession, user_id: uuid.UUID, code: str, http: httpx.AsyncClient
) -> ConnectionResponse | None:
    """Finish a connection; None while the user hasn't signed in on Stremio's page yet."""
    client = StremioClient(http)
    key = await client.read_link(code)
    if key is None:
        return None
    account = await client.fetch_account(key)
    return await _save(session, user_id, "stremio", account=account, credentials={"key": key})


async def connect_nuvio(
    session: AsyncSession, user_id: uuid.UUID, email: str, password: str, http: httpx.AsyncClient
) -> ConnectionResponse:
    """Sign in once. The password is not stored; the tokens Nuvio returns are."""
    client = NuvioClient(http)
    account = await client.sign_in(email, password)
    profiles = await client.fetch_profiles()
    assert client.tokens is not None
    return await _save(
        session,
        user_id,
        "nuvio",
        account=account,
        credentials=client.tokens.to_json(),
        profiles=profiles,
    )


async def update_connection(
    session: AsyncSession,
    user_id: uuid.UUID,
    service: SyncService,
    changes: ConnectionUpdateRequest,
) -> ConnectionResponse:
    """Switch the profile, or turn sending the app's changes on or off."""
    connection = await _require(session, user_id, service)
    needs_sync = False
    if changes.profile_id is not None and changes.profile_id != connection.profile_id:
        if changes.profile_id not in {profile["id"] for profile in connection.profiles or []}:
            raise DomainError("This profile doesn't exist.")
        await session.execute(delete(SyncItem).where(SyncItem.connection_id == connection.id))
        connection.profile_id = changes.profile_id
        connection.cursor = connection.last_synced_at = connection.last_result = None
        needs_sync = True
    if changes.send_changes is not None and changes.send_changes != connection.send_changes:
        connection.send_changes = changes.send_changes
        needs_sync = needs_sync or changes.send_changes
    if needs_sync and connection.status != "signed_out" and (
        connection.service != "nuvio" or connection.profile_id is not None
    ):
        await _start(session, connection)
    await session.commit()
    return await _describe(session, connection)


async def sync_now(
    session: AsyncSession, user_id: uuid.UUID, service: SyncService
) -> ConnectionResponse:
    connection = await _require(session, user_id, service)
    if connection.status == "signed_out":
        raise ConflictError(f"{service.capitalize()} has signed this app out. Connect again.")
    if connection.status == "choose_profile":
        raise ConflictError("Choose a profile first.")
    if connection.status != "running":
        await _start(session, connection)
    await session.commit()
    return await _describe(session, connection)


async def disconnect(
    session: AsyncSession,
    user_id: uuid.UUID,
    service: SyncService,
    http: httpx.AsyncClient,
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> None:
    """Forget the account and end the sign-in. What was synced stays on both sides."""
    connection = await _require(session, user_id, service)
    account = open_account(
        session_factory or async_session_maker, connection, http, CinemetaClient(http)
    )
    await session.delete(connection)
    await session.commit()
    try:
        await account.sign_out()
    except DomainError as exc:
        logger.info("Signing out of %s was not possible: %s", service, exc)
