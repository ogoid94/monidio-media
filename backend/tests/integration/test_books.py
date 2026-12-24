"""Books: Open Library client, search, detail and refresh (S-7, S-17)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.books import service as books
from app.books.client import BASE_URL, OpenLibraryClient, parse_description
from app.books.models import Book
from app.catalog.models import Media
from app.core.pagination import encode_cursor

pytestmark = [pytest.mark.docker, pytest.mark.usefixtures("clean_provider_caches")]

SessionMaker = async_sessionmaker[AsyncSession]
Handler = Callable[[httpx.Request], httpx.Response]

DOC = {
    "key": "/works/OL1W",
    "title": "The Hobbit",
    "author_name": ["J.R.R. Tolkien"],
    "first_publish_year": 1937,
    "number_of_pages_median": 310,
    "cover_i": 14627509,
}
WORK = {
    "key": "/works/OL1W",
    "title": "The Hobbit",
    "type": {"key": "/type/work"},
    "description": {
        "type": "/type/text",
        "value": "A hobbit leaves home.\r\n\r\n----------\r\nAlso contained in",
    },
}


class OpenLibrary:
    """Fake Open Library that records requests."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.docs: list[dict[str, Any]] = [DOC]
        self.works: dict[str, dict[str, Any]] = {"OL1W": WORK}
        self.failures: list[int] = []
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("unreachable")
        if self.failures:
            return httpx.Response(self.failures.pop(0))
        if request.url.path == "/search.json":
            docs = self.docs
            query = request.url.params["q"]
            if query.startswith("key:("):
                docs = [d for d in docs if d["key"] in query]
            return httpx.Response(200, json={"numFound": len(docs), "docs": docs})
        work = self.works.get(request.url.path.split("/")[-1].removesuffix(".json"))
        return httpx.Response(200, json=work) if work else httpx.Response(404)


def make_client(handler: Handler, contact: str = "") -> OpenLibraryClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE_URL)
    return OpenLibraryClient(http_client=http, contact=contact, interval=0, backoff_seconds=0)


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> OpenLibrary:
    fake = OpenLibrary()
    client = make_client(fake)
    monkeypatch.setattr(books, "get_openlibrary_client", lambda: client)
    return fake


async def test_search_returns_cards_with_status(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], library: OpenLibrary
) -> None:
    await async_client.post(
        "/api/v1/library/quick",
        headers=user_headers,
        json={"kind": "book", "external_id": "OL1W", "status": "watching"},
    )
    library.docs = [DOC, {"key": "/works/OL2W", "title": "No details"}, {"title": "No key"}]
    response = await async_client.get(
        "/api/v1/books", headers=user_headers, params={"q": ' The: "Hobbit" (*) '}
    )
    first, second = response.json()["items"]
    assert (first["external_id"], first["subtitle"]) == ("OL1W", "J.R.R. Tolkien")
    assert (first["release_year"], first["library_status"]) == (1937, "watching")
    assert first["poster_path"].endswith("/14627509-L.jpg")
    assert (second["external_id"], second["poster_path"]) == ("OL2W", None)
    assert library.requests[-1].url.params["q"] == "the hobbit"

    # Same search again comes from the cache; short ones never leave the app
    count = len(library.requests)
    await async_client.get("/api/v1/books", headers=user_headers, params={"q": "the hobbit"})
    short = await async_client.get("/api/v1/books", headers=user_headers, params={"q": "a?"})
    assert short.json()["items"] == []
    assert len(library.requests) == count


async def test_book_is_stored_only_when_tracked(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    session_factory: SessionMaker,
    library: OpenLibrary,
) -> None:
    detail = (await async_client.get("/api/v1/books/OL1W", headers=user_headers)).json()
    assert (detail["title"], detail["authors"]) == ("The Hobbit", ["J.R.R. Tolkien"])
    assert (detail["pages"], detail["description"]) == (310, "A hobbit leaves home.")
    async with session_factory() as session:
        assert (await session.scalars(select(Book))).all() == []

    saved = await async_client.put(
        "/api/v1/library",
        headers=user_headers,
        json={"media_id": detail["media_id"], "status": "plan_to_watch"},
    )
    assert (saved.json()["title"], saved.json()["release_year"]) == ("The Hobbit", 1937)

    # Open Library down: the tracked book and the library still work, only search fails (S-17)
    library.down = True
    stored = await async_client.get("/api/v1/books/OL1W", headers=user_headers)
    assert stored.json() == detail
    assert (await async_client.get("/api/v1/library", headers=user_headers)).status_code == 200
    search = await async_client.get("/api/v1/books", headers=user_headers, params={"q": "dune"})
    assert search.status_code == 502
    assert "Open Library" in search.json()["detail"]
    other = await async_client.get("/api/v1/books/OL5W", headers=user_headers)
    assert other.status_code == 502


