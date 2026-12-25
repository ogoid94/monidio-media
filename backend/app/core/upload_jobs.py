"""Files that an admin uploads and a background job loads (ARCHITECTURE §11)."""

from __future__ import annotations

import uuid

from fastapi import HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.jobs import JobAlreadyActiveError, JobType, enqueue_job
from app.core.uploads import (
    InvalidUploadArchiveError,
    UploadSource,
    UploadTooLargeError,
    delete_upload_file,
    save_streamed_upload,
)


class UploadJobResponse(BaseModel):
    """The job that loads the uploaded file."""

    job_id: uuid.UUID
    file_name: str


async def store_and_enqueue(
    session: AsyncSession,
    file: UploadFile,
    *,
    source: UploadSource,
    job_type: JobType,
    admin_id: uuid.UUID,
    busy_message: str,
) -> UploadJobResponse:
    """Store an upload and queue its job; the file is deleted when that isn't possible."""
    try:
        path, file_name = await save_streamed_upload(file, user_id=admin_id, source=source)
    except UploadTooLargeError as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=str(exc)) from exc
    except InvalidUploadArchiveError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    try:
        job = await enqueue_job(
            session,
            job_type,
            payload={"stored_path": str(path), "file_name": file_name},
            created_by=admin_id,
        )
        await session.commit()
    except JobAlreadyActiveError as exc:
        delete_upload_file(path)
        raise HTTPException(status.HTTP_409_CONFLICT, detail=busy_message) from exc
    except Exception:
        delete_upload_file(path)
        raise
    return UploadJobResponse(job_id=job.id, file_name=file_name)
