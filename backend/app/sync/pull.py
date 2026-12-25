"""Bring what was watched or saved in the connected account into the app (SY-2 to SY-6)."""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.anime.service import (
    AnimeMatch,
    AnimeShowLookup,
    NoAnimeMatchError,
    find_tvdb_shows,
    load_anime_movie_lookup,
    load_anime_show_lookup,
)
from app.imports.service import (
    ImportCounts,
    ImportReport,
    MediaKey,
    ResolvedTitles,
    Target,
    derive_series_status,
    load_watch_events,
    media_key,
    reconcile_watch_event,
    resolve_titles,
)
from app.screen.service import TmdbApiClient, get_stored_episode_positions
from app.sync.ledger import Ledger, lock_connection
from app.sync.models import SyncItem
from app.sync.remote import (
    WHOLE,
    RemoteTitle,
    describe_foreign_id,
    is_imdb_id,
    parse_key,
    parse_ref,
)
from app.tracking.models import LibraryEntry

logger = logging.getLogger(__name__)

#: Titles that are looked up together; progress is shown after each group
GROUP_SIZE = 25
MAX_LISTED_EPISODES = 8
REPLAY_AFTER = timedelta(hours=1)


@dataclass(slots=True)
class PullResult:
    watches: int = 0
    titles: int = 0
    #: Titles that could not be looked up now; the next sync tries again
    postponed: int = 0


@dataclass(slots=True)
class _Change:
    """What is new about a title since the last sync."""

    remote: RemoteTitle
    first_plays: dict[str, datetime | None] = field(default_factory=dict)
    replays: dict[str, datetime] = field(default_factory=dict)
    is_new_in_library: bool = False

    @property
    def is_empty(self) -> bool:
        return not (self.first_plays or self.replays or self.is_new_in_library)

    @property
    def plays(self) -> dict[str, datetime | None]:
        return {**self.first_plays, **self.replays}


def _find_changes(remote: RemoteTitle, known: SyncItem | None) -> _Change:
    change = _Change(remote)
    seen = known.watched if known else {}
    for key, date in remote.watched.items():
        if key not in seen:
            change.first_plays[key] = date
        elif date is not None and (
            (known and 0 < known.plays < remote.plays)
            or (remote.has_exact_dates and _is_later(date, seen[key]))
        ):
            change.replays[key] = date
    # A watched title is in the library because of that, not as a plan
    is_plan = remote.in_library and not remote.watched and not remote.problem
    change.is_new_in_library = is_plan and not (known and known.in_library)
    return change


def _is_later(date: datetime, known: str | None) -> bool:
    return known is not None and date > datetime.fromisoformat(known) + REPLAY_AFTER


class _AnimeLookups:
    """Finds AniList episodes. IMDb IDs count episodes like TVDB, TMDB IDs like TMDB."""

    def __init__(self) -> None:
        self.tvdb_shows: dict[int, int] = {}
        self.by_tvdb = AnimeShowLookup()
        self.by_tmdb = AnimeShowLookup()
        self.movies: dict[int, list[AnimeMatch]] = {}

    @classmethod
    async def load(
        cls, session: AsyncSession, changes: Sequence[_Change], tmdb_ids: dict[int, int]
    ) -> _AnimeLookups:
        """`tmdb_ids`: position in `changes` -> TMDB ID of that anime."""
        found = cls()
        shows, movies = {}, set()
        for index, tmdb_id in tmdb_ids.items():
            if changes[index].remote.kind == "movie":
                movies.add(tmdb_id)
            else:
                shows[index] = tmdb_id
        with_imdb_id = {t for i, t in shows.items() if is_imdb_id(changes[i].remote.external_id)}
        found.tvdb_shows = await find_tvdb_shows(session, with_imdb_id)
        last_tvdb: dict[tuple[int, int], int] = {}
        last_tmdb: dict[tuple[int, int], int] = {}
        for index, tmdb_id in shows.items():
            remote = changes[index].remote
            uses_tvdb = is_imdb_id(remote.external_id) and tmdb_id in found.tvdb_shows
            show_id = found.tvdb_shows[tmdb_id] if uses_tvdb else tmdb_id
            last = last_tvdb if uses_tvdb else last_tmdb
            last.setdefault((show_id, 1), 1)
            for key in remote.watched:
                season, episode = parse_key(key)
                last[(show_id, season)] = max(last.get((show_id, season), 1), episode)
        found.by_tvdb = await load_anime_show_lookup(
            session, {show for show, _ in last_tvdb}, last_tvdb, provider="tvdb_show"
        )
        found.by_tmdb = await load_anime_show_lookup(
            session, {show for show, _ in last_tmdb}, last_tmdb
        )
        found.movies = await load_anime_movie_lookup(session, movies)
        return found

    def _show(self, remote: RemoteTitle, tmdb_id: int) -> tuple[AnimeShowLookup, int]:
        if is_imdb_id(remote.external_id) and tmdb_id in self.tvdb_shows:
            return self.by_tvdb, self.tvdb_shows[tmdb_id]
        return self.by_tmdb, tmdb_id

    def find(self, remote: RemoteTitle, tmdb_id: int, key: str) -> list[AnimeMatch]:
        if remote.kind == "movie":
            if tmdb_id not in self.movies:
                raise NoAnimeMatchError("No matching AniList entry")
            return self.movies[tmdb_id]
        lookup, show_id = self._show(remote, tmdb_id)
        return lookup.find_episode(show_id, *parse_key(key))

    def find_first(self, remote: RemoteTitle, tmdb_id: int) -> AnimeMatch:
        if remote.kind == "movie":
            return self.find(remote, tmdb_id, WHOLE)[0]
        lookup, show_id = self._show(remote, tmdb_id)
        return lookup.find_first_entry(show_id)


