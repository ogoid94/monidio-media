"""TMDB API v3 client with bounded caching, retry/backoff on 429/5xx, and AD-1 enforcement."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Literal, cast

import httpx
from fastapi import status

from app.core.cache import get_or_create_cache
from app.core.config import get_settings
from app.core.upstream import MAX_RETRY_AFTER_SECONDS, KeyStatus, UpstreamError, check_key

logger = logging.getLogger(__name__)

TMDB_BASE_URL = "https://api.themoviedb.org/3"
TMDB_MAX_PAGE = 500  # TMDB refuses higher page numbers
ANIME_KEYWORD_ID = 210024
ANIMATION_GENRE_ID = 16
AFTER_CREDITS_KEYWORD_ID = 179430
DURING_CREDITS_KEYWORD_ID = 179431

TMDB_MOVIE_GENRES: dict[int, str] = {
    28: "Action",
    12: "Adventure",
    16: "Animation",
    35: "Comedy",
    80: "Crime",
    99: "Documentary",
    18: "Drama",
    10751: "Family",
    14: "Fantasy",
    36: "History",
    27: "Horror",
    10402: "Music",
    9648: "Mystery",
    10749: "Romance",
    878: "Science Fiction",
    10770: "TV Movie",
    53: "Thriller",
    10752: "War",
    37: "Western",
}

TMDB_TV_GENRES: dict[int, str] = {
    10759: "Action & Adventure",
    16: "Animation",
    35: "Comedy",
    80: "Crime",
    99: "Documentary",
    18: "Drama",
    10751: "Family",
    10762: "Kids",
    9648: "Mystery",
    10763: "News",
    10764: "Reality",
    10765: "Sci-Fi & Fantasy",
    10766: "Soap",
    10767: "Talk",
    10768: "War & Politics",
    37: "Western",
}


class TmdbApiError(UpstreamError):
    """TMDB can't be reached or keeps failing (HTTP 502). `str()` is the reason, for the log."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.message = "TMDB is not available right now. Try again later."


