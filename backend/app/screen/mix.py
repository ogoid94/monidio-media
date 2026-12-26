"""The mixed Discover order: popular, well-rated titles in random order (PRD D-12).

TMDB can't sort randomly. So the first pages of its popularity list, without titles that few
people rated or that were rated badly, are read in random order. Four pages at a time are
shuffled together, so that every page of results has better and lesser known titles.
"""

from __future__ import annotations

import asyncio
import random
from typing import Any, Literal

from app.core.errors import ValidationError
from app.core.pagination import decode_cursor, decode_position, encode_cursor, shuffle_seed
from app.screen.client import TmdbApiClient

MIX_SORT = "mix"
#: 20 pages of 20 titles
POOL_PAGES = 20
MIX_POOL_SIZE = 20 * POOL_PAGES
PAGES_PER_BLOCK = 4
#: With fewer titles than this, the quality rules are left out, e.g. for a rare language
MIN_POOL_TITLES = 60

#: What a title needs, unless the user's own filters say otherwise
_QUALITY: dict[str, dict[str, Any]] = {
    "movie": {"vote_average.gte": 6.5, "vote_count.gte": 300},
    "tv": {"vote_average.gte": 7.0, "vote_count.gte": 100},
}
_TALK_AND_NEWS = "10767,10763"


def _with_quality(kind: Literal["movie", "tv"], params: dict[str, Any]) -> dict[str, Any]:
    result = {**_QUALITY[kind], **params}
    if kind == "tv" and "with_genres" not in params:
        hidden = params.get("without_genres")
        result["without_genres"] = f"{hidden},{_TALK_AND_NEWS}" if hidden else _TALK_AND_NEWS
    return result


class MixedPool:
    """Pages of TMDB Discover in random order, read by the page assembly like one long list.

    The cursor keeps the seed and the size of the pool, so "Load more" continues the same order.
    """

    def __init__(
        self,
        client: TmdbApiClient,
        kind: Literal["movie", "tv"],
        params: dict[str, Any],
        cursor: str | None,
    ) -> None:
        self._client = client
        self._kind = kind
        self._params = params
        self._seed = shuffle_seed(cursor)
        #: 0 until the first page has told how many there are
        self._pages = decode_position(cursor, "n")
        self._quality = True
        if cursor:
            self._quality = bool(decode_cursor(cursor, required_keys=("f",))["f"])
        if self._pages > POOL_PAGES:
            raise ValidationError("Malformed pagination cursor.", status_code=400)

    def cursor(self, block: int, index: int) -> str:
        """Return the cursor of a position; block and index as in the other live lists."""
        return encode_cursor(
            {
                "p": block,
                "i": index,
                "seed": self._seed,
                "n": self._pages,
                "f": int(self._quality),
            }
        )

    async def _fetch(self, page: int) -> dict[str, Any]:
        params = _with_quality(self._kind, self._params) if self._quality else self._params
        return await self._client.fetch_upstream_list_page(
            self._kind, mode="discover", page=page, discover_params=params
        )

    async def _measure(self) -> None:
        first = await self._fetch(1)
        if int(first.get("total_results") or 0) < MIN_POOL_TITLES:
            self._quality = False
            first = await self._fetch(1)
        self._pages = max(1, min(int(first.get("total_pages") or 1), POOL_PAGES))

    async def fetch_block(self, block: int) -> dict[str, Any]:
        """Return the shuffled titles of one block in the form of a TMDB page."""
        if not self._pages:
            await self._measure()
        order = random.Random(self._seed).sample(  # noqa: S311
            range(1, self._pages + 1), self._pages
        )
        start = (block - 1) * PAGES_PER_BLOCK
        pages = await asyncio.gather(
            *(self._fetch(page) for page in order[start : start + PAGES_PER_BLOCK])
        )
        results = [item for page in pages for item in page.get("results") or []]
        random.Random(f"{self._seed}:{block}").shuffle(results)  # noqa: S311
        return {"results": results, "total_pages": -(-self._pages // PAGES_PER_BLOCK)}
