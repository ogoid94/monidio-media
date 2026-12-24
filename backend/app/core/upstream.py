"""Shared pieces for rate-limited JSON APIs (Open Library, IGDB)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

import httpx
from fastapi import status

from app.core.errors import DomainError

logger = logging.getLogger(__name__)

MAX_RETRY_AFTER_SECONDS = 10.0


class UpstreamError(DomainError):
    """An external API failed or can't be reached (HTTP 502)."""

    status_code = status.HTTP_502_BAD_GATEWAY
    code = "upstream_error"


class UpstreamNotFoundError(DomainError):
    """The external API doesn't know the requested title (HTTP 404)."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"


class RequestSpacer:
    """Starts requests at least `interval` seconds apart within this process."""

    def __init__(self, interval: float) -> None:
        self.interval = interval
        self._next_start = 0.0

    async def wait(self) -> None:
        now = time.monotonic()
        start = max(now, self._next_start)
        self._next_start = start + self.interval
        if start > now:
            await asyncio.sleep(start - now)


async def request_with_retry(
    send: Callable[[], Awaitable[httpx.Response]],
    *,
    name: str,
    spacer: RequestSpacer,
    max_retries: int = 2,
    backoff_seconds: float = 1.0,
) -> httpx.Response:
    """Send a request, retrying network errors, 429 and 5xx with exponential backoff."""
    for attempt in range(max_retries + 1):
        await spacer.wait()
        delay = backoff_seconds * 2**attempt
        try:
            response = await send()
        except httpx.HTTPError as exc:
            problem = type(exc).__name__
        else:
            if response.status_code != 429 and response.status_code < 500:
                return response
            problem = f"HTTP {response.status_code}"
            retry_after = response.headers.get("Retry-After", "")
            if retry_after.isdigit():
                delay = min(float(retry_after), MAX_RETRY_AFTER_SECONDS)
        logger.warning("%s request failed (%s), attempt %d", name, problem, attempt + 1)
        if attempt < max_retries:
            await asyncio.sleep(delay)
    raise UpstreamError(f"{name} is not available right now. Try again later.")
