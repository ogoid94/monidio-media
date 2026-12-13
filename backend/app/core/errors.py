"""Shared domain error hierarchy and FastAPI exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


class DomainError(Exception):
    """Base exception for domain errors mapped to HTTP status codes at the API boundary."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    code: str = "domain_error"

    def __init__(
        self,
        message: str = "A domain error occurred.",
        *,
        status_code: int | None = None,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code
        self.details = details


class NotFoundError(DomainError):
    """Raised when a requested entity does not exist (HTTP 404)."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class ValidationError(DomainError, ValueError):
    """Raised when input violates domain invariants or cursor/filter rules (HTTP 422/400)."""

    status_code = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)
    code = "validation_error"


class ConflictError(DomainError):
    """Raised when an operation conflicts with existing state (HTTP 409)."""

    status_code = status.HTTP_409_CONFLICT
    code = "conflict"


class ForbiddenError(DomainError):
    """Raised when the user is not permitted to perform an action (HTTP 403)."""

    status_code = status.HTTP_403_FORBIDDEN
    code = "forbidden"


class UpstreamUnavailableError(DomainError):
    """Raised when an external provider (e.g. TMDB) fails or times out (HTTP 502)."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "upstream_unavailable"


async def domain_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    """Serialize DomainError instances into standard FastAPI JSON error responses."""
    if not isinstance(exc, DomainError):
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error"},
        )
    detail: Any = exc.details if exc.details is not None else exc.message
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


def register_exception_handlers(app: FastAPI) -> None:
    """Register global DomainError handlers on the FastAPI application."""
    app.add_exception_handler(DomainError, domain_error_handler)