@dataclass(slots=True)
class _Match:
    """Where the plays of a title go."""

    #: The title itself, except for anime
    media_id: uuid.UUID | None = None
    targets: dict[str, list[Target]] = field(default_factory=dict)
    planned: Target | None = None
    #: Reason -> episodes
    problems: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))

    def describe_problems(self) -> str | None:
        parts = []
        for reason, items in self.problems.items():
            listed = [item for item in items if item]
            more = len(listed) - MAX_LISTED_EPISODES
            text = ", ".join(listed[:MAX_LISTED_EPISODES])
            if more > 0:
                text += f" and {more} more"
            parts.append(f"{text}: {reason}" if text else reason)
        return "; ".join(parts) or None


async def _match_title(
    session: AsyncSession,
    change: _Change,
    media_id: uuid.UUID,
) -> _Match:
    """Match a movie or show that isn't anime. Its positions are the same on TMDB."""
    remote = change.remote
    match = _Match(media_id)
    if remote.kind == "movie":
        match.targets = {key: [Target(media_id, remote.title)] for key in change.plays}
    elif change.plays:
        stored = await get_stored_episode_positions(session, media_id)
        for key in sorted(change.plays, key=parse_key):
            season, episode = parse_key(key)
            if season == 0 and is_imdb_id(remote.external_id):
                match.targets[key] = []  # specials are numbered differently on TMDB
            elif (season, episode) in stored:
                match.targets[key] = [Target(media_id, remote.title, season, episode)]
            else:
                match.problems["not on TMDB"].append(f"S{season}E{episode}")
    if change.is_new_in_library:
        match.planned = Target(media_id, remote.title)
    return match


def _match_anime(change: _Change, tmdb_id: int, lookups: _AnimeLookups) -> _Match:
    match = _Match()
    keys = change.plays
    for key in sorted(keys, key=parse_key) if change.remote.kind == "tv" else keys:
        try:
            found = lookups.find(change.remote, tmdb_id, key)
        except NoAnimeMatchError as exc:
            label = "S{}E{}".format(*parse_key(key)) if key else ""
            match.problems[str(exc)].append(label)
            continue
        match.targets[key] = [Target(m.media_id, m.title, None, m.episode_number) for m in found]
    if change.is_new_in_library:
        try:
            first = lookups.find_first(change.remote, tmdb_id)
            match.planned = Target(first.media_id, first.title)
        except NoAnimeMatchError as exc:
            match.problems[str(exc)].append("")
    return match


