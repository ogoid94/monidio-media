"""Public AniList GraphQL API client for incremental seasonal and airing sync."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

import httpx

from app.core.datetime_utils import ANIME_SEASONS, current_anime_season

logger = logging.getLogger(__name__)

ANILIST_GRAPHQL_URL = "https://graphql.anilist.co"
SEASONS: tuple[str, ...] = ANIME_SEASONS
NON_SEASONAL_FORMATS: list[str] = ["MOVIE", "OVA", "ONA", "SPECIAL", "TV_SHORT"]
MAX_CONSECUTIVE_FAILURES = 5
#: AniList asks for up to a minute when its limit is reached
MAX_RETRY_AFTER_SECONDS = 120.0
PAGE_SIZE = 50

ANIME_PAGE_QUERY = """
query (
  $page: Int!,
  $perPage: Int = 50,
  $season: MediaSeason,
  $seasonYear: Int,
  $startDateGreater: FuzzyDateInt,
  $startDateLesser: FuzzyDateInt,
  $formatIn: [MediaFormat],
  $idIn: [Int]
) {
  Page(page: $page, perPage: $perPage) {
    pageInfo {
      hasNextPage
      currentPage
    }
    media(
      type: ANIME,
      season: $season,
      seasonYear: $seasonYear,
      startDate_greater: $startDateGreater,
      startDate_lesser: $startDateLesser,
      format_in: $formatIn,
      id_in: $idIn,
      sort: ID
    ) {
      id
      idMal
      siteUrl
      title {
        english
        romaji
        native
      }
      synonyms
      format
      status
      source
      countryOfOrigin
      season
      seasonYear
      startDate {
        year
        month
        day
      }
      endDate {
        year
        month
        day
      }
      episodes
      duration
      genres
      studios {
        edges {
          isMain
          node {
            name
            isAnimationStudio
          }
        }
      }
      description(asHtml: false)
      coverImage {
        extraLarge
        large
        medium
        color
      }
      bannerImage
      isAdult
      averageScore
      popularity
      nextAiringEpisode {
        episode
        airingAt
      }
      tags {
        name
        category
        rank
        isMediaSpoiler
        isGeneralSpoiler
      }
      relations {
        edges {
          relationType(version: 2)
          node {
            id
            type
          }
        }
      }
      recommendations(sort: RATING_DESC, perPage: 25) {
        nodes {
          rating
          mediaRecommendation {
            id
          }
        }
      }
    }
  }
}
"""


def current_season_and_year(now: datetime | None = None) -> tuple[int, str]:
    """Return (year, season) for the given UTC datetime."""
    season, year = current_anime_season(now)
    return year, season


def season_to_index(year: int, season: str) -> int:
    """Convert (year, season) to a monotonic integer index."""
    norm = season.strip().upper()
    if norm not in SEASONS:
        raise ValueError(f"Invalid season: {season!r}")
    return year * 4 + SEASONS.index(norm)


def index_to_season(total: int) -> tuple[int, str]:
    """Convert a monotonic season index back to (year, season)."""
    year, idx = divmod(total, 4)
    return year, SEASONS[idx]


def step_season(year: int, season: str, delta: int) -> tuple[int, str]:
    """Advance or rewind (year, season) by `delta` seasons."""
    return index_to_season(season_to_index(year, season) + delta)


def iter_seasons_between(
    start: tuple[int, str],
    end: tuple[int, str],
) -> list[tuple[int, str]]:
    """Return inclusive chronological list of (year, season) from `start` to `end`."""
    s_idx = season_to_index(start[0], start[1])
    e_idx = season_to_index(end[0], end[1])
    if s_idx > e_idx:
        return [index_to_season(e_idx)]
    return [index_to_season(i) for i in range(s_idx, e_idx + 1)]


class AniListGraphQLClient:
    """Async client for AniList public GraphQL API with rate-limit backoff."""

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient | None = None,
        pace_seconds: float = 0.85,
        base_backoff_seconds: float = 2.0,
        sleep_fn: Callable[[float], Any] = asyncio.sleep,
    ) -> None:
        self._external_client = http_client
        self.pace_seconds = pace_seconds
        self.base_backoff_seconds = base_backoff_seconds
        self._sleep = sleep_fn
        self.consecutive_failures = 0

    async def _post_query(
        self,
        client: httpx.AsyncClient,
        variables: dict[str, Any],
    ) -> dict[str, Any]:
        while True:
            if self.pace_seconds > 0:
                await self._sleep(self.pace_seconds)

            try:
                resp = await client.post(
                    ANILIST_GRAPHQL_URL,
                    json={"query": ANIME_PAGE_QUERY, "variables": variables},
                    headers={
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                    },
                )
            except httpx.HTTPError as exc:
                self.consecutive_failures += 1
                if self.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    raise RuntimeError(
                        f"Aborted AniList GraphQL sync after {self.consecutive_failures} "
                        f"consecutive network errors: {exc}"
                    ) from exc
                backoff = self.base_backoff_seconds * (2 ** (self.consecutive_failures - 1))
                await self._sleep(backoff)
                continue

            if resp.status_code == 200:
                self.consecutive_failures = 0
                remaining = resp.headers.get("X-RateLimit-Remaining")
                if remaining and remaining.isdigit() and int(remaining) < 5:
                    await self._sleep(5.0)
                try:
                    data = resp.json()
                except ValueError:
                    data = None
                if not isinstance(data, dict):
                    raise RuntimeError("AniList sent an unreadable answer")
                if "errors" in data and not data.get("data"):
                    raise RuntimeError(f"AniList GraphQL error: {data['errors']}")
                return data

            if resp.status_code == 429 or resp.status_code >= 500:
                self.consecutive_failures += 1
                if self.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    raise RuntimeError(
                        f"Aborted AniList GraphQL sync after {self.consecutive_failures} "
                        f"consecutive HTTP {resp.status_code} responses"
                    )
                retry_after = resp.headers.get("Retry-After")
                delay = (
                    min(float(retry_after), MAX_RETRY_AFTER_SECONDS)
                    if retry_after and retry_after.isdigit()
                    else self.base_backoff_seconds * (2 ** (self.consecutive_failures - 1))
                )
                await self._sleep(delay)
                continue

            resp.raise_for_status()

    async def _fetch_all_pages(self, base_vars: dict[str, Any]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        page = 1
        owns_client = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=25.0)
        try:
            while True:
                variables = {**base_vars, "page": page, "perPage": PAGE_SIZE}
                payload = await self._post_query(client, variables)
                page_obj = (payload.get("data") or {}).get("Page") or {}
                media_list = page_obj.get("media") or []
                if isinstance(media_list, list):
                    results.extend(m for m in media_list if isinstance(m, dict))
                page_info = page_obj.get("pageInfo") or {}
                if not page_info.get("hasNextPage"):
                    break
                page += 1
        finally:
            if owns_client:
                await client.aclose()
        return results

    async def fetch_season(self, year: int, season: str) -> list[dict[str, Any]]:
        """Fetch all anime entries for a specific (year, season)."""
        logger.info("Fetching AniList GraphQL season: %s %d", season.upper(), year)
        return await self._fetch_all_pages(
            {"season": season.upper(), "seasonYear": year}
        )

    async def fetch_non_seasonal_for_year(self, year: int) -> list[dict[str, Any]]:
        """Fetch Movies, OVAs, ONAs, and Specials starting in `year`."""
        logger.info("Fetching AniList GraphQL non-seasonal formats for year %d", year)
        return await self._fetch_all_pages(
            {
                "startDateGreater": (year * 10000) - 1,
                "startDateLesser": (year + 1) * 10000,
                "formatIn": NON_SEASONAL_FORMATS,
            }
        )

    async def fetch_by_ids(self, anilist_ids: Sequence[int]) -> list[dict[str, Any]]:
        """Fetch specific AniList IDs in chunks of 50."""
        unique_ids = sorted({int(i) for i in anilist_ids if int(i) > 0})
        if not unique_ids:
            return []
        results: list[dict[str, Any]] = []
        for i in range(0, len(unique_ids), PAGE_SIZE):
            chunk = unique_ids[i : i + PAGE_SIZE]
            rows = await self._fetch_all_pages({"idIn": chunk})
            results.extend(rows)
        return results
