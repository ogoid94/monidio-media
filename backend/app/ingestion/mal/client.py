"""MAL seasonal HTML scraper client with polite jitter, retries, and 5-strike abort."""

from __future__ import annotations

import asyncio
import logging
import random
import re
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from bs4 import BeautifulSoup, Tag

logger = logging.getLogger(__name__)

MAL_SEASON_BASE_URL = "https://myanimelist.net/anime/season"
SEASONS = ("winter", "spring", "summer", "fall")
MAX_CONSECUTIVE_FAILURES = 5

DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

MAL_ID_PATTERN = re.compile(r"/anime/(\d+)")
MEMBER_COMPACT_PATTERN = re.compile(r"^([\d.,]+)\s*([kKmM])?$")


class MalSyncAbortError(RuntimeError):
    """Raised when MAL seasonal scraping fails 5 consecutive times."""


def _parse_members_text(raw_text: str) -> int:
    """Parse member count from either exact digits ('124567') or compact text ('124K', '1.2M')."""
    cleaned = raw_text.strip().replace(",", "")
    if not cleaned:
        return 0
    if cleaned.isdigit():
        return int(cleaned)

    match = MEMBER_COMPACT_PATTERN.match(cleaned)
    if match:
        try:
            num = float(match.group(1))
            suffix = (match.group(2) or "").upper()
            if suffix == "K":
                return int(num * 1_000)
            if suffix == "M":
                return int(num * 1_000_000)
            return int(num)
        except ValueError:
            pass

    digits = re.sub(r"[^\d]", "", cleaned)
    return int(digits) if digits else 0


def parse_anime_card(card: Tag) -> dict[str, Any] | None:
    """Extract mal_id, score, members, and mal_url from a single MAL seasonal anime card."""
    title_elem = card.select_one("h2.h2_anime_title a, .title-text a, .title a")
    if title_elem is None:
        return None

    href_raw = title_elem.get("href")
    anime_url = str(href_raw).strip() if isinstance(href_raw, str) else ""
    id_match = MAL_ID_PATTERN.search(anime_url)
    if not id_match:
        return None

    mal_id = int(id_match.group(1))
    if mal_id <= 0:
        return None

    mal_url = (
        anime_url
        if anime_url.startswith("https://myanimelist.net/anime/")
        else f"https://myanimelist.net/anime/{mal_id}"
    )

    score_elem = card.select_one(".js-score, .score")
    score_text = score_elem.get_text(strip=True) if score_elem is not None else ""
    score: Decimal | None = None
    if score_text and score_text.upper() != "N/A":
        try:
            parsed_score = Decimal(score_text)
            if Decimal("0") < parsed_score <= Decimal("10"):
                score = parsed_score.quantize(Decimal("0.01"))
        except InvalidOperation:
            score = None

    members_elem = card.select_one(".js-members, .member")
    members_text = members_elem.get_text(strip=True) if members_elem is not None else ""
    members = _parse_members_text(members_text)

    return {
        "mal_id": mal_id,
        "score": score,
        "members": members,
        "mal_url": mal_url,
    }


def parse_season_html(html_text: str) -> list[dict[str, Any]]:
    """Parse a MAL seasonal HTML document into deduplicated mal_stats row dicts."""
    soup = BeautifulSoup(html_text, "html.parser")
    cards = soup.select("div.js-anime-category-producer")
    items: dict[int, dict[str, Any]] = {}
    for card in cards:
        data = parse_anime_card(card)
        if data is not None:
            items[data["mal_id"]] = data
    return list(items.values())


class MalScraperClient:
    """Async HTML scraper for MyAnimeList seasonal pages (INGESTION §2)."""

    def __init__(
        self,
        client_id: str | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        pace_seconds: float | None = None,
        jitter_range: tuple[float, float] = (2.0, 4.0),
        base_backoff_seconds: float = 2.0,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self.client_id = client_id or ""
        self._external_client = http_client
        self.pace_seconds = pace_seconds
        self.jitter_range = jitter_range
        self.base_backoff_seconds = base_backoff_seconds
        self._sleep = sleep_fn
        self.consecutive_failures = 0

    def _next_delay(self) -> float:
        if self.pace_seconds is not None:
            return max(0.0, self.pace_seconds)
        low, high = self.jitter_range
        return random.uniform(low, high)  # noqa: S311

    async def _request_html(
        self,
        client: httpx.AsyncClient,
        url: str,
    ) -> str:
        """Issue GET request with polite delay and retry/backoff on 403/429/5xx."""
        while True:
            delay = self._next_delay()
            if delay > 0:
                await self._sleep(delay)

            try:
                resp = await client.get(url, headers=DEFAULT_HEADERS)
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
                return resp.text

            if resp.status_code == 404:
                # Future/unannounced season page not published yet
                self.consecutive_failures = 0
                logger.info("MAL season page not found (404): %s", url)
                return ""

            if resp.status_code in (403, 429) or resp.status_code >= 500:
                self.consecutive_failures += 1
                logger.warning(
                    "MAL returned HTTP %d for %s (consecutive failure %d/%d)",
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
        """Fetch and parse a single (year, season) HTML page from MyAnimeList."""
        url = f"{MAL_SEASON_BASE_URL}/{year}/{season.lower()}"
        logger.info("Fetching MAL seasonal page: %s", url)

        if self._external_client is not None:
            html_text = await self._request_html(self._external_client, url)
        else:
            async with httpx.AsyncClient(
                timeout=20.0,
                follow_redirects=True,
                headers=DEFAULT_HEADERS,
            ) as client:
                html_text = await self._request_html(client, url)

        if not html_text:
            return []

        rows = await asyncio.to_thread(parse_season_html, html_text)
        logger.info("Parsed %d anime from %s %d", len(rows), season.capitalize(), year)
        return rows


# Backwards-compatible alias
MalApiClient = MalScraperClient
