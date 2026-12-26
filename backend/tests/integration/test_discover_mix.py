"""The mixed Discover order of movies, TV and anime (PRD D-12)."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from decimal import Decimal
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime import service as anime
from app.anime.models import AnimeEntry
from app.catalog.models import Media
from app.core import cache
from app.core.errors import ValidationError
from app.screen.client import TmdbApiClient
from app.screen.mix import POOL_PAGES
from app.screen.models import ImdbRating, ImdbTitle, ImdbTmdbMap, TmdbExternal
from app.screen.schemas import ScreenPageResponse
from app.screen.service import assemble_live_page

pytestmark = pytest.mark.docker

ClientFactory = Callable[[int], TmdbApiClient]


async def _add_anime(session: AsyncSession, count: int) -> None:
    """Anime 1 is the most popular one on AniList and the least known one on MAL."""
    media = [Media(kind="anime", title=f"Anime {i}", anilist_id=i) for i in range(1, count + 1)]
    session.add_all(media)
    await session.flush()
    session.add_all(
        AnimeEntry(
            media_id=m.id,
            anilist_id=m.anilist_id,
            title_english=m.title,
            anilist_url=f"https://anilist.co/anime/{m.anilist_id}",
            anilist_popularity=10_000 - (m.anilist_id or 0),
            genres=["Drama"] if (m.anilist_id or 0) % 2 else ["Comedy"],
        )
        for m in media
    )
    await session.commit()


async def _all_anime(session: AsyncSession, **filters: Any) -> list[int]:
    ids: list[int] = []
    cursor = None
    while True:
        page = await anime.list_anime(session, sort="mix", limit=7, cursor=cursor, **filters)
        ids += [item.anilist_id for item in page.items]
        cursor = page.next_cursor
        if cursor is None:
            return ids


async def test_anime_mix_shuffles_the_most_popular(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(anime, "MIX_POOL_SIZE", 30)
    await _add_anime(db_session, 50)

    first, second = await _all_anime(db_session), await _all_anime(db_session)
    # Every page together: exactly the 30 most popular ones, each once, in another order each time
    assert sorted(first) == sorted(second) == list(range(1, 31))
    assert first != second
    assert first != sorted(first)

    # The pool is taken from the titles that match the filters
    assert sorted(await _all_anime(db_session, genre=["Drama"])) == list(range(1, 51, 2))


async def test_anime_search_is_never_shuffled(db_session: AsyncSession) -> None:
    await _add_anime(db_session, 30)
    page = await anime.list_anime(db_session, sort="mix", q="Anime 1", limit=5)
    assert [item.anilist_id for item in page.items] == [1, 10, 11, 12, 13]


async def test_anime_mix_through_the_api(
    db_session: AsyncSession, async_client: httpx.AsyncClient, user_headers: dict[str, str]
) -> None:
    await _add_anime(db_session, 30)
    params: dict[str, str] = {"sort": "mix", "limit": "20"}
    first = (await async_client.get("/api/v1/anime", params=params, headers=user_headers)).json()
    second = (
        await async_client.get(
            "/api/v1/anime", params={**params, "cursor": first["next_cursor"]}, headers=user_headers
        )
    ).json()
    ids = [item["anilist_id"] for item in first["items"] + second["items"]]
    assert sorted(ids) == list(range(1, 31))
    # A cursor of another order has no seed
    popular = (await async_client.get("/api/v1/anime?limit=5", headers=user_headers)).json()
    bad = await async_client.get(
        "/api/v1/anime", params={**params, "cursor": popular["next_cursor"]}, headers=user_headers
    )
    assert bad.status_code == 400


@pytest_asyncio.fixture
async def tmdb(db_session: AsyncSession) -> AsyncGenerator[tuple[ClientFactory, list[Any]], None]:
    """A TMDB with a chosen number of good titles (ID = place in the popularity list)."""
    cache.clear_all_caches()
    requests: list[Any] = []
    clients: list[httpx.AsyncClient] = []

    def make(good_titles: int) -> TmdbApiClient:
        def handler(request: httpx.Request) -> httpx.Response:
            params = request.url.params
            requests.append(params)
            total = good_titles if "vote_count.gte" in params else 5000
            page = int(params["page"])
            ids = range((page - 1) * 20 + 1, min(page * 20, total) + 1)
            return httpx.Response(
                200,
                json={
                    "page": page,
                    "total_results": total,
                    "total_pages": -(-total // 20),
                    "results": [
                        {"id": i, "title": f"M{i}", "name": f"M{i}", "original_language": "en"}
                        for i in ids
                    ],
                },
            )

        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        clients.append(http_client)
        return TmdbApiClient(api_key="test", http_client=http_client)

    # Known titles, so that no details are requested
    db_session.add_all(
        TmdbExternal(kind=kind, tmdb_id=i, imdb_id=None, has_anime_keyword=False)
        for kind in ("movie", "tv")
        for i in range(1, 20 * POOL_PAGES + 1)
    )
    await db_session.commit()
    yield make, requests
    for client in clients:
        await client.aclose()
    cache.clear_all_caches()


async def _pages(
    session: AsyncSession, client: TmdbApiClient, count: int, **filters: Any
) -> list[ScreenPageResponse]:
    pages: list[ScreenPageResponse] = []
    cursor = None
    for _ in range(count):
        page = await assemble_live_page(
            session, "movie", sort_by="mix", cursor=cursor, tmdb_client=client, **filters
        )
        pages.append(page)
        cursor = page.next_cursor
        if cursor is None:
            break
    return pages


async def test_movie_mix_covers_the_pool_once(
    db_session: AsyncSession, tmdb: tuple[ClientFactory, list[Any]]
) -> None:
    make, requests = tmdb
    client = make(5000)
    pages = await _pages(db_session, client, 30)
    ids = [item.tmdb_id for page in pages for item in page.items]
    assert sorted(ids) == list(range(1, 20 * POOL_PAGES + 1))
    assert all(len(page.items) == 20 for page in pages)
    assert pages[-1].next_cursor is None
    # The first page alone already reaches beyond the top of the list, and changes every time
    first = [item.tmdb_id for item in pages[0].items]
    assert max(first) - min(first) > 40
    again = await _pages(db_session, client, 1)
    assert [item.tmdb_id for item in again[0].items] != first
    # Badly rated titles are left out, and each page of TMDB is requested once
    assert {params["vote_average.gte"] for params in requests} == {"6.5"}
    assert {params["sort_by"] for params in requests} == {"popularity.desc"}
    assert len(requests) == POOL_PAGES


async def test_rare_filters_still_find_titles(
    db_session: AsyncSession, tmdb: tuple[ClientFactory, list[Any]]
) -> None:
    make, requests = tmdb
    pages = await _pages(db_session, make(3), 2)
    assert all(len(page.items) == 20 for page in pages)
    assert "vote_count.gte" not in requests[-1]


async def test_own_rating_filters_win(
    db_session: AsyncSession, tmdb: tuple[ClientFactory, list[Any]]
) -> None:
    make, requests = tmdb
    await _pages(db_session, make(500), 1, min_rating=5, min_votes=10)
    assert (requests[0]["vote_average.gte"], requests[0]["vote_count.gte"]) == ("5", "10")


async def test_tv_mix_has_no_talk_shows_unless_asked(
    db_session: AsyncSession, tmdb: tuple[ClientFactory, list[Any]]
) -> None:
    make, requests = tmdb
    client = make(500)
    await assemble_live_page(
        db_session, "tv", sort_by="mix", excluded_genre=["Soap"], tmdb_client=client
    )
    assert requests[-1]["without_genres"] == "10766,10767,10763"
    await assemble_live_page(db_session, "tv", sort_by="mix", genre=["Talk"], tmdb_client=client)
    assert "without_genres" not in requests[-1]


async def test_cursor_of_another_order_is_refused(
    db_session: AsyncSession, tmdb: tuple[ClientFactory, list[Any]]
) -> None:
    client = tmdb[0](500)
    popular = await assemble_live_page(db_session, "movie", tmdb_client=client)
    with pytest.raises(ValidationError):
        await assemble_live_page(
            db_session, "movie", sort_by="mix", cursor=popular.next_cursor, tmdb_client=client
        )


async def test_mix_with_imdb_filters(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.screen.imdb_discover.MIX_POOL_SIZE", 60)
    numbers = range(1, 101)
    db_session.add_all(
        ImdbRating(tconst=f"tt{i:07d}", rating=Decimal("8.0"), votes=100_000 - i) for i in numbers
    )
    await db_session.flush()
    db_session.add_all(
        ImdbTitle(
            tconst=f"tt{i:07d}",
            section="movie",
            title_type="movie",
            primary_title=f"Film {i}",
            original_title=f"Film {i}",
            start_year=2000,
            genres=["Drama"],
            is_adult=False,
            rating=Decimal("8.0"),
            votes=100_000 - i,
            wr=Decimal("7.9"),
        )
        for i in numbers
    )
    db_session.add_all(
        ImdbTmdbMap(
            tconst=f"tt{i:07d}",
            tmdb_id=i,
            tmdb_kind="movie",
            poster_path="/p.jpg",
            tmdb_vote_average=Decimal("7.5"),
            is_anime=False,
        )
        for i in numbers
    )
    await db_session.commit()
    client = TmdbApiClient(api_key="test")
    runs = []
    for _ in range(2):
        pages = await _pages(db_session, client, 10, min_imdb_rating=7)
        runs.append([item.tmdb_id for page in pages for item in page.items])
    assert sorted(runs[0]) == sorted(runs[1]) == list(range(1, 61))
    assert runs[0] != runs[1]
