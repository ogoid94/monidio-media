"""Unit tests for "Where to watch" offers (T-17)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException

from app.core.cache import tmdb_watch_providers_cache
from app.screen.client import TmdbApiClient
from app.screen.router import get_watch_provider_offers
from app.screen.watch_providers import get_watch_providers, parse_watch_providers
from app.users.models import User
from app.users.schemas import UserPreferences


def _provider(pid: int, name: str, priority: int) -> dict[str, Any]:
    return {
        "provider_id": pid,
        "provider_name": name,
        "logo_path": f"/{pid}.jpg",
        "display_priority": priority,
    }


PAYLOAD = {
    "id": 1,
    "results": {
        "CH": {
            "link": "https://www.themoviedb.org/movie/1/watch?locale=CH",
            "flatrate": [_provider(337, "Disney Plus", 5), _provider(8, "Netflix", 1)],
            "free": [_provider(50, "Play", 3)],
            "ads": [_provider(50, "Play", 3), _provider(51, "Pluto", 2)],
            "rent": [_provider(2, "Apple TV", 4)],
            "buy": [_provider(130, "Sky Store", 6), _provider(2, "Apple TV", 4)],
        },
        "US": {"flatrate": [_provider(15, "Hulu", 1)]},
    },
}


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    tmdb_watch_providers_cache.clear()


def _client(status: int, calls: list[str] | None = None) -> TmdbApiClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request.url.path)
        return httpx.Response(status, json=PAYLOAD)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return TmdbApiClient(api_key="k", http_client=http, max_retries=0)


def test_parse_keeps_one_country_sorted_without_repeats() -> None:
    res = parse_watch_providers(PAYLOAD, "CH")
    assert [p.name for p in res.stream] == ["Netflix", "Disney Plus"]
    assert [p.name for p in res.free] == ["Pluto", "Play"]
    assert [p.name for p in res.rent_or_buy] == ["Apple TV", "Sky Store"]
    assert res.link is not None and res.link.endswith("locale=CH")


def test_parse_country_without_offers_is_empty() -> None:
    res = parse_watch_providers(PAYLOAD, "JP")
    assert (res.region, res.link, res.stream, res.rent_or_buy) == ("JP", None, [], [])


async def test_offers_are_cached_per_country() -> None:
    calls: list[str] = []
    client = _client(200, calls)
    await get_watch_providers("movie", 1, "CH", tmdb_client=client)
    await get_watch_providers("movie", 1, "CH", tmdb_client=client)
    us = await get_watch_providers("movie", 1, "US", tmdb_client=client)
    assert [p.name for p in us.stream] == ["Hulu"]
    assert len(calls) == 2
    assert calls[0].endswith("/movie/1/watch/providers")


async def test_unknown_title_has_no_offers() -> None:
    res = await get_watch_providers("tv", 1, "CH", tmdb_client=_client(404))
    assert res.stream == []


async def test_endpoint_uses_saved_country_and_reports_tmdb_failure() -> None:
    settings = SimpleNamespace(preferences={"watch_region": "us"})
    user = cast(User, SimpleNamespace(settings=settings))
    with patch("app.screen.watch_providers.get_tmdb_client", return_value=_client(503)):
        with pytest.raises(HTTPException) as err:
            await get_watch_provider_offers("movie", 1, user)
        assert err.value.status_code == 502
    # A failure is not cached
    with patch("app.screen.watch_providers.get_tmdb_client", return_value=_client(200)):
        res = await get_watch_provider_offers("movie", 1, user)
    assert res.region == "US"


@pytest.mark.parametrize("bad", [None, "", "CHE", 5, "1!"])
def test_invalid_country_falls_back_to_default(bad: object) -> None:
    prefs = UserPreferences.model_validate({"watch_region": bad, "show_mdblist_ratings": False})
    assert prefs.watch_region == "CH"
    assert prefs.show_mdblist_ratings is False
