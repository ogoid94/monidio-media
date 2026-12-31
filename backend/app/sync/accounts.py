"""The two services behind one interface: read what changed, send what is missing."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

from app.core.upstream import UpstreamError
from app.sync.cinemeta import CinemetaClient, Series
from app.sync.ledger import Ledger
from app.sync.nuvio import NuvioClient
from app.sync.remote import WHOLE, RemoteTitle, as_int, episode_key, is_imdb_id, parse_key
from app.sync.stremio import (
    StremioClient,
    format_date,
    item_kind,
    item_state,
    new_item,
    parse_date,
    parse_item,
    read_watched,
    write_watched,
)

ITEMS_PER_REQUEST = 100
#: Devices date their own changes, so one may arrive late
LATE_CHANGES = timedelta(days=1)
#: Then the catalogue is down, and the other titles aren't tried any more
MAX_FAILURES_IN_A_ROW = 3


@dataclass(slots=True)
class Reading:
    """The titles that are new or changed since the last sync."""

    titles: list[RemoteTitle] = field(default_factory=list)
    #: Titles that could not be read now; the next sync tries again
    postponed: int = 0
    #: Where the next sync goes on
    cursor: dict[str, int] | None = None


@dataclass(slots=True)
class Outgoing:
    """What the account is missing: plays (`title.watched`) and maybe the title itself."""

    title: RemoteTitle
    #: The title in the app; None for anime, where a show can be several entries
    media_id: uuid.UUID | None = None
    poster_url: str | None = None
    year: int | None = None


@dataclass(slots=True)
class Sent:
    """What the account has now, and how many titles were changed for that."""

    titles: list[RemoteTitle] = field(default_factory=list)
    changed: int = 0
    #: Shows that could not be looked up now; the next sync tries again
    postponed: int = 0


class Account(Protocol):
    #: Stremio only knows IMDb IDs, Nuvio also takes TMDB ones
    accepts_tmdb_ids: bool

    async def read(
        self,
        ledger: Ledger,
        *,
        is_full: bool,
        cursor: dict[str, Any],
        synced_at: datetime | None,
        now: datetime,
    ) -> Reading: ...

    async def send(self, outgoing: Sequence[Outgoing], now: datetime) -> Sent:
        """Add these to the account; nothing is removed."""
        ...

    async def sign_out(self) -> None: ...


def _to_millis(date: datetime) -> int:
    return round(date.timestamp() * 1000)


class StremioAccount:
    accepts_tmdb_ids = False

    def __init__(self, client: StremioClient, cinemeta: CinemetaClient, key: str) -> None:
        self._client = client
        self._cinemeta = cinemeta
        self._key = key

    async def read(
        self,
        ledger: Ledger,
        *,
        is_full: bool,
        cursor: dict[str, Any],
        synced_at: datetime | None,
        now: datetime,
    ) -> Reading:
        since = _to_millis(synced_at - LATE_CHANGES) if synced_at and not is_full else 0

        def is_news(item_id: str, version: int) -> bool:
            known = ledger.find_id(item_id)
            if known is None:
                return version >= since  # older ones are types that the app ignores
            return known.remote_version != version or (is_full and known.problem is not None)

        versions = await self._client.fetch_versions(self._key)
        ids = [item_id for item_id, version in versions.items() if is_news(item_id, version)]
        reading = Reading()
        failures = 0
        for start in range(0, len(ids), ITEMS_PER_REQUEST):
            chunk = ids[start : start + ITEMS_PER_REQUEST]
            for item in await self._client.fetch_items(self._key, chunk):
                if item_kind(item) is None:
                    continue
                series = Series()
                needs_series = item_state(item).get("watched") and is_imdb_id(str(item["_id"]))
                if needs_series and item_kind(item) == "tv":
                    if failures >= MAX_FAILURES_IN_A_ROW:
                        reading.postponed += 1
                        continue
                    try:
                        series = await self._cinemeta.fetch_series(str(item["_id"]))
                        title = await self._parse(item, versions, series, synced_at, now)
                        failures = 0
                    except UpstreamError:
                        failures += 1
                        reading.postponed += 1
                        continue
                else:
                    title = await self._parse(item, versions, series, synced_at, now)
                reading.titles.append(title)
        return reading

    async def _parse(
        self,
        item: dict[str, Any],
        versions: dict[str, int],
        series: Series,
        synced_at: datetime | None,
        now: datetime,
    ) -> RemoteTitle:
        version = versions[str(item["_id"])]
        title = parse_item(item, version, series.videos, synced_at=synced_at, now=now)
        if title.problem and series.videos:  # maybe new episodes came out since it was cached
            series = await self._cinemeta.fetch_series(title.external_id, use_cache=False)
            title = parse_item(item, version, series.videos, synced_at=synced_at, now=now)
        return title

    async def send(self, outgoing: Sequence[Outgoing], now: datetime) -> Sent:
        sent = Sent()
        failures = 0
        for start in range(0, len(outgoing), ITEMS_PER_REQUEST):
            chunk = outgoing[start : start + ITEMS_PER_REQUEST]
            # Read them again: only the fields below may change, and only from today's values
            current = {
                str(item["_id"]): item
                for item in await self._client.fetch_items(
                    self._key, [out.title.external_id for out in chunk]
                )
            }
            changed = []
            for out in chunk:
                item = current.get(out.title.external_id) or new_item(
                    out.title.external_id, out.title.kind, out.title.title, now
                )
                is_looked_up = out.title.kind == "tv" and bool(out.title.watched)
                if is_looked_up and failures >= MAX_FAILURES_IN_A_ROW:
                    sent.postponed += 1
                    continue
                try:
                    merged = await self._merge(item, out.title, now)
                except UpstreamError:
                    failures += 1
                    sent.postponed += 1
                    continue
                if is_looked_up:
                    failures = 0
                if merged is None:
                    continue
                title, is_changed = merged
                if is_changed:
                    changed.append(item)
                sent.titles.append(title)
            if changed:
                await self._client.save_items(self._key, changed)
                sent.changed += len(changed)
        return sent

    async def _merge(
        self, item: dict[str, Any], title: RemoteTitle, now: datetime
    ) -> tuple[RemoteTitle, bool] | None:
        """Add plays to a library item and tell if that changed it.

        None when its history can't be read, because writing would then lose something.
        """
        state = item.setdefault("state", {})
        sent: dict[str, datetime | None] = {}
        is_changed = False
        if title.kind == "movie" and WHOLE in title.watched:
            sent = dict(title.watched)
            if not state.get("timesWatched"):
                state["timesWatched"] = 1
                state["timeOffset"] = 0
                is_changed = True
        elif title.watched:
            videos = (await self._cinemeta.fetch_series(title.external_id)).videos
            old = read_watched(str(state["watched"]), videos) if state.get("watched") else set()
            if old is None:
                return None
            positions = {episode_key(v.season, v.episode): i for i, v in enumerate(videos)}
            sent = {key: date for key, date in title.watched.items() if key in positions}
            added = {positions[key] for key in sent} - old
            if added:
                state["watched"] = write_watched(old | added, videos)
                if state.get("video_id") in {videos[index].id for index in added}:
                    state["timeOffset"] = 0  # nothing left to resume
                is_changed = True
        if is_changed:
            dates = [date for date in sent.values() if date]
            newest = max(filter(None, [parse_date(state.get("lastWatched")), *dates]), default=None)
            state["lastWatched"] = format_date(newest or now)
        if title.in_library and (item.get("removed") or item.get("temp")):
            item["removed"] = item["temp"] = False
            is_changed = True
        if is_changed:
            item["_mtime"] = format_date(now)
        merged = RemoteTitle(
            external_id=title.external_id,
            kind=title.kind,
            title=str(item.get("name") or title.title),
            version=_to_millis(parse_date(item.get("_mtime")) or now),
            in_library=title.in_library,
            watched=sent,
            plays=as_int(state.get("timesWatched")) if title.kind == "movie" else 0,
        )
        return merged, is_changed

    async def sign_out(self) -> None:
        await self._client.sign_out(self._key)


class NuvioAccount:
    accepts_tmdb_ids = True

    def __init__(self, client: NuvioClient, profile_id: int) -> None:
        self._client = client
        self._profile_id = profile_id

    async def read(
        self,
        ledger: Ledger,
        *,
        is_full: bool,
        cursor: dict[str, Any],
        synced_at: datetime | None,
        now: datetime,
    ) -> Reading:
        # Asked for first: a change during the download makes the next sync look again
        latest = await self._client.fetch_cursor(self._profile_id)
        if not is_full and all(cursor.get(name) == number for name, number in latest.items()):
            return Reading(cursor=latest)

        def is_news(title: RemoteTitle) -> bool:
            known = ledger.get(title)
            return (
                known is None
                or known.remote_version != title.version
                or (is_full and known.problem is not None)
            )

        titles = await self._client.fetch_titles(self._profile_id, now)
        return Reading([title for title in titles if is_news(title)], cursor=latest)

    async def send(self, outgoing: Sequence[Outgoing], now: datetime) -> Sent:
        library: list[dict[str, Any]] = []
        history: list[dict[str, Any]] = []
        for out in outgoing:
            title = out.title
            identity = {
                "content_id": title.external_id,
                "content_type": "movie" if title.kind == "movie" else "series",
            }
            if title.in_library:
                library.append(
                    {
                        **identity,
                        "name": title.title,
                        "poster": out.poster_url,
                        "poster_shape": "POSTER",
                        "release_info": str(out.year) if out.year else None,
                        "genres": [],
                        "added_at": _to_millis(now),
                    }
                )
            for key, date in title.watched.items():
                item = {**identity, "title": title.title, "watched_at": _to_millis(date or now)}
                if key != WHOLE:
                    season, episode = parse_key(key)
                    item |= {
                        "title": f"{title.title} S{season:02}E{episode:02}",
                        "season": season,
                        "episode": episode,
                    }
                history.append(item)
        await self._client.save_library(self._profile_id, library)
        await self._client.save_watched(self._profile_id, history)
        return Sent([out.title for out in outgoing], len(outgoing))

    async def sign_out(self) -> None:
        await self._client.sign_out()
