"""How the sync sees a title of a connected account, whatever the service."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from app.core.errors import DomainError
from app.imports.service import TitleRef

type Kind = Literal["movie", "tv"]

#: The key of a movie in `watched`; episodes use "season:episode"
WHOLE = ""

_IMDB_ID = re.compile(r"tt\d{5,12}")
_TMDB_ID = re.compile(r"tmdb:(?:movie:|tv:|series:)?(\d{1,9})")


class SignedOutError(DomainError):
    """The service no longer accepts the saved sign-in."""


@dataclass(slots=True)
class RemoteTitle:
    """A movie or show in the connected account."""

    external_id: str
    kind: Kind
    title: str
    version: int
    in_library: bool = False
    #: Key -> when it was last watched; None = unknown
    watched: dict[str, datetime | None] = field(default_factory=dict)
    #: Stremio movies count how often they were watched
    plays: int = 0
    #: A later date of a known key is another play (Nuvio)
    has_exact_dates: bool = False
    #: Why its history can't be read
    problem: str | None = None


def episode_key(season: int, episode: int) -> str:
    return f"{season}:{episode}"


def parse_key(key: str) -> tuple[int, int]:
    season, episode = key.split(":")
    return int(season), int(episode)


def parse_ref(external_id: str, kind: Kind, title: str) -> TitleRef | None:
    """Return what to look up on TMDB; None for IDs that only an add-on understands."""
    if _IMDB_ID.fullmatch(external_id):
        return TitleRef(kind=kind, title=title, imdb_id=external_id)
    if match := _TMDB_ID.fullmatch(external_id):
        return TitleRef(kind=kind, title=title, tmdb_id=int(match[1]))
    return None


def is_imdb_id(external_id: str) -> bool:
    return _IMDB_ID.fullmatch(external_id) is not None


def describe_foreign_id(external_id: str) -> str:
    return f'Comes from an add-on with its own IDs ("{external_id.partition(":")[0]}")'


def as_int(value: Any) -> int:
    """Return a number an API sent, or 0."""
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def from_millis(value: Any, now: datetime) -> datetime | None:
    """Return a watch date in milliseconds, if it is a plausible one."""
    try:
        return plausible(datetime.fromtimestamp(as_int(value) / 1000, UTC), now)
    except (OverflowError, OSError, ValueError):
        return None


def plausible(value: datetime | None, now: datetime) -> datetime | None:
    """Drop dates from before streaming existed; a device with a fast clock means now."""
    if value is None or value.year < 1990:
        return None
    return min(value, now)
