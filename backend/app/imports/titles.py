"""Find the stored titles behind the IDs that other services use (TMDB, IMDb, TVDB)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Literal

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.anibridge import get_anibridge_mapped_show_ids
from app.catalog.exceptions import AnimeSegregationError
from app.screen.service import (
    TmdbApiClient,
    TmdbNotFoundError,
    ensure_stored,
    find_tmdb_by_external_id,
    get_overrides_map,
)

logger = logging.getLogger(__name__)

BATCH_SIZE = 25
MAX_CONCURRENT_REQUESTS = 10

type MediaKey = tuple[str, int | None, str | None, int | None]


@dataclass(slots=True)
class TitleRef:
    """A movie or show as another service identifies it."""

    kind: Literal["movie", "tv"]
    title: str
    year: int | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None
    tvdb_id: int | None = None


def media_key(ref: TitleRef) -> MediaKey:
    return (ref.kind, ref.tmdb_id, ref.imdb_id, ref.tvdb_id)


@dataclass(slots=True)
class ResolvedTitles:
    """What the references stand for. Each one ends up in exactly one of these."""

    media_ids: dict[MediaKey, uuid.UUID] = field(default_factory=dict)
    #: Anime is never stored as a TMDB title; it is saved on AniList entries (AN-SEG-4)
    anime_tmdb_ids: dict[MediaKey, int] = field(default_factory=dict)
    #: Reason a title was not found
    problems: dict[MediaKey, str] = field(default_factory=dict)
    #: Those of `problems` that TMDB may answer the next time
    unavailable: set[MediaKey] = field(default_factory=set)


@asynccontextmanager
async def _own_client() -> AsyncGenerator[TmdbApiClient, None]:
    async with httpx.AsyncClient(
        base_url="https://api.themoviedb.org/3",
        timeout=httpx.Timeout(10.0, connect=5.0),
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=20),
    ) as http:
        yield TmdbApiClient(http_client=http)


async def _mapped_anime(session: AsyncSession, refs: Iterable[TitleRef]) -> dict[MediaKey, int]:
    """Return the shows that AniBridge knows as anime, so TMDB isn't asked about them."""
    shows = {media_key(r): r.tmdb_id for r in refs if r.kind == "tv" and r.tmdb_id is not None}
    if not shows or session.get_bind().dialect.name != "postgresql":
        return {}
    overrides = await get_overrides_map(session, "tv")
    mapped = await get_anibridge_mapped_show_ids(session, list(shows.values()))
    return {
        key: tmdb_id
        for key, tmdb_id in shows.items()
        if tmdb_id in mapped and overrides.get(tmdb_id) != "force_show"
    }


async def resolve_titles(
    session: AsyncSession,
    refs: Iterable[TitleRef],
    *,
    tmdb_client: TmdbApiClient | None = None,
) -> ResolvedTitles:
    """Find and store every title once.

    Commits while it works, so it must run before a transaction-scoped lock is taken.
    """
    if tmdb_client is None:
        async with _own_client() as client:
            return await _resolve_all(session, refs, client, prewarm=True)
    return await _resolve_all(session, refs, tmdb_client, prewarm=False)


async def _resolve_all(
    session: AsyncSession, refs: Iterable[TitleRef], client: TmdbApiClient, *, prewarm: bool
) -> ResolvedTitles:
    unique: dict[MediaKey, TitleRef] = {}
    for ref in refs:
        unique.setdefault(media_key(ref), ref)
    resolved = ResolvedTitles(anime_tmdb_ids=await _mapped_anime(session, unique.values()))
    pending = [ref for key, ref in unique.items() if key not in resolved.anime_tmdb_ids]
    for start in range(0, len(pending), BATCH_SIZE):
        batch = pending[start : start + BATCH_SIZE]
        if prewarm:
            await _prewarm_details(session, batch, client)
        for ref in batch:
            await _resolve(session, ref, client, resolved)
    return resolved


async def _load_known_ids(session: AsyncSession, refs: list[TitleRef]) -> set[tuple[str, str]]:
    """Return the (kind, TMDB or IMDb ID) pairs that are stored already."""
    rows = await session.execute(
        text(
            """
            SELECT 'movie', tmdb_id, imdb_id FROM movies
            WHERE tmdb_id = ANY(:tmdb_ids) OR imdb_id = ANY(:imdb_ids)
            UNION ALL SELECT 'tv', tmdb_id, imdb_id FROM shows
            WHERE tmdb_id = ANY(:tmdb_ids) OR imdb_id = ANY(:imdb_ids)
            """
        ),
        {
            "tmdb_ids": [ref.tmdb_id for ref in refs if ref.tmdb_id is not None],
            "imdb_ids": [ref.imdb_id for ref in refs if ref.imdb_id],
        },
    )
    return {(kind, str(external_id)) for kind, *ids in rows for external_id in ids if external_id}


async def _prewarm_details(
    session: AsyncSession, refs: list[TitleRef], client: TmdbApiClient
) -> None:
    """Load the details of titles that aren't stored yet at the same time, into the cache."""
    known = await _load_known_ids(session, refs)
    slots = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async def load(ref: TitleRef) -> None:
        async with slots:
            try:
                tmdb_id = ref.tmdb_id
                if tmdb_id is None:
                    found = await client.find_by_external_id(str(ref.imdb_id))
                    results = found.get(f"{ref.kind}_results") or [{}]
                    tmdb_id = results[0].get("id")
                if tmdb_id is not None and (ref.kind, str(tmdb_id)) not in known:
                    await client.fetch_details(
                        ref.kind,
                        tmdb_id,
                        append_to_response="credits,keywords,external_ids",
                        use_cache=True,
                    )
            except Exception as exc:
                logger.debug("Loading %s ahead failed: %s", media_key(ref), exc)

    missing = [
        ref
        for ref in refs
        if (ref.tmdb_id is not None or ref.imdb_id)
        and not {(ref.kind, str(ref.tmdb_id)), (ref.kind, str(ref.imdb_id))} & known
    ]
    await asyncio.gather(*(load(ref) for ref in missing))


async def _resolve(
    session: AsyncSession, ref: TitleRef, client: TmdbApiClient, resolved: ResolvedTitles
) -> None:
    key = media_key(ref)
    tmdb_id = ref.tmdb_id
    try:
        async with session.begin_nested():
            if tmdb_id is None:
                tmdb_id = await find_tmdb_by_external_id(
                    session, ref.kind, imdb_id=ref.imdb_id, tvdb_id=ref.tvdb_id, tmdb_client=client
                )
            if tmdb_id is None:
                resolved.problems[key] = "Not found on TMDB"
                return
            resolved.media_ids[key] = await ensure_stored(
                session, ref.kind, tmdb_id, tmdb_client=client, reject_anime=True
            )
    except AnimeSegregationError:
        assert tmdb_id is not None
        resolved.anime_tmdb_ids[key] = tmdb_id
    except TmdbNotFoundError:
        resolved.problems[key] = "Not found on TMDB"
    except Exception as exc:
        resolved.problems[key] = f"Failed to fetch TMDB details: {exc}"
        resolved.unavailable.add(key)