class Puller:
    """Applies the changes of a connected account, one title per transaction."""

    def __init__(
        self,
        maker: async_sessionmaker[AsyncSession],
        ledger: Ledger,
        *,
        tmdb_client: TmdbApiClient | None,
        on_progress: Callable[[int, int], Awaitable[None]],
        now: datetime,
    ) -> None:
        self._maker = maker
        self._ledger = ledger
        self._tmdb = tmdb_client
        self._on_progress = on_progress
        self._now = now
        self.result = PullResult()

    async def run(self, titles: Sequence[RemoteTitle]) -> None:
        """Apply these titles; those without news are only noted."""
        changes = [_find_changes(title, self._ledger.get(title)) for title in titles]
        await self._ledger.note_unchanged([c.remote for c in changes if c.is_empty])
        pending = [change for change in changes if not change.is_empty]
        for start in range(0, len(pending), GROUP_SIZE):
            await self._on_progress(start, len(pending))
            group = pending[start : start + GROUP_SIZE]
            postponed = self.result.postponed
            await self._apply_group(group)
            if self.result.postponed - postponed == GROUP_SIZE:  # TMDB doesn't work right now
                self.result.postponed += len(pending) - start - len(group)
                break

    async def _apply_group(self, changes: list[_Change]) -> None:
        refs = [parse_ref(c.remote.external_id, c.remote.kind, c.remote.title) for c in changes]
        async with self._maker() as session:
            resolved = await resolve_titles(
                session, [ref for ref in refs if ref], tmdb_client=self._tmdb
            )
            await session.commit()
            keys = {index: media_key(ref) for index, ref in enumerate(refs) if ref}
            anime = {
                index: resolved.anime_tmdb_ids[key]
                for index, key in keys.items()
                if key in resolved.anime_tmdb_ids
            }
            lookups = await _AnimeLookups.load(session, changes, anime)
        for index, change in enumerate(changes):
            if index in keys and keys[index] in resolved.unavailable:
                self.result.postponed += 1
                continue
            async with self._maker() as session:
                match = await self._match(
                    session, change, keys.get(index), resolved, anime.get(index), lookups
                )
                await self._apply(session, change, match)

    async def _match(
        self,
        session: AsyncSession,
        change: _Change,
        key: MediaKey | None,
        resolved: ResolvedTitles,
        anime_tmdb_id: int | None,
        lookups: _AnimeLookups,
    ) -> _Match:
        if key is None:
            match = _Match()
            match.problems[describe_foreign_id(change.remote.external_id)].append("")
            return match
        if anime_tmdb_id is not None:
            return _match_anime(change, anime_tmdb_id, lookups)
        if key in resolved.media_ids:
            return await _match_title(session, change, resolved.media_ids[key])
        match = _Match()
        match.problems[resolved.problems.get(key, "Not found on TMDB")].append("")
        return match

    async def _apply(self, session: AsyncSession, change: _Change, match: _Match) -> None:
        """Save the plays, the status and the ledger together: a killed job starts after them."""
        user_id = await lock_connection(session, self._ledger.connection)
        targets = [target for found in match.targets.values() for target in found]
        media_ids = {target.media_id for target in targets}
        events = await load_watch_events(session, user_id, media_ids)
        newest: dict[uuid.UUID, datetime | None] = {}
        counts, report = ImportCounts(), ImportReport()
        for key, found in match.targets.items():
            date = change.plays[key]
            for target in found:
                position = (target.media_id, target.season_number, target.episode_number)
                is_new = await reconcile_watch_event(
                    session,
                    user_id=user_id,
                    media_id=target.media_id,
                    title=target.title,
                    season_number=target.season_number,
                    episode_number=target.episode_number,
                    watched_at=date,
                    play_index=len(events.get(position, ())) + 1 if key in change.replays else 1,
                    source=self._ledger.connection.service,
                    counts=counts,
                    report=report,
                    now=self._now,
                    events_cache=events,
                )
                if is_new:
                    known = newest.get(target.media_id)
                    newest[target.media_id] = max((d for d in (known, date) if d), default=None)
        await session.flush()
        for media_id, date in newest.items():
            is_movie = change.remote.kind == "movie" and match.media_id is not None
            status = "completed" if is_movie else await derive_series_status(
                session, user_id, media_id
            )
            await self._save_status(session, user_id, media_id, status, date)
        if match.planned:
            await self._plan(session, user_id, match.planned.media_id)

        problem = match.describe_problems()
        await self._ledger.save_pulled(
            session,
            change.remote,
            media_id=match.media_id,
            handled={key: change.plays[key] for key in match.targets},
            is_library_handled=match.planned is not None or not change.is_new_in_library,
            problem=problem,
        )
        await session.commit()
        self.result.watches += counts.imported

    async def _entry(
        self, session: AsyncSession, user_id: uuid.UUID, media_id: uuid.UUID
    ) -> LibraryEntry | None:
        entry: LibraryEntry | None = await session.scalar(
            select(LibraryEntry).where(
                LibraryEntry.user_id == user_id, LibraryEntry.media_id == media_id
            )
        )
        return entry

    def _add_entry(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
        media_id: uuid.UUID,
        status: str,
        date: datetime,
    ) -> None:
        session.add(
            LibraryEntry(
                user_id=user_id,
                media_id=media_id,
                status=status,
                is_followed=status != "plan_to_watch",
                status_updated_at=date,
                created_at=self._now,
                updated_at=date,
            )
        )
        self.result.titles += 1

    async def _plan(
        self, session: AsyncSession, user_id: uuid.UUID, media_id: uuid.UUID
    ) -> None:
        """A title in the account's library is a plan, unless the app knows it already."""
        if await self._entry(session, user_id, media_id) is None:
            self._add_entry(session, user_id, media_id, "plan_to_watch", self._now)

    async def _save_status(
        self,
        session: AsyncSession,
        user_id: uuid.UUID,
        media_id: uuid.UUID,
        status: str,
        date: datetime | None,
    ) -> None:
        """Set the status like a watch logged in the app does (T-14).

        A play from before the last status change, or without a date, says nothing about what
        the user wants now: Dropped and Completed stay.
        """
        entry = await self._entry(session, user_id, media_id)
        if entry is None:
            self._add_entry(session, user_id, media_id, status, date or self._now)
            return
        is_newer = date is not None and date > entry.status_updated_at
        is_progress = entry.status == "plan_to_watch" or (
            entry.status == "watching" and status == "completed"
        )
        entry.updated_at = max(entry.updated_at, date or entry.updated_at)
        if entry.status == status or not (is_newer or is_progress):
            return
        if entry.status not in ("watching", "completed"):
            entry.is_followed = True
        entry.status = status
        entry.status_updated_at = date if is_newer and date else self._now
