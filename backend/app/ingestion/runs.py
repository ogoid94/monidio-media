"""Lifecycle management for ingestion_runs rows."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.models import IngestionRun


async def start_ingestion_run(
    session: AsyncSession,
    source: str,
    started_by: uuid.UUID | None = None,
) -> IngestionRun:
    """Create and flush a new running IngestionRun entry."""
    now = datetime.now(UTC)
    cleanup_stmt = (
        update(IngestionRun)
        .where(
            (IngestionRun.source == source)
            & (IngestionRun.status == "running")
        )
        .values(
            status="failed",
            finished_at=now,
            log_tail="Interrupted by worker crash or lease loss",
        )
    )
    await session.execute(cleanup_stmt)

    run = IngestionRun(
        id=uuid.uuid4(),
        source=source,
        started_at=now,
        status="running",
        counts={},
        started_by=started_by,
    )
    session.add(run)
    await session.flush()
    return run


async def update_ingestion_counts(
    session: AsyncSession, run_id: uuid.UUID, counts: dict[str, Any]
) -> None:
    """Show how far a run is."""
    await session.execute(
        update(IngestionRun).where(IngestionRun.id == run_id).values(counts=counts)
    )


async def complete_ingestion_run(
    session: AsyncSession,
    run_id: uuid.UUID,
    counts: dict[str, Any],
    log_tail: str | None = None,
) -> None:
    """Mark an IngestionRun as done with final counts."""
    stmt = select(IngestionRun).where(IngestionRun.id == run_id)
    run = (await session.execute(stmt)).scalar_one_or_none()
    if run is not None:
        run.status = "done"
        run.finished_at = datetime.now(UTC)
        run.counts = counts
        if log_tail is not None:
            run.log_tail = log_tail[-2048:]
        await session.flush()


def describe_failure(error: BaseException) -> str:
    """Return the log text of a failed run. A cancelled job comes without a message."""
    return str(error) or "Interrupted: the worker stopped or lost the job"


async def fail_ingestion_run(
    session: AsyncSession,
    run_id: uuid.UUID,
    counts: dict[str, Any],
    error_log: str,
) -> None:
    """Mark an IngestionRun as failed with diagnostic error tail."""
    stmt = select(IngestionRun).where(IngestionRun.id == run_id)
    run = (await session.execute(stmt)).scalar_one_or_none()
    if run is not None:
        run.status = "failed"
        run.finished_at = datetime.now(UTC)
        run.counts = counts
        run.log_tail = error_log[-2048:]
        await session.flush()


async def list_ingestion_runs(
    session: AsyncSession,
    limit: int = 50,
) -> list[IngestionRun]:
    """Return the most recent ingestion_runs ordered by started_at DESC."""
    stmt = (
        select(IngestionRun)
        .order_by(IngestionRun.started_at.desc())
        .limit(limit)
    )
    res = await session.execute(stmt)
    return list(res.scalars().all())


async def latest_ingestion_runs(session: AsyncSession) -> list[IngestionRun]:
    """Return the most recent run of every source."""
    stmt = (
        select(IngestionRun)
        .ext(distinct_on(IngestionRun.source))
        .order_by(IngestionRun.source, IngestionRun.started_at.desc())
    )
    return list((await session.execute(stmt)).scalars().all())
