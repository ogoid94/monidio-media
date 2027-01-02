"""Optional MDBList API client for extra Movie and TV Show detail-page ratings."""

from __future__ import annotations

import logging
from typing import Any, Literal

import httpx

from app.core.cache import mdblist_ratings_cache
from app.core.config import get_settings
from app.core.upstream import KeyStatus, check_key
from app.screen.schemas import ExternalRatingItem

logger = logging.getLogger(__name__)

MDBLIST_BASE_URL = "https://api.mdblist.com"
MDBLIST_TIMEOUT_SECONDS = 4.0
#: A film MDBList certainly knows (The Matrix)
KEY_CHECK_TMDB_ID = 603

SOURCE_ALIASES: dict[str, str] = {
    "tomatoes": "rottentomatoes",
    "popcorn": "tomatoesaudience",
    "metacritic_user": "metacriticuser",
}

# Ordered map of canonical MDBList source keys to (label, provider_base_url).
SOURCE_META: dict[str, tuple[str, str]] = {
    "rottentomatoes": ("Rotten Tomatoes", "https://www.rottentomatoes.com"),
    "tomatoesaudience": ("RT Audience", "https://www.rottentomatoes.com"),
    "metacritic": ("Metacritic", "https://www.metacritic.com"),
    "metacriticuser": ("MC User", "https://www.metacritic.com"),
    "letterboxd": ("Letterboxd", "https://letterboxd.com"),
    "trakt": ("Trakt", "https://trakt.tv"),
    "rogerebert": ("Roger Ebert", "https://www.rogerebert.com"),
}


def _normalize_rating_url(
    raw_url: Any,
    base_url: str,
    fallback_url: str | None,
) -> str | None:
    if isinstance(raw_url, str) and raw_url.strip():
        cleaned = raw_url.strip()
        if cleaned.startswith(("http://", "https://")):
            return cleaned
        if cleaned.startswith("/"):
            return f"{base_url}{cleaned}"
    return fallback_url


def _parse_positive_int(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        parsed = int(raw)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def parse_mdblist_ratings(payload: Any) -> list[ExternalRatingItem]:
    """Extract and normalize non-duplicate external ratings from an MDBList payload."""
    if not isinstance(payload, dict):
        return []

    raw_ratings = payload.get("ratings")
    if not isinstance(raw_ratings, list):
        return []

    ids_obj = payload.get("ids")
    slug = payload.get("slug") or (ids_obj.get("slug") if isinstance(ids_obj, dict) else None)
    item_type = payload.get("type")
    fallback_url: str | None = None
    if isinstance(slug, str) and slug.strip() and item_type in ("movie", "show"):
        fallback_url = f"https://mdblist.com/{item_type}/{slug.strip()}"

    by_source: dict[str, ExternalRatingItem] = {}
    for entry in raw_ratings:
        if not isinstance(entry, dict):
            continue
        raw_source = str(entry.get("source") or "").strip().lower()
        source = SOURCE_ALIASES.get(raw_source, raw_source)
        meta = SOURCE_META.get(source)
        if meta is None:
            continue
        label, base_url = meta

        raw_value = entry.get("value")
        if raw_value is None or isinstance(raw_value, bool):
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            continue

        votes = _parse_positive_int(entry.get("votes"))
        if value < 0 or (value == 0 and votes is None):
            continue

        by_source[source] = ExternalRatingItem(
            source=source,
            label=label,
            value=value,
            votes=votes,
            url=_normalize_rating_url(entry.get("url"), base_url, fallback_url),
        )

    return [by_source[src] for src in SOURCE_META if src in by_source]


def _json_or_none(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def _is_error_payload(payload: Any) -> bool:
    """MDBList can refuse a request with HTTP 200 and an error in the body."""
    return (
        not isinstance(payload, dict)
        or payload.get("response") is False
        or ("ratings" not in payload and "error" in payload)
    )


class MdblistClient:
    """Thin async client for MDBList movie/show lookups with bounded TTL caching."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = MDBLIST_TIMEOUT_SECONDS,
    ) -> None:
        self._api_key = api_key if api_key is not None else get_settings().mdblist_api_key
        self._transport = transport
        self._timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key and self._api_key.strip())

    async def check_key(self) -> KeyStatus:
        """Ask MDBList if the API key works, with the request used for ratings (Admin page)."""
        if not self.is_configured:
            return "missing"
        url = f"{MDBLIST_BASE_URL}/tmdb/movie/{KEY_CHECK_TMDB_ID}"
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            return await check_key(
                lambda: client.get(url, params={"apikey": self._api_key.strip()}),
                name="MDBList",
                is_refusal=lambda response: _is_error_payload(_json_or_none(response)),
            )

    async def fetch_ratings(
        self,
        kind: Literal["movie", "tv"],
        tmdb_id: int,
    ) -> list[ExternalRatingItem]:
        """Fetch and cache extra community/critic ratings for a Movie or TV Show."""
        if not self.is_configured:
            return []

        cache_key = (kind, tmdb_id)
        cached = mdblist_ratings_cache.get(cache_key)
        if cached is not None:
            return list(cached)

        mdblist_kind = "movie" if kind == "movie" else "show"
        url = f"{MDBLIST_BASE_URL}/tmdb/{mdblist_kind}/{tmdb_id}"

        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                resp = await client.get(url, params={"apikey": self._api_key.strip()})
        except httpx.HTTPError as exc:
            logger.warning(
                "MDBList request failed for %s tmdb_id=%s: %s",
                kind,
                tmdb_id,
                type(exc).__name__,  # the message can hold the address with the API key
            )
            return []

        if resp.status_code == 404:
            mdblist_ratings_cache.set(cache_key, [])
            return []

        if resp.status_code != 200:
            logger.warning(
                "MDBList returned status %s for %s tmdb_id=%s",
                resp.status_code,
                kind,
                tmdb_id,
            )
            return []

        payload = _json_or_none(resp)
        if _is_error_payload(payload):
            logger.warning(
                "MDBList returned API error for %s tmdb_id=%s: %s",
                kind,
                tmdb_id,
                payload.get("error") if isinstance(payload, dict) else "invalid payload",
            )
            return []

        ratings = parse_mdblist_ratings(payload)
        mdblist_ratings_cache.set(cache_key, ratings)
        return list(ratings)


def get_mdblist_client() -> MdblistClient:
    """Return an MdblistClient configured from application settings."""
    return MdblistClient()
