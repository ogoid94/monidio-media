"""FastAPI endpoints for uploading Trakt/MAL exports and viewing import reports."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.jobs import JobType, enqueue_job
from app.core.uploads import (
    InvalidUploadArchiveError,
    UploadTooLargeError,
    delete_upload_file,
    save_streamed_upload,
)
from app.imports.models import ImportRun
from app.imports.schemas import (
    ImportCounts,
    ImportReport,
    ImportRunResponse,
    ImportRunsListResponse,
    ImportSourceLiteral,
)
from app.imports.service import get_user_import_run, list_user_import_runs
from app.users.dependencies import get_current_user
from app.users.models import User

router = APIRouter(prefix="/imports", tags=["imports"])


@router.post(
    "/{source}",
    response_model=ImportRunResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_import_file(
    source: ImportSourceLiteral,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ImportRunResponse:
    """Stream-validate an uploaded Trakt or MAL file and enqueue an `import_file` job."""
    try:
        stored_path, clean_filename = await save_streamed_upload(
            file,
            user_id=current_user.id,
            source=source,
        )
    except UploadTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
        ) from exc
    except InvalidUploadArchiveError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    try:
        now = datetime.now(UTC)
        run = ImportRun(
            id=uuid.uuid4(),
            user_id=current_user.id,
            source=source,
            file_name=clean_filename,
            started_at=now,
            status="queued",
            counts={},
            report={},
        )
        session.add(run)
        await session.flush()

        job = await enqueue_job(
            session,
            JobType.IMPORT_FILE,
            payload={
                "import_run_id": str(run.id),
                "user_id": str(current_user.id),
                "source": source,
                "stored_path": str(stored_path),
                "file_name": clean_filename,
            },
            created_by=current_user.id,
        )
        await session.commit()

        return ImportRunResponse(
            id=run.id,
            user_id=run.user_id,
            source=source,
            file_name=run.file_name,
            started_at=run.started_at,
            finished_at=run.finished_at,
            status="queued",
            counts=ImportCounts(),
            report=ImportReport(),
            job_id=job.id,
        )
    except Exception:
        delete_upload_file(stored_path)
        raise


@router.get("", response_model=ImportRunsListResponse)
async def list_imports(
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ImportRunsListResponse:
    """List recent import runs for the authenticated user."""
    items = await list_user_import_runs(session, current_user.id, limit=limit)
    return ImportRunsListResponse(items=items)


@router.get("/{run_id}", response_model=ImportRunResponse)
async def get_import_detail(
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ImportRunResponse:
    """Retrieve a specific import run and its detailed report."""
    run = await get_user_import_run(session, current_user.id, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Import run {run_id} not found.",
        )
    return run
