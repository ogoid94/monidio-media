"""Job system exception definitions."""

from __future__ import annotations

import uuid
from typing import Any


class JobError(Exception):
    """Base exception for all background job system errors."""


class JobNotFoundError(JobError):
    """Raised when a referenced job is not found in the database."""

    def __init__(self, job_id: uuid.UUID | str) -> None:
        self.job_id = job_id
        super().__init__(f"Job '{job_id}' not found")


class JobAlreadyActiveError(JobError):
    """Raised on deduplication collision when identical job is already queued/running."""

    def __init__(
        self,
        job_type: str,
        active_job_id: uuid.UUID | str | None = None,
        status: str = "running",
        message: str | None = None,
    ) -> None:
        self.job_type = job_type
        self.active_job_id = active_job_id
        self.status = status
        msg = (
            message
            or f"Job of type '{job_type}' is already active (id={active_job_id}, status={status})"
        )
        super().__init__(msg)


class LeaseLostError(JobError):
    """Raised when worker updates heartbeat/finish with a stale lease token (FT-2)."""

    def __init__(
        self,
        job_id: uuid.UUID | str,
        lease_token: uuid.UUID | str | None = None,
        message: str | None = None,
    ) -> None:
        self.job_id = job_id
        self.lease_token = lease_token
        msg = message or f"Worker lost lease for job '{job_id}' (token was reassigned or expired)"
        super().__init__(msg)


class InvalidJobTypeError(JobError):
    """Raised when an unknown or invalid job type is requested."""

    def __init__(self, job_type: Any) -> None:
        self.job_type = job_type
        super().__init__(f"Invalid job type '{job_type}'")
