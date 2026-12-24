"""Where to watch: streaming, rental and purchase offers in one country (T-17).

TMDB returns every country at once (data from JustWatch). Only the requested country is
parsed and cached, so the cache stays small.
"""

from __future__ import annotations

from typing import Any, Literal, cast

from app.core.cache import tmdb_watch_providers_cache
from app.screen.client import TmdbApiClient, TmdbNotFoundError, get_tmdb_client
from app.screen.schemas import WatchProviderItem, WatchProvidersResponse


def _providers(offers: dict[str, Any], *offer_types: str) -> list[WatchProviderItem]:
    """Merge offer types into one list without repeating a provider, in TMDB's order."""
    found: dict[int, tuple[int, WatchProviderItem]] = {}
    for offer_type in offer_types:
        for raw in offers.get(offer_type) or []:
            if not raw.get("provider_id") or not raw.get("provider_name"):
                continue
            item = WatchProviderItem(
                id=raw["provider_id"],
                name=raw["provider_name"],
                logo_path=raw.get("logo_path"),
            )
            found.setdefault(item.id, (raw.get("display_priority") or 0, item))
    return [item for _, item in sorted(found.values(), key=lambda pair: pair[0])]


def parse_watch_providers(payload: dict[str, Any], region: str) -> WatchProvidersResponse:
    """Pick one country's offers out of a TMDB watch/providers payload."""
    offers = (payload.get("results") or {}).get(region) or {}
    return WatchProvidersResponse(
        region=region,
        link=offers.get("link"),
        stream=_providers(offers, "flatrate"),
        free=_providers(offers, "free", "ads"),
        rent_or_buy=_providers(offers, "rent", "buy"),
    )


async def get_watch_providers(
    kind: Literal["movie", "tv"],
    tmdb_id: int,
    region: str,
    *,
    tmdb_client: TmdbApiClient | None = None,
) -> WatchProvidersResponse:
    """Return the offers for a title in one country; empty when TMDB has none."""
    cache_key = (kind, tmdb_id, region)
    cached = tmdb_watch_providers_cache.get(cache_key)
    if cached is not None:
        return cast(WatchProvidersResponse, cached)

    try:
        payload = await (tmdb_client or get_tmdb_client()).fetch_watch_providers(kind, tmdb_id)
    except TmdbNotFoundError:
        payload = {}
    result = parse_watch_providers(payload, region)
    tmdb_watch_providers_cache.set(cache_key, result)
    return result
