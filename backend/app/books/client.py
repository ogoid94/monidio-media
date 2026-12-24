"""Open Library client: book search, single works and batch lookups (ARCHITECTURE §6)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, cast

import httpx

from app.core.cache import openlibrary_details_cache, openlibrary_search_cache
from app.core.config import get_settings
from app.core.upstream import (
    RequestSpacer,
    UpstreamError,
    UpstreamNotFoundError,
    request_with_retry,
)

BASE_URL = "https://openlibrary.org"
COVER_URL = "https://covers.openlibrary.org/b/id/{cover_id}-L.jpg"
SEARCH_PAGE_SIZE = 20
MIN_QUERY_LENGTH = 3
MAX_REDIRECTS = 3
_FIELDS = "key,title,author_name,first_publish_year,number_of_pages_median,cover_i"
#: Characters with a meaning in Open Library's search syntax
_QUERY_SYNTAX = re.compile(r'[:"(){}\[\]^~*?\\/!&|+-]+')
#: Open Library descriptions often end with a list of editions or links after a line
_DESCRIPTION_END = re.compile(
    r"\n\s*(?:-{3,}|\*{3,}|_{3,})\s*(?:\n|$)|\n?\(\[source\]", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class BookData:
    """A book (Open Library work) as returned by search."""

    openlibrary_id: str
    title: str
    authors: tuple[str, ...] = ()
    first_publish_year: int | None = None
    pages: int | None = None
    cover_id: int | None = None
    description: str | None = None


def cover_url(cover_id: int | None) -> str | None:
    return COVER_URL.format(cover_id=cover_id) if cover_id else None


def _positive_int(value: Any) -> int | None:
    return value if isinstance(value, int) and value > 0 else None


def parse_search_doc(doc: dict[str, Any]) -> BookData | None:
    """Parse one search result; None when it has no usable ID or title."""
    work_id = str(doc.get("key") or "").removeprefix("/works/")
    title = str(doc.get("title") or "").strip()
    if not title or not work_id.startswith("OL"):
        return None
    year = doc.get("first_publish_year")
    return BookData(
        openlibrary_id=work_id,
        title=title,
        authors=tuple(dict.fromkeys(str(a) for a in doc.get("author_name") or [] if a)),
        first_publish_year=year if isinstance(year, int) else None,
        pages=_positive_int(doc.get("number_of_pages_median")),
        cover_id=_positive_int(doc.get("cover_i")),
    )


def parse_description(value: Any) -> str | None:
    """Return the plain description, without the notes many works have after a line."""
    text = value.get("value") if isinstance(value, dict) else value
    if not isinstance(text, str):
        return None
    text = _DESCRIPTION_END.split(text.replace("\r\n", "\n"), maxsplit=1)[0]
    return text.strip() or None


class OpenLibraryClient:
    """Rate-limited Open Library client. One instance per process (`get_openlibrary_client`)."""

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient | None = None,
        contact: str | None = None,
        interval: float | None = None,
        backoff_seconds: float = 1.0,
    ) -> None:
        contact = get_settings().openlibrary_contact if contact is None else contact
        contact = contact.strip()
        agent = "SelfHostedMediaTracker/1.0"
        self._headers = {"User-Agent": f"{agent} ({contact})" if contact else agent}
        # 3 requests per second when identified, otherwise 1
        default_interval = 0.34 if contact else 1.0
        self._spacer = RequestSpacer(default_interval if interval is None else interval)
        self._backoff = backoff_seconds
        self._http = http_client or httpx.AsyncClient(
            base_url=BASE_URL, timeout=httpx.Timeout(10.0, connect=5.0)
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        response = await request_with_retry(
            lambda: self._http.get(path, params=params, headers=self._headers),
            name="Open Library",
            spacer=self._spacer,
            backoff_seconds=self._backoff,
        )
        if response.status_code == 404:
            raise UpstreamNotFoundError("Open Library doesn't know this book.")
        if response.status_code >= 400:
            raise UpstreamError(f"Open Library rejected the request ({response.status_code}).")
        try:
            data = response.json()
        except ValueError as exc:
            raise UpstreamError("Open Library sent an unreadable answer.") from exc
        return cast(dict[str, Any], data)

    async def search(self, query: str, page: int = 1) -> tuple[list[BookData], bool]:
        """Return (books, has_more) for a title or author search."""
        cleaned = " ".join(_QUERY_SYNTAX.sub(" ", query).split()).lower()
        if len(cleaned) < MIN_QUERY_LENGTH:
            return [], False
        key = (cleaned, page)
        cached = openlibrary_search_cache.get(key)
        if cached is not None:
            return cast(tuple[list[BookData], bool], cached)
        data = await self._get(
            "/search.json",
            {"q": cleaned, "page": page, "limit": SEARCH_PAGE_SIZE, "fields": _FIELDS},
        )
        books = [book for doc in data.get("docs") or [] if (book := parse_search_doc(doc))]
        result = (books, page * SEARCH_PAGE_SIZE < int(data.get("numFound") or 0))
        openlibrary_search_cache.set(key, result)
        return result

    async def fetch_batch(self, work_ids: Sequence[str]) -> dict[str, BookData]:
        """Return search data (no description) for several works with one request."""
        if not work_ids:
            return {}
        keys = " OR ".join(f"/works/{work_id}" for work_id in work_ids)
        data = await self._get(
            "/search.json", {"q": f"key:({keys})", "limit": len(work_ids), "fields": _FIELDS}
        )
        books = [book for doc in data.get("docs") or [] if (book := parse_search_doc(doc))]
        return {book.openlibrary_id: book for book in books}

    async def fetch_book(self, work_id: str) -> BookData:
        """Return one work with its description, following redirects of merged works."""
        cached = openlibrary_details_cache.get(work_id)
        if cached is not None:
            return cast(BookData, cached)

        current = work_id
        for _ in range(MAX_REDIRECTS + 1):
            work = await self._get(f"/works/{current}.json")
            kind = (work.get("type") or {}).get("key")
            if kind != "/type/redirect":
                break
            current = str(work.get("location") or "").removeprefix("/works/")
        if kind != "/type/work" or not work.get("title"):
            raise UpstreamNotFoundError("Open Library doesn't know this book.")

        found = (await self.fetch_batch([current])).get(current)
        covers = [c for c in work.get("covers") or [] if _positive_int(c)]
        book = BookData(
            openlibrary_id=current,
            title=str(work["title"]),
            authors=found.authors if found else (),
            first_publish_year=found.first_publish_year if found else None,
            pages=found.pages if found else None,
            cover_id=(found.cover_id if found else None) or (covers[0] if covers else None),
            description=parse_description(work.get("description")),
        )
        for key in {work_id, current}:
            openlibrary_details_cache.set(key, book)
        return book


_client: OpenLibraryClient | None = None


def get_openlibrary_client() -> OpenLibraryClient:
    """Return the shared client of this process."""
    global _client
    if _client is None:
        _client = OpenLibraryClient()
    return _client


async def close_openlibrary_client() -> None:
    global _client
    if _client is not None:
        await _client.close()
        _client = None
