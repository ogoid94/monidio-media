"""Background job that syncs every connected account that is due (ARCHITECTURE §5)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import async_session_maker
from app.core.jobs import (
    Job,
    JobAlreadyActiveError,
    JobStatus,
    JobType,
    enqueue_job,
    is_job_owned,
)
from app.screen.service import TmdbApiClient
from app.sync.engine import NEEDS_USER, Maker, has_tvdb_mappings, open_http, sync_connection
from app.sync.models import SyncConnection
from app.users.models import User

logger = logging.getLogger(__name__)

KEEP_FINISHED_JOBS = timedelta(days=1)


def _due(now: datetime) -> Any:
    """Connections to sync now. 'running' ones are left over from a job that was killed."""
    return (
        select(SyncConnection.id)
        .join(User, User.id == SyncConnection.user_id)
        .where(
            User.is_disabled.is_(False),
            SyncConnection.status.not_in(NEEDS_USER),
            or_(SyncConnection.next_sync_at <= now, SyncConnection.status == "running"),
        )
        .order_by(SyncConnection.next_sync_at)
        .limit(1)
    )


async def run_remote_sync(
    job_id: uuid.UUID,
    payload: dict[str, Any],
    *,
    session_factory: Maker | None = None,
    tmdb_client: TmdbApiClient | None = None,
) -> dict[str, int]:
    """Sync the due connections one after the other, including those that become due meanwhile."""
    maker = session_factory or async_session_maker
    synced = 0
    async with maker() as session:
        lease_token = await session.scalar(select(Job.lease_token).where(Job.id == job_id))
    async with open_http() as http:
        while True:
            async with maker() as session:
                if not await is_job_owned(session, job_id, lease_token):
                    logger.warning("Sync job %s lost its lease; stopping.", job_id)
                    return {"synced": synced}
                connection_id = await session.scalar(_due(datetime.now(UTC)))
            if connection_id is None:
                break
            await sync_connection(maker, connection_id, http=http, tmdb_client=tmdb_client)
            synced += 1
    async with maker() as session:
        await session.execute(
            delete(Job).where(
                Job.type == JobType.REMOTE_SYNC.value,
                Job.status == JobStatus.DONE.value,
                Job.finished_at < datetime.now(UTC) - KEEP_FINISHED_JOBS,
            )
        )
        await session.commit()
    return {"synced": synced}


async def request_sync(session: AsyncSession) -> None:
    """Queue the job unless it is already waiting or running (it looks for work until the end)."""
    try:
        await enqueue_job(session, JobType.REMOTE_SYNC)
    except JobAlreadyActiveError:
        logger.debug("The sync job is already active.")


async def request_anime_mappings(session: AsyncSession) -> None:
    """Load AniBridge now if it is from before TVDB numbers were stored (SY-6)."""
    if await has_tvdb_mappings(session):
        return
    try:
        await enqueue_job(session, JobType.ANIBRIDGE_SYNC)
    except JobAlreadyActiveError:
        logger.debug("The AniBridge sync is already active.")


async def enqueue_due_sync(session_factory: async_sessionmaker[AsyncSession] | None = None) -> None:
    """Called by the scheduler every few minutes; queues nothing when no account is due."""
    async with (session_factory or async_session_maker)() as session:
        if await session.scalar(_due(datetime.now(UTC))) is not None:
            await request_sync(session)
            await session.commit()