class TmdbNotFoundError(TmdbApiError):
    """TMDB doesn't know the requested title or person (HTTP 404)."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "not_found"

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.message = "Not found on TMDB."


def _unrated_as_none(obj: dict[str, Any]) -> dict[str, Any]:
    """TMDB sends a score of 0 for titles, seasons and episodes nobody has voted on yet."""
    if obj.get("vote_average") == 0:
        obj["vote_average"] = None
    return obj


class TmdbApiClient:
    """Async TMDB v3 client enforcing AD-1 (include_adult=false) and 429/5xx backoff."""

    _shared_client: httpx.AsyncClient | None = None

    @classmethod
    def get_shared_client(cls) -> httpx.AsyncClient:
        if cls._shared_client is None or cls._shared_client.is_closed:
            cls._shared_client = httpx.AsyncClient(
                base_url=TMDB_BASE_URL,
                timeout=httpx.Timeout(10.0, connect=5.0),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return cls._shared_client

    @classmethod
    async def close_shared_client(cls) -> None:
        if cls._shared_client is not None and not cls._shared_client.is_closed:
            await cls._shared_client.aclose()
            cls._shared_client = None

    def __init__(
        self,
        api_key: str | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        max_retries: int = 4,
        base_backoff_seconds: float = 0.5,
    ) -> None:
        settings = get_settings()
        self.api_key = api_key if api_key is not None else getattr(settings, "tmdb_api_key", "")
        self._external_client = http_client
        self.max_retries = max_retries
        self.base_backoff_seconds = base_backoff_seconds

        # Bounded TTL caches (ARCHITECTURE §6)
        self._trending_cache = get_or_create_cache("tmdb_trending", maxsize=50, ttl=6 * 3600)
        self._search_cache = get_or_create_cache("tmdb_search", maxsize=500, ttl=3600)
        self._details_cache = get_or_create_cache("tmdb_details", maxsize=2000, ttl=86400)

    async def _request(
        self,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        query_params: dict[str, Any] = dict(params or {})
        if self.api_key:
            query_params["api_key"] = self.api_key
        # AD-1: TMDB never returns adult titles
        query_params["include_adult"] = "false"

        client = self._external_client or self.get_shared_client()
        if client.base_url and str(client.base_url).rstrip("/") != "":
            url = path
        else:
            url = f"{TMDB_BASE_URL}{path}"

        for attempt in range(self.max_retries + 1):
            try:
                resp = await client.get(url, params=query_params)
            except httpx.HTTPError as exc:
                if attempt >= self.max_retries:
                    # The exception can hold the address, which contains the API key
                    raise TmdbApiError(
                        f"TMDB network error on {path}: {type(exc).__name__}"
                    ) from None
                await asyncio.sleep(self.base_backoff_seconds * (2**attempt))
                continue

            if resp.status_code == 404:
                raise TmdbNotFoundError(f"TMDB resource not found: {path}")

            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt >= self.max_retries:
                    raise TmdbApiError(
                        f"TMDB HTTP {resp.status_code} on {path} after {attempt + 1} attempts"
                    )
                retry_after = resp.headers.get("Retry-After")
                delay = (
                    min(float(retry_after), MAX_RETRY_AFTER_SECONDS)
                    if retry_after and retry_after.isdigit()
                    else self.base_backoff_seconds * (2**attempt)
                )
                await asyncio.sleep(delay)
                continue

            if resp.status_code >= 400:
                raise TmdbApiError(f"TMDB HTTP {resp.status_code} on {path}")

            try:
                data = resp.json(object_hook=_unrated_as_none)
            except ValueError:
                data = None
            if not isinstance(data, dict):
                raise TmdbApiError(f"TMDB sent an unreadable answer on {path}")
            return data
        raise TmdbApiError(f"Exhausted retries on {path}")

    async def check_key(self) -> KeyStatus:
        """Ask TMDB if the API key works (Admin page)."""
        if not self.api_key.strip():
            return "missing"
        client = self._external_client or self.get_shared_client()
        url = f"{TMDB_BASE_URL}/configuration"
        return await check_key(
            lambda: client.get(url, params={"api_key": self.api_key}), name="TMDB"
        )

    async def fetch_upstream_list_page(
        self,
        kind: Literal["movie", "tv"],
        *,
        query: str | None = None,
        mode: Literal["discover", "trending", "search"] = "discover",
        page: int = 1,
        discover_params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Fetch an upstream TMDB page (search, trending, or discover) with caching."""
        norm_q = (query or "").strip().lower()
        effective_mode = "search" if norm_q else mode

        if effective_mode == "trending":
            cache_key = f"trending:{kind}:week:{page}"
            cached = self._trending_cache.get(cache_key)
            if cached is not None:
                return cast(dict[str, Any], cached)
            data = await self._request(f"/trending/{kind}/week", params={"page": page})
            self._trending_cache.set(cache_key, data)
            return data

        if effective_mode == "search":
            cache_key = f"search:{kind}:{norm_q}:{page}"
            cached = self._search_cache.get(cache_key)
            if cached is not None:
                return cast(dict[str, Any], cached)
            data = await self._request(
                f"/search/{kind}",
                params={"query": query.strip() if query else "", "page": page},
            )
            self._search_cache.set(cache_key, data)
            return data

        extra = dict(discover_params or {})
        params: dict[str, Any] = {
            "page": page,
            "sort_by": extra.pop("sort_by", "popularity.desc"),
            **extra,
        }
        sorted_filter_str = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        cache_key = f"discover:{kind}:{sorted_filter_str}"
        cached = self._search_cache.get(cache_key)
        if cached is not None:
            return cast(dict[str, Any], cached)
        data = await self._request(f"/discover/{kind}", params=params)
        self._search_cache.set(cache_key, data)
        return data

    async def fetch_details(
        self,
        kind: Literal["movie", "tv"],
        tmdb_id: int,
        *,
        append_to_response: str = "credits,keywords,external_ids,videos",
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Fetch TMDB movie or TV details with append_to_response."""
        cache_key = f"details:{kind}:{tmdb_id}:{append_to_response}"
        if use_cache:
            cached = self._details_cache.get(cache_key)
            if cached is not None:
                return cast(dict[str, Any], cached)

        data = await self._request(
            f"/{kind}/{tmdb_id}",
            params={"append_to_response": append_to_response},
        )
        if use_cache:
            self._details_cache.set(cache_key, data)
        return data

    async def fetch_season_details(
        self,
        tmdb_id: int,
        season_number: int,
        *,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Fetch TMDB season details including episodes."""
        cache_key = f"season:tv:{tmdb_id}:{season_number}"
        if use_cache:
            cached = self._details_cache.get(cache_key)
            if cached is not None:
                return cast(dict[str, Any], cached)

        data = await self._request(f"/tv/{tmdb_id}/season/{season_number}")
        if use_cache:
            self._details_cache.set(cache_key, data)
        return data

    async def fetch_watch_providers(
        self, kind: Literal["movie", "tv"], tmdb_id: int
    ) -> dict[str, Any]:
        """Fetch streaming, rental and purchase offers for all countries (not cached here)."""
        return await self._request(f"/{kind}/{tmdb_id}/watch/providers")

    async def fetch_collection(
        self,
        collection_id: int,
        *,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Fetch TMDB collection details including movies in the collection."""
        cache_key = f"collection:{collection_id}"
        if use_cache:
            cached = self._details_cache.get(cache_key)
            if cached is not None:
                return cast(dict[str, Any], cached)

        data = await self._request(f"/collection/{collection_id}")
        if use_cache:
            self._details_cache.set(cache_key, data)
        return data

    async def fetch_person_details(
        self,
        person_id: int,
        *,
        append_to_response: str = "combined_credits,external_ids",
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Fetch TMDB person details including biography and combined movie/TV credits."""
        cache_key = f"person:{person_id}:{append_to_response}"
        if use_cache:
            cached = self._details_cache.get(cache_key)
            if cached is not None:
                return cast(dict[str, Any], cached)

        data = await self._request(
            f"/person/{person_id}",
            params={"append_to_response": append_to_response},
        )
        if use_cache:
            self._details_cache.set(cache_key, data)
        return data

    async def find_by_external_id(
        self,
        external_id: str | int,
        *,
        external_source: Literal["imdb_id", "tvdb_id"] = "imdb_id",
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Query TMDB /find/{external_id} for an IMDb or TVDB identifier."""
        ext_str = str(external_id).strip()
        cache_key = f"find:{external_source}:{ext_str}"
        if use_cache:
            cached = self._details_cache.get(cache_key)
            if cached is not None:
                return cast(dict[str, Any], cached)

        data = await self._request(
            f"/find/{ext_str}",
            params={"external_source": external_source},
        )
        if use_cache:
            self._details_cache.set(cache_key, data)
        return data

    async def fetch_recommendations(
        self,
        kind: Literal["movie", "tv"],
        tmdb_id: int,
        *,
        page: int = 1,
        use_cache: bool = True,
    ) -> dict[str, Any]:
        """Fetch TMDB /recommendations for a movie or TV show (AD-1 enforced)."""
        cache_key = f"recs:{kind}:{tmdb_id}:{page}"
        if use_cache:
            cached = self._details_cache.get(cache_key)
            if cached is not None:
                return cast(dict[str, Any], cached)

        data = await self._request(
            f"/{kind}/{tmdb_id}/recommendations",
            params={"page": page},
        )
        if use_cache:
            self._details_cache.set(cache_key, data)
        return data


_default_tmdb_client: TmdbApiClient | None = None


def get_tmdb_client() -> TmdbApiClient:
    """Return process-wide singleton TmdbApiClient."""
    global _default_tmdb_client
    if _default_tmdb_client is None:
        _default_tmdb_client = TmdbApiClient()
    return _default_tmdb_client
