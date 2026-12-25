"""FastAPI router for the connected accounts (PRD §14)."""

from __future__ import annotations

from collections.abc import AsyncGenerator

import httpx
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.sync import service as sync
from app.sync.engine import open_http
from app.sync.schemas import (
    ConnectionResponse,
    ConnectionsResponse,
    ConnectionUpdateRequest,
    NuvioConnectRequest,
    StremioConnectRequest,
    StremioConnectResponse,
    StremioLinkResponse,
    SyncService,
)
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(prefix="/connections", tags=["connections"])


async def get_http() -> AsyncGenerator[httpx.AsyncClient, None]:
    async with open_http() as http:
        yield http


@router.get("", response_model=ConnectionsResponse)
async def get_connections(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectionsResponse:
    """Return the connected accounts with the state of their sync."""
    return ConnectionsResponse(items=await sync.list_connections(session, current_user.id))


@router.post("/stremio/link", response_model=StremioLinkResponse)
async def post_stremio_link(
    current_user: User = Depends(get_current_user),
    http: httpx.AsyncClient = Depends(get_http),
) -> StremioLinkResponse:
    """Create a page on which the user allows the connection with their Stremio account."""
    return await sync.create_stremio_link(http)


@router.post("/stremio", response_model=StremioConnectResponse)
async def post_stremio(
    payload: StremioConnectRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    http: httpx.AsyncClient = Depends(get_http),
) -> StremioConnectResponse:
    """Complete the connection. Ask again while the answer has no connection yet."""
    connection = await sync.connect_stremio(session, current_user.id, payload.code, http)
    return StremioConnectResponse(connection=connection)


@router.post("/nuvio", response_model=ConnectionResponse)
async def post_nuvio(
    payload: NuvioConnectRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    http: httpx.AsyncClient = Depends(get_http),
) -> ConnectionResponse:
    """Connect a Nuvio account. The password is used once and not stored."""
    return await sync.connect_nuvio(
        session, current_user.id, payload.email, payload.password.get_secret_value(), http
    )


@router.patch("/{service}", response_model=ConnectionResponse)
async def patch_connection(
    service: SyncService,
    payload: ConnectionUpdateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectionResponse:
    """Choose the profile, or whether the app's changes are sent to the account."""
    return await sync.update_connection(session, current_user.id, service, payload)


@router.post("/{service}/sync", response_model=ConnectionResponse)
async def post_sync(
    service: SyncService,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectionResponse:
    """Sync now instead of waiting for the next automatic sync."""
    return await sync.sync_now(session, current_user.id, service)


@router.delete("/{service}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(
    service: SyncService,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    http: httpx.AsyncClient = Depends(get_http),
) -> None:
    """Disconnect an account. Everything that was synced is kept."""
    await sync.disconnect(session, current_user.id, service, http)
