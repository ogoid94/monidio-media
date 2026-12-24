"""Shared domain error hierarchy and FastAPI exception handlers."""

from __future__ import annotations

import logging
from typing import Any

import asyncpg
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError

logger = logging.getLogger(__name__)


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


class ValidationError(DomainError, ValueError):
    """Raised when input violates domain invariants or cursor/filter rules (HTTP 422/400)."""

    status_code = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422)
    code = "validation_error"


class ConflictError(DomainError):
    """Raised when an operation conflicts with existing state (HTTP 409)."""

    status_code = status.HTTP_409_CONFLICT
    code = "conflict"


async def domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Serialize DomainError instances into standard FastAPI JSON error responses."""
    if not isinstance(exc, DomainError):
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error"},
        )
    if exc.status_code >= status.HTTP_500_INTERNAL_SERVER_ERROR:
        logger.warning("%s %s failed: %s", request.method, request.url.path, exc)
    detail: Any = exc.details if exc.details is not None else exc.message
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


async def bad_value_handler(request: Request, exc: Exception) -> JSONResponse:
    """Answer 422 for values Postgres or Python can't hold (NUL bytes, huge numbers or dates)."""
    if isinstance(exc, DBAPIError):
        cause = exc.orig.__cause__ if exc.orig else None
        # Rejected by Postgres (DataError) or already by the driver (a ValueError)
        if not isinstance(cause, (asyncpg.DataError, ValueError)):
            raise exc
    logger.warning("Rejected value on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=ValidationError.status_code,
        content={"detail": "A value is out of range or contains invalid characters."},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register the global exception handlers on the FastAPI application."""
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(DBAPIError, bad_value_handler)
    app.add_exception_handler(OverflowError, bad_value_handler)
