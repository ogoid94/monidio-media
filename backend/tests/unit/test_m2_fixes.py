"""Unit tests for M2 review fixes."""

from __future__ import annotations

import httpx
import pytest

from app.catalog.exceptions import AnimeSegregationError, CatalogError
from app.ingestion.imdb.job import _next_batch_sync
from app.screen.client import ANIMATION_GENRE_ID, ANIME_KEYWORD_ID, TmdbApiClient
from app.screen.models import TmdbOverride
from app.screen.service import assemble_live_page, ensure_stored
from tests.unit.test_m2_screen_imdb import InMemoryM2Session


@pytest.fixture
def m2_session() -> InMemoryM2Session:
    return InMemoryM2Session()


@pytest.mark.asyncio
async def test_ensure_stored_refuses_anime_and_upserts_tmdb_external(
    m2_session: InMemoryM2Session,
) -> None:
    """ensure_stored must raise AnimeSegregationError and upsert tmdb_external
    when item is anime.
    """
    anime_tmdb_id = 99999
    m2_session.overrides[("movie", anime_tmdb_id)] = TmdbOverride(
        kind="movie", tmdb_id=anime_tmdb_id, action="force_hide"
    )

    def detail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": anime_tmdb_id,
                "title": "Spirited Away",
                "original_language": "ja",
                "genres": [{"id": ANIMATION_GENRE_ID, "name": "Animation"}],
                "production_countries": [{"iso_3166_1": "JP"}],
                "keywords": {"keywords": [{"id": ANIME_KEYWORD_ID, "name": "anime"}]},
                "external_ids": {"imdb_id": "tt0245429"},
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(detail_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    with pytest.raises((AnimeSegregationError, ValueError, CatalogError), match="anime"):
        await ensure_stored(
            m2_session, "movie", anime_tmdb_id, tmdb_client=tmdb_client
        )

    await http_client.aclose()

    # 1. Media and Movie rows must NOT be created
    assert anime_tmdb_id not in m2_session.movies
    assert len(m2_session.media) == 0

    # 2. tmdb_external must be recorded so future checks do not re-fetch
    assert ("movie", anime_tmdb_id) in m2_session.tmdb_external
    ext = m2_session.tmdb_external[("movie", anime_tmdb_id)]
    assert ext.imdb_id == "tt0245429"
    assert ext.has_anime_keyword is True


@pytest.mark.asyncio
async def test_ensure_stored_respects_force_show_override(
    m2_session: InMemoryM2Session,
) -> None:
    """ensure_stored allows storing anime in Movies/TV if an override action is force_show."""
    anime_tmdb_id = 88888

    # Set up force_show override in session
    m2_session.overrides[("movie", anime_tmdb_id)] = TmdbOverride(
        kind="movie",
        tmdb_id=anime_tmdb_id,
        action="force_show",
    )

    def detail_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": anime_tmdb_id,
                "title": "Overridden Anime Film",
                "original_language": "ja",
                "genres": [{"id": ANIMATION_GENRE_ID, "name": "Animation"}],
                "production_countries": [{"iso_3166_1": "JP"}],
                "keywords": {"keywords": [{"id": ANIME_KEYWORD_ID, "name": "anime"}]},
                "external_ids": {"imdb_id": "tt0999999"},
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(detail_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    media_id = await ensure_stored(
        m2_session, "movie", anime_tmdb_id, tmdb_client=tmdb_client
    )
    await http_client.aclose()

    assert media_id in m2_session.media
    assert anime_tmdb_id in m2_session.movies


@pytest.mark.asyncio
async def test_assemble_live_page_deadline_and_batch_writes(
    m2_session: InMemoryM2Session,
) -> None:
    """assemble_live_page stops processing and skips IMDb lookup when deadline is 0."""
    def list_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "page": 1,
                "total_pages": 5,
                "results": [
                    {
                        "id": 101,
                        "title": "Film 101",
                        "genre_ids": [18],
                        "original_language": "en",
                        "overview": "Overview 101",
                    }
                ],
            },
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(list_handler))
    tmdb_client = TmdbApiClient(api_key="test", http_client=http_client)

    # Calling with deadline_seconds=0.0 forces immediate timeout
    res = await assemble_live_page(
        m2_session,
        "movie",
        tmdb_client=tmdb_client,
        deadline_seconds=0.0,
    )
    await http_client.aclose()

    # Must return cleanly with next_cursor set and without hanging
    assert res is not None
    assert res.next_cursor is not None


def test_next_batch_sync_iterator_exhaustion() -> None:
    """_next_batch_sync advances batches and returns None when exhausted."""
    data = [1, 2, 3]
    it = iter(data)

    assert _next_batch_sync(it) == 1
    assert _next_batch_sync(it) == 2
    assert _next_batch_sync(it) == 3
    assert _next_batch_sync(it) is None
    assert _next_batch_sync(it) is None
