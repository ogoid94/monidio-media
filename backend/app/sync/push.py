"""Send what was watched or planned in the app to the connected account (SY-7)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.anime.service import (
    find_tmdb_titles,
    find_tvdb_shows,
    get_anime_summaries_by_media_ids,
    load_anime_movie_lookup,
    load_anime_show_lookup,
)
from app.catalog.service import Media
from app.core.upstream import UpstreamError
from app.screen.service import TmdbApiClient, fetch_imdb_ids, get_screen_summaries_by_media_ids
from app.sync.accounts import MAX_FAILURES_IN_A_ROW, Account, Outgoing
from app.sync.cinemeta import CinemetaClient, Series
from app.sync.ledger import Ledger
from app.sync.remote import WHOLE, Kind, RemoteTitle, episode_key, is_imdb_id
from app.tracking.models import LibraryEntry, WatchEvent

POSTER_URL = "https://image.tmdb.org/t/p/w500{path}"


@dataclass(slots=True)
class _Tracked:
    """A title of the user with its watched positions."""

    media: Media
    #: Watching and Plan to watch belong in the library of a player, finished titles don't
    is_wanted: bool = False
    plays: dict[tuple[int | None, int | None], datetime] = field(default_factory=dict)


async def _load_tracked(
    session: AsyncSession, user_id: uuid.UUID, since: datetime | None
) -> list[_Tracked]:
    """Return movies, shows and anime that changed since the last upload (or all)."""
    found: dict[uuid.UUID, _Tracked] = {}
    changed_at: dict[uuid.UUID, datetime] = {}
    entries = await session.execute(
        select(
            Media,
            LibraryEntry.status,
            func.greatest(
                LibraryEntry.created_at, LibraryEntry.updated_at, LibraryEntry.status_updated_at
            ),
        )
        .join(LibraryEntry, LibraryEntry.media_id == Media.id)
        .where(LibraryEntry.user_id == user_id, Media.kind.in_(("movie", "tv", "anime")))
    )
    for media, status, changed in entries:
        found[media.id] = _Tracked(media, status in ("watching", "plan_to_watch"))
        changed_at[media.id] = changed
    events = await session.execute(
        select(
            WatchEvent.media_id,
            WatchEvent.season_number,
            WatchEvent.episode_number,
            func.max(func.coalesce(WatchEvent.watched_at, WatchEvent.created_at)),
            func.max(WatchEvent.created_at),
        )
        .where(WatchEvent.user_id == user_id)
        .group_by(WatchEvent.media_id, WatchEvent.season_number, WatchEvent.episode_number)
    )
    for media_id, season, episode, watched_at, created_at in events:
        if media_id in found:
            found[media_id].plays[(season, episode)] = watched_at
            changed_at[media_id] = max(changed_at[media_id], created_at)
    return [
        tracked
        for media_id, tracked in found.items()
        if since is None or changed_at[media_id] > since
    ]


class Pusher:
    """Compares the app with the ledger and sends the difference. It never removes anything."""

    def __init__(
        self,
        maker: async_sessionmaker[AsyncSession],
        ledger: Ledger,
        account: Account,
        cinemeta: CinemetaClient,
        *,
        tmdb_client: TmdbApiClient | None,
        now: datetime,
    ) -> None:
        self._maker = maker
        self._ledger = ledger
        self._account = account
        self._cinemeta = cinemeta
        self._tmdb = tmdb_client
        self._now = now
        #: Shows that could not be looked up; the next sync tries again
        self.postponed = 0
        self._unclear_movies: set[int] = set()

    async def run(self, since: datetime | None) -> int:
        """Return how many titles were sent."""
        async with self._maker() as session:
            tracked = await _load_tracked(session, self._ledger.connection.user_id, since)
            outgoing = await self._collect_screen(session, tracked)
            outgoing += await self._collect_anime(session, tracked)
            await session.commit()  # keeps the IMDb IDs that were looked up
        if not outgoing:
            return 0
        sent = await self._account.send(outgoing, self._now)
        self.postponed += sent.postponed
        media_ids = {(o.title.kind, o.title.external_id): o.media_id for o in outgoing}
        await self._ledger.save_sent(
            sent.titles, [media_ids[(title.kind, title.external_id)] for title in sent.titles]
        )
        return sent.changed

    def _compare(
        self,
        kind: Kind,
        external_id: str,
        title: str | None,
        *,
        watched: dict[str, datetime],
        is_wanted: bool,
    ) -> RemoteTitle | None:
        """Return what the account has never had of a title; None when that is nothing."""
        known = self._ledger.find(kind, external_id)
        seen = known.watched if known else {}
        missing = {key: date for key, date in watched.items() if key not in seen}
        is_missing = is_wanted and not (known and known.in_library)
        if not missing and not is_missing:
            return None
        return RemoteTitle(
            external_id=external_id,
            kind=kind,
            title=known.title if known else title or external_id,
            version=0,
            in_library=is_missing,
            watched={**missing},
        )

    async def _collect_screen(
        self, session: AsyncSession, tracked: list[_Tracked]
    ) -> list[Outgoing]:
        """Movies and shows: the numbers are the same everywhere, except those of specials."""
        titles = [t for t in tracked if t.media.kind != "anime"]
        details = await get_screen_summaries_by_media_ids(session, [t.media.id for t in titles])
        known_ids = {media_id: i.external_id for media_id, i in self._ledger.by_media_id().items()}
        outgoing = []
        for item in titles:
            detail = details.get(item.media.id) or {}
            external_id = known_ids.get(item.media.id) or detail.get("imdb_id")
            if not external_id and self._account.accepts_tmdb_ids:
                external_id = f"tmdb:{item.media.tmdb_id}"
            if not external_id:
                continue
            has_same_specials = not is_imdb_id(external_id)
            watched = {}
            for (season, episode), date in item.plays.items():
                if item.media.kind == "movie":
                    watched[WHOLE] = date
                elif season is not None and episode is not None and (season or has_same_specials):
                    watched[episode_key(season, episode)] = date
            title = self._compare(
                "movie" if item.media.kind == "movie" else "tv",
                external_id,
                detail.get("title") or item.media.title,
                watched=watched,
                is_wanted=item.is_wanted,
            )
            if title:
                path = detail.get("poster_path")
                outgoing.append(
                    Outgoing(
                        title,
                        media_id=item.media.id,
                        poster_url=POSTER_URL.format(path=path) if path else None,
                        year=detail.get("release_year") or item.media.release_year,
                    )
                )
        return outgoing

    async def _collect_anime(
        self, session: AsyncSession, tracked: list[_Tracked]
    ) -> list[Outgoing]:
        entries = {t.media.anilist_id: t for t in tracked if t.media.anilist_id is not None}
        if not entries:
            return []
        posters = await get_anime_summaries_by_media_ids(
            session, [t.media.id for t in entries.values()]
        )
        outgoing: list[Outgoing] = []

        def add(title: RemoteTitle | None, first: _Tracked) -> None:
            if title:
                poster = (posters.get(first.media.id) or {}).get("poster_path")
                outgoing.append(
                    Outgoing(title, poster_url=poster, year=first.media.release_year)
                )

        movies = await self._find_anime_movies(session, entries)
        for imdb_id, item in movies.items():
            watched = {WHOLE: max(item.plays.values())} if item.plays else {}
            add(
                self._compare(
                    "movie",
                    imdb_id,
                    item.media.title,
                    watched=watched,
                    is_wanted=item.is_wanted,
                ),
                item,
            )
        in_movies = {id(item) for item in movies.values()}
        series = {
            k: item
            for k, item in entries.items()
            if id(item) not in in_movies and k not in self._unclear_movies
        }
        for imdb_id, (show, positions) in (await self._find_anime_shows(session, series)).items():
            watched = {}
            members = [series[anilist_id] for anilist_id in positions]
            for anilist_id, episodes in positions.items():
                for (_, number), date in series[anilist_id].plays.items():
                    for key in episodes.get(number or 1, ()):
                        watched[key] = max(date, watched.get(key, date))
            add(
                self._compare(
                    "tv",
                    imdb_id,
                    show.name or members[0].media.title,
                    watched=watched,
                    is_wanted=any(item.is_wanted for item in members),
                ),
                members[0],
            )
        return outgoing

    async def _find_anime_movies(
        self, session: AsyncSession, entries: dict[int, _Tracked]
    ) -> dict[str, _Tracked]:
        """Return the IMDb IDs of entries that are exactly one movie."""
        found = await find_tmdb_titles(session, entries.keys(), "tmdb_movie")
        single = {ids[0]: anilist_id for anilist_id, ids in found.items() if len(ids) == 1}
        lookup = await load_anime_movie_lookup(session, single.keys())
        whole = {
            tmdb_id: entries[anilist_id]
            for tmdb_id, anilist_id in single.items()
            if [m.media_id for m in lookup.get(tmdb_id, ())] == [entries[anilist_id].media.id]
        }
        imdb_ids, failed = await fetch_imdb_ids(
            session, "movie", list(whole), tmdb_client=self._tmdb
        )
        self.postponed += len(failed)
        self._unclear_movies = {single[tmdb_id] for tmdb_id in failed}
        return {imdb_id: whole[tmdb_id] for tmdb_id, imdb_id in imdb_ids.items()}

    async def _find_anime_shows(
        self, session: AsyncSession, entries: dict[int, _Tracked]
    ) -> dict[str, tuple[Series, dict[int, dict[int, list[str]]]]]:
        """Return IMDb ID -> the show and {AniList ID: {episode: keys}} of its entries.

        IMDb IDs count episodes like TVDB; without a TVDB mapping, TMDB's numbers are used.
        Only episodes that Stremio's catalogue has are kept.
        """
        found = await find_tmdb_titles(session, entries.keys(), "tmdb_show")
        tmdb_ids = sorted({tmdb_id for ids in found.values() for tmdb_id in ids})
        imdb_ids, failed = await fetch_imdb_ids(session, "tv", tmdb_ids, tmdb_client=self._tmdb)
        tvdb_ids = await find_tvdb_shows(session, imdb_ids.keys())
        result: dict[str, tuple[Series, dict[int, dict[int, list[str]]]]] = {}
        # Entries of a show without an answer must not end up on another show meanwhile
        assigned = {anilist_id for anilist_id, ids in found.items() if failed.intersection(ids)}
        self.postponed += len(failed)
        failures = 0
        for tmdb_id, imdb_id in sorted(imdb_ids.items()):
            try:
                if failures >= MAX_FAILURES_IN_A_ROW:
                    raise UpstreamError("Stremio's catalogue is not available right now.")
                show = await self._cinemeta.fetch_series(imdb_id)
                failures = 0
            except UpstreamError:
                failures += 1
                self.postponed += 1
                assigned |= {anilist_id for anilist_id, ids in found.items() if tmdb_id in ids}
                continue
            keys = {episode_key(video.season, video.episode) for video in show.videos}
            show_id = tvdb_ids.get(tmdb_id, tmdb_id)
            last_episodes: dict[tuple[int, int], int] = {}
            for video in show.videos:
                last_episodes[(show_id, video.season)] = video.episode
            lookup = await load_anime_show_lookup(
                session,
                [show_id],
                last_episodes,
                provider="tvdb_show" if tmdb_id in tvdb_ids else "tmdb_show",
            )
            members: dict[int, dict[int, list[str]]] = defaultdict(dict)
            for (anilist_id, number), positions in lookup.positions().items():
                found_keys = [episode_key(season, episode) for _, season, episode in positions]
                if anilist_id in entries and anilist_id not in assigned and keys.issuperset(
                    found_keys
                ):
                    members[anilist_id][number] = found_keys
            if members:
                assigned |= members.keys()
                result[imdb_id] = (show, dict(members))
        return result