async def test_unknown_and_invalid_books(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], library: OpenLibrary
) -> None:
    unknown = await async_client.get("/api/v1/books/OL404W", headers=user_headers)
    assert unknown.status_code == 404
    count = len(library.requests)
    for bad in ("OL1M", "123", "OL1W.json", "OL1W%2F..%2Fx"):
        response = await async_client.get(f"/api/v1/books/{bad}", headers=user_headers)
        assert response.status_code in (404, 422)
    assert len(library.requests) == count


async def test_malformed_cursors_are_rejected(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], library: OpenLibrary
) -> None:
    for value in ("a", None, -1, 10**30):
        response = await async_client.get(
            "/api/v1/books",
            headers=user_headers,
            params={"q": "dune", "cursor": encode_cursor({"page": value})},
        )
        assert response.status_code == 400, value
    assert library.requests == []


async def test_merged_work_is_followed(
    async_client: httpx.AsyncClient, user_headers: dict[str, str], library: OpenLibrary
) -> None:
    library.works["OL9W"] = {"type": {"key": "/type/redirect"}, "location": "/works/OL1W"}
    detail = (await async_client.get("/api/v1/books/OL9W", headers=user_headers)).json()
    assert (detail["external_id"], detail["title"]) == ("OL1W", "The Hobbit")
    # A loop ends with "not found" instead of running forever
    library.works["OL8W"] = {"type": {"key": "/type/redirect"}, "location": "/works/OL8W"}
    loop = await async_client.get("/api/v1/books/OL8W", headers=user_headers)
    assert loop.status_code == 404


async def test_retries_and_identification() -> None:
    fake = OpenLibrary()
    fake.failures = [429, 503]
    client = make_client(fake, contact="me@example.com")
    assert (await client.search("hobbit"))[0][0].title == "The Hobbit"
    assert len(fake.requests) == 3
    assert "me@example.com" in fake.requests[0].headers["User-Agent"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("  ", None),
        ("Plain", "Plain"),
        ("Text\n\n([source][1])\n\n  [1]: http://x", "Text"),
        ("Two - parts\n---\nContains: other", "Two - parts"),
        ({"value": "Object"}, "Object"),
        (5, None),
    ],
)
def test_parse_description(raw: Any, expected: str | None) -> None:
    assert parse_description(raw) == expected


async def test_refresh_updates_old_books_in_batches(
    session_factory: SessionMaker, sample_titles: dict[str, Media]
) -> None:
    fake = OpenLibrary()
    fake.docs = [
        {"key": "/works/OL893415W", "title": "Dune (new)", "number_of_pages_median": 592},
    ]
    client = make_client(fake)
    # Recent books are left alone
    assert await books.run_book_refresh(session_factory=session_factory, client=client) == {
        "refreshed": 0, "failed": 0
    }
    assert fake.requests == []

    async with session_factory() as session:
        await session.execute(update(Book).values(fetched_at=datetime.now(UTC) - timedelta(40)))
        await session.commit()
    fake.down = True
    failed = await books.run_book_refresh(session_factory=session_factory, client=client)
    assert failed == {"refreshed": 0, "failed": 1}
    fake.down = False
    done = await books.run_book_refresh(session_factory=session_factory, client=client)
    assert done == {"refreshed": 1, "failed": 0}
    async with session_factory() as session:
        book = (await session.scalars(select(Book))).one()
        media = await session.get_one(Media, book.media_id)
    # The library searches and sorts by the title of the media row
    assert (book.title, media.title, media.release_year) == ("Dune (new)", "Dune (new)", 1965)
    # New values are stored, missing ones don't erase what was known
    assert (book.pages, book.authors, book.first_publish_year) == (592, ["Frank Herbert"], 1965)
