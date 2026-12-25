"""Testing the API keys on the Admin page (PRD §10)."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from app.core.upstream import KeyStatus
from app.games.client import IgdbClient
from app.screen.client import TmdbApiClient
from app.screen.mdblist import MdblistClient

type Answer = Callable[[httpx.Request], httpx.Response]


def _answer(status: int, json: object = None) -> Answer:
    return lambda _: httpx.Response(status, json=json)


def _no_connection(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("no route", request=request)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (_answer(200, {"images": {}}), "ok"),
        (_answer(401, {"status_code": 7}), "rejected"),
        (_answer(503), "unreachable"),
        (_no_connection, "unreachable"),
    ],
)
async def test_tmdb_key(answer: Answer, expected: KeyStatus) -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        assert await TmdbApiClient("key", http_client=http).check_key() == expected
        assert await TmdbApiClient(" ", http_client=http).check_key() == "missing"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (_answer(200, {"ratings": []}), "ok"),
        (_answer(200, {"response": False, "error": "Invalid API key!"}), "rejected"),
        (_answer(403, {"error": "Invalid API key!"}), "rejected"),
        (_answer(429, {"error": "API limit reached!"}), "limited"),
        (_answer(500), "unreachable"),
        (_no_connection, "unreachable"),
    ],
)
async def test_mdblist_key(answer: Answer, expected: KeyStatus) -> None:
    transport = httpx.MockTransport(answer)
    assert await MdblistClient("key", transport=transport).check_key() == expected
    assert await MdblistClient("", transport=transport).check_key() == "missing"


@pytest.mark.parametrize(
    ("login", "api", "expected"),
    [(200, 200, "ok"), (400, 200, "rejected"), (403, 200, "rejected"), (200, 503, "unreachable")],
)
async def test_igdb_keys(login: int, api: int, expected: KeyStatus) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "id.twitch.tv":
            return httpx.Response(login, json={"access_token": "t", "expires_in": 5000})
        return httpx.Response(api, json=[])

    def client(secret: str) -> IgdbClient:
        http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        return IgdbClient(
            client_id="id", client_secret=secret, http_client=http, interval=0, backoff_seconds=0
        )

    assert await client("secret").check_key() == expected
    assert await client("").check_key() == "missing"
