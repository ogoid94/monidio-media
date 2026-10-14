"""MAL API v2 seasonal client with 1 req/s pacing and 5-strike consecutive failure abort."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx

logger = logging.getLogger(__name__)

MAL_API_BASE_URL = "https://api.myanimelist.net/v2"
SEASONS = ("winter", "spring", "summer", "fall")
MAX_CONSECUTIVE_FAILURES = 5


class MalSyncAbortError(RuntimeError):
    """Raised when MAL API v2 fails 5 consecutive times."""


class MalApiClient:
    """Async client for MyAnimeList API v2 seasonal endpoint (INGESTION §2)."""

    def __init__(
        self,
        client_id: str,
        *,
        http_client: httpx.AsyncClient | None = None,
        pace_seconds: float = 1.0,
        base_backoff_seconds: float = 1.0,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self.client_id = client_id
        self._external_client = http_client
        self.pace_seconds = pace_seconds
        self.base_backoff_seconds = base_backoff_seconds
        self._sleep = sleep_fn
        self.consecutive_failures = 0

    async def _request_json(
        self,
        client: httpx.AsyncClient,
        url: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Issue GET request with retry/backoff on 429/5xx,
        aborting after 5 consecutive failures.
        """
        headers = {"X-MAL-CLIENT-ID": self.client_id}

        while True:
            if self.pace_seconds > 0:
                await self._sleep(self.pace_seconds)
            try:
                resp = await client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                self.consecutive_failures += 1
                if self.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    msg = (
                        f"Aborted MAL sync after {self.consecutive_failures} "
                        f"consecutive network errors: {exc}"
                    )
                    raise MalSyncAbortError(msg) from exc
                backoff = self.base_backoff_seconds * (2 ** (self.consecutive_failures - 1))
                await self._sleep(backoff)
                continue

            if resp.status_code == 200:
                self.consecutive_failures = 0
                data = resp.json()
                return data if isinstance(data, dict) else {}

            if resp.status_code == 429 or resp.status_code >= 500:
                self.consecutive_failures += 1
                logger.warning(
                    "MAL API returned %d for %s (consecutive failure %d/%d)",
                    resp.status_code,
                    url,
                    self.consecutive_failures,
                    MAX_CONSECUTIVE_FAILURES,
                )
                if self.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    raise MalSyncAbortError(
                        f"Aborted MAL sync after {self.consecutive_failures} consecutive "
                        f"HTTP {resp.status_code} responses"
                    )
                backoff = self.base_backoff_seconds * (2 ** (self.consecutive_failures - 1))
                await self._sleep(backoff)
                continue

            resp.raise_for_status()

    async def fetch_season(
        self,
        year: int,
        season: str,
    ) -> list[dict[str, Any]]:
        """Fetch all paginated nodes for a single (year, season) from MAL API v2."""
        url: str | None = f"{MAL_API_BASE_URL}/anime/season/{year}/{season}"
        params: dict[str, Any] | None = {
            "fields": "mean,num_list_users",
            "limit": 500,
            "nsfw": "true",
        }
        items: dict[int, dict[str, Any]] = {}

        async def _run(client: httpx.AsyncClient) -> None:
            nonlocal url, params
            while url:
                payload = await self._request_json(client, url, params=params)
                params = None  # paging.next already includes query params
                for entry in payload.get("data", []):
                    node = entry.get("node") if isinstance(entry, dict) else None
                    if not isinstance(node, dict):
                        continue
                    mal_id = node.get("id")
                    if not isinstance(mal_id, int) or mal_id <= 0:
                        continue
                    mean_raw = node.get("mean")
                    score = (
                        Decimal(str(round(float(mean_raw), 2)))
                        if mean_raw is not None
                        else None
                    )
                    members_raw = node.get("num_list_users")
                    members = int(members_raw) if isinstance(members_raw, (int, float)) else 0
                    items[mal_id] = {
                        "mal_id": mal_id,
                        "score": score,
                        "members": members,
                        "mal_url": f"https://myanimelist.net/anime/{mal_id}",
                    }
                paging = payload.get("paging")
                url = paging.get("next") if isinstance(paging, dict) else None

        if self._external_client is not None:
            await _run(self._external_client)
        else:
            async with httpx.AsyncClient(timeout=20.0) as client:
                await _run(client)

        return list(items.values())
