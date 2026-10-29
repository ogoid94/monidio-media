"""Import background job worker handler and user import run status queries."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import async_session_maker
from app.core.jobs.models import Job
from app.core.jobs.types import JobStatus
from app.core.uploads import delete_upload_file
from app.imports.mal import parse_mal_xml_file
from app.imports.mal_reconciler import reconcile_mal_export
from app.imports.models import ImportRun
from app.imports.reconcile_common import _LOCAL_IMPORT_LOCKS
from app.imports.schemas import (
    ImportCounts,
    ImportReport,
    ImportRunResponse,
)
from app.imports.trakt import parse_trakt_file
from app.imports.trakt_reconciler import reconcile_trakt_export
from app.screen.service import TmdbApiClient
from app.users.models import UserSettings

logger = logging.getLogger(__name__)


async def _job_still_owned(
    session: AsyncSession,
    job_id: uuid.UUID,
    expected_lease_token: uuid.UUID | None,
) -> bool:
    """Verify the job row is still running under the same lease token before terminal writes."""
    job_row = (
        await session.execute(select(Job).where(Job.id == job_id))
    ).scalar_one_or_none()
    if job_row is None:
        # Unit tests that invoke run_import_file_job directly without a Job row
        return True
    if job_row.status != JobStatus.RUNNING.value:
        return False
    return expected_lease_token is None or job_row.lease_token == expected_lease_token


async def run_import_file_job(
    job_id: uuid.UUID,
    payload: dict[str, Any],
    *,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    tmdb_client: TmdbApiClient | None = None,
) -> dict[str, Any]:
    """Worker handler for `import_file` jobs (lane `other`).

    Deletes the uploaded input file only when the job reaches terminal `done` or `failed`
    under its active lease (never on lease-loss `CancelledError`).
    """
    maker = session_factory or async_session_maker
    run_id = uuid.UUID(str(payload["import_run_id"]))
    user_id = uuid.UUID(str(payload["user_id"]))
    source: Literal["trakt", "mal"] = payload["source"]
    stored_path = Path(str(payload["stored_path"]))
    original_filename = str(payload.get("file_name") or stored_path.name)

    local_lock = _LOCAL_IMPORT_LOCKS.setdefault(user_id, asyncio.Lock())
    should_delete_input = False
    initial_lease_token: uuid.UUID | None = None

    try:
        async with maker() as session:
            job_row = (
                await session.execute(select(Job).where(Job.id == job_id))
            ).scalar_one_or_none()
            if job_row is not None:
                initial_lease_token = job_row.lease_token

            run_row = (
                await session.execute(select(ImportRun).where(ImportRun.id == run_id))
            ).scalar_one_or_none()
            if run_row is not None:
                run_row.status = "running"
                run_row.started_at = datetime.now(UTC)
            user_settings = (
                await session.execute(
                    select(UserSettings).where(UserSettings.user_id == user_id)
                )
            ).scalar_one_or_none()
            user_tz = (
                user_settings.timezone
                if user_settings and user_settings.timezone
                else "Europe/Zurich"
            )
            await session.commit()

        # Offload CPU-heavy XML/ZIP/JSON parsing to thread pool so worker heartbeat never stalls
        if source == "mal":
            parsed_mal = await asyncio.to_thread(
                parse_mal_xml_file,
                stored_path,
                user_timezone=user_tz,
            )
            async with local_lock, maker() as session:
                counts, report = await reconcile_mal_export(
                    session, user_id, parsed_mal
                )
                if not await _job_still_owned(session, job_id, initial_lease_token):
                    await session.rollback()
                    logger.warning(
                        "Lease lost for import job %s before commit; rolling back.",
                        job_id,
                    )
                    return {}
                run_row = (
                    await session.execute(
                        select(ImportRun).where(ImportRun.id == run_id)
                    )
                ).scalar_one_or_none()
                if run_row is not None:
                    run_row.status = "done"
                    run_row.finished_at = datetime.now(UTC)
                    run_row.counts = counts.model_dump()
                    run_row.report = report.model_dump()
                await session.commit()
                should_delete_input = True
        else:
            parsed_trakt = await asyncio.to_thread(
                parse_trakt_file,
                stored_path,
                original_filename=original_filename,
            )
            async with local_lock, maker() as session:
                counts, report = await reconcile_trakt_export(
                    session,
                    user_id,
                    parsed_trakt,
                    tmdb_client=tmdb_client,
                )
                if not await _job_still_owned(session, job_id, initial_lease_token):
                    await session.rollback()
                    logger.warning(
                        "Lease lost for import job %s before commit; rolling back.",
                        job_id,
                    )
                    return {}
                run_row = (
                    await session.execute(
                        select(ImportRun).where(ImportRun.id == run_id)
                    )
                ).scalar_one_or_none()
                if run_row is not None:
                    run_row.status = "done"
                    run_row.finished_at = datetime.now(UTC)
                    run_row.counts = counts.model_dump()
                    run_row.report = report.model_dump()
                await session.commit()
                should_delete_input = True

        return counts.model_dump()

    except asyncio.CancelledError:
        # Lease lost or worker shutting down: do NOT mark ImportRun failed and do NOT
        # delete stored_path so the reclaimed/retried attempt can process the file.
        logger.warning(
            "Import job %s (run %s) cancelled; preserving input file for retry.",
            job_id,
            run_id,
        )
        raise

    except Exception as exc:
        logger.exception("Import job %s (run %s) failed: %s", job_id, run_id, exc)
        async with maker() as session:
            if await _job_still_owned(session, job_id, initial_lease_token):
                run_row = (
                    await session.execute(
                        select(ImportRun).where(ImportRun.id == run_id)
                    )
                ).scalar_one_or_none()
                if run_row is not None:
                    run_row.status = "failed"
                    run_row.finished_at = datetime.now(UTC)
                    run_row.report = ImportReport(error=str(exc)).model_dump()
                await session.commit()
                should_delete_input = True
        raise
    finally:
        if should_delete_input:
            await asyncio.to_thread(delete_upload_file, stored_path)


async def list_user_import_runs(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    limit: int = 20,
) -> list[ImportRunResponse]:
    """Return recent import runs owned by `user_id`."""
    stmt = (
        select(ImportRun)
        .where(ImportRun.user_id == user_id)
        .order_by(ImportRun.started_at.desc(), ImportRun.id.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [
        ImportRunResponse(
            id=r.id,
            user_id=r.user_id,
            source=r.source,
            file_name=r.file_name,
            started_at=r.started_at,
            finished_at=r.finished_at,
            status=r.status,
            counts=ImportCounts.model_validate(r.counts or {}),
            report=ImportReport.model_validate(r.report or {}),
        )
        for r in rows
    ]


async def get_user_import_run(
    session: AsyncSession,
    user_id: uuid.UUID,
    run_id: uuid.UUID,
) -> ImportRunResponse | None:
    """Return a single import run owned by `user_id`."""
    stmt = select(ImportRun).where(
        ImportRun.id == run_id,
        ImportRun.user_id == user_id,
    )
    r = (await session.execute(stmt)).scalar_one_or_none()
    if r is None:
        return None
    return ImportRunResponse(
        id=r.id,
        user_id=r.user_id,
        source=r.source,
        file_name=r.file_name,
        started_at=r.started_at,
        finished_at=r.finished_at,
        status=r.status,
        counts=ImportCounts.model_validate(r.counts or {}),
        report=ImportReport.model_validate(r.report or {}),
    )
