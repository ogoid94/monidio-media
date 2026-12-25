"""IGDB client: app token, rate limit and queries (ARCHITECTURE §6)."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, cast

import httpx
from fastapi import status
from pydantic import BaseModel, Field

from app.core.cache import (
    BoundedTTLCache,
    igdb_details_cache,
    igdb_lists_cache,
    igdb_trending_cache,
)
from app.core.config import get_settings
from app.core.errors import DomainError
from app.core.upstream import (
    KEY_CHECK_TIMEOUT_SECONDS,
    KeyStatus,
    RequestSpacer,
    UpstreamError,
    UpstreamNotFoundError,
    request_with_retry,
)

API_URL = "https://api.igdb.com/v4"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"  # noqa: S105
IMAGE_URL = "https://images.igdb.com/igdb/image/upload/t_{size}/{image_id}.jpg"
YOUTUBE_URL = "https://www.youtube.com/watch?v={video_id}"

EROTIC_THEME_ID = 42
POPULARITY_TYPE_VISITS = 1
#: main game, standalone expansion, remake, remaster, expanded game
STANDALONE_GAME_TYPES = (0, 4, 8, 9, 10)
#: also expansions and ports, which are only found by name
SEARCH_GAME_TYPES = (0, 2, 4, 8, 9, 10, 11)
BUNDLE_GAME_TYPE = 3
TRENDING_SIZE = 200
#: PC, PS5, PS4, PS3, PS2, Xbox Series, One, 360, Switch, Switch 2, Wii, Wii U, 3DS, DS,
#: Mac, Linux, iOS, Android. Names come from IGDB.
PLATFORM_IDS = (6, 167, 48, 9, 8, 169, 49, 12, 130, 508, 5, 41, 37, 20, 14, 3, 39, 34)

#: What sets a game apart from the original, by game_type
GAME_TYPE_NAMES = {
    2: "Expansion",
    3: "Bundle",
    4: "Standalone expansion",
    8: "Remake",
    9: "Remaster",
    10: "Expanded game",
    11: "Port",
}
MAX_SCREENSHOTS = 10

_GAME_FIELDS = (
    "fields name,summary,first_release_date,genres.name,platforms.name,platforms.abbreviation,"
    "cover.image_id,involved_companies.developer,involved_companies.company.name,total_rating,"
    "total_rating_count,themes.name,url,version_parent"
)
#: Only for single games, because these make the answer several times larger
_DETAIL_FIELDS = (
    ",involved_companies.publisher,game_type,collections.name,game_modes.name,"
    "player_perspectives.name,aggregated_rating,aggregated_rating_count,rating,rating_count,"
    "screenshots.image_id,videos.name,videos.video_id"
)


class IgdbNotConfiguredError(DomainError):
    """Video games need IGDB credentials (HTTP 503)."""

    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    code = "igdb_not_configured"


class GameDetails(BaseModel):
    """What only the page of a game shows. Stored as JSON."""

    game_type: str | None = None
    publishers: list[str] = Field(default_factory=list)
    series: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    game_modes: list[str] = Field(default_factory=list)
    perspectives: list[str] = Field(default_factory=list)
    #: 0-10; the rating shown elsewhere combines critics and players
    critic_score: float | None = None
    critic_count: int | None = None
    player_score: float | None = None
    player_count: int | None = None
    #: IDs of images on IGDB
    screenshots: list[str] = Field(default_factory=list)
    trailer_url: str | None = None


@dataclass(frozen=True, slots=True)
class GameData:
    """A video game as returned by IGDB."""

    igdb_id: int
    title: str
    summary: str | None = None
    first_release_date: date | None = None
    genres: tuple[str, ...] = ()
    platforms: tuple[str, ...] = ()
    #: Short names such as "PS5", the best known platforms first
    platform_labels: tuple[str, ...] = ()
    developers: tuple[str, ...] = ()
    cover_image_id: str | None = None
    #: 0-100
    rating: float | None = None
    rating_count: int | None = None
    is_adult: bool = False
    url: str | None = None
    #: The main game, if this is an edition of it
    version_parent: int | None = None
    #: Only loaded for single games
    details: GameDetails | None = None


@dataclass(frozen=True, slots=True)
class TimeToBeat:
    """Average minutes IGDB users need for a game."""

    #: Story only
    hastily: int | None = None
    #: Story and some extras
    normally: int | None = None
    #: Everything
    completely: int | None = None
    #: How many users sent their time
    count: int = 0


@dataclass(frozen=True, slots=True)
class GameFilters:
    """(ID, name) pairs of the Discover filter."""

    genres: list[tuple[int, str]]
    themes: list[tuple[int, str]]
    game_modes: list[tuple[int, str]]
    platforms: list[tuple[int, str]]


def cover_url(image_id: str | None) -> str | None:
    return IMAGE_URL.format(size="cover_big", image_id=image_id) if image_id else None


def _names(items: Any) -> tuple[str, ...]:
    return tuple(i["name"] for i in items or [] if isinstance(i, dict) and i.get("name"))


def _companies(raw: dict[str, Any], role: Literal["developer", "publisher"]) -> tuple[str, ...]:
    return _names(c.get("company") for c in raw.get("involved_companies") or [] if c.get(role))


def _platform_labels(raw: dict[str, Any]) -> tuple[str, ...]:
    order = {platform_id: i for i, platform_id in enumerate(PLATFORM_IDS)}
    platforms = [p for p in raw.get("platforms") or [] if isinstance(p, dict) and p.get("name")]
    platforms.sort(key=lambda p: order.get(p.get("id") or 0, len(order)))
    return tuple(p.get("abbreviation") or p["name"] for p in platforms)


def _trailer_url(videos: Any) -> str | None:
    """Return the first video called a trailer, else the first one."""
    found = [v for v in videos or [] if re.fullmatch(r"[\w-]{6,20}", v.get("video_id") or "")]
    found.sort(key=lambda v: "trailer" not in (v.get("name") or "").lower())
    return YOUTUBE_URL.format(video_id=found[0]["video_id"]) if found else None


def _parse_details(raw: dict[str, Any]) -> GameDetails:
    def score(field: str) -> float | None:
        return round(raw[field] / 10, 1) if raw.get(field) else None

    images = [s.get("image_id") for s in raw.get("screenshots") or [] if isinstance(s, dict)]
    return GameDetails(
        game_type=GAME_TYPE_NAMES.get(raw.get("game_type") or 0),
        publishers=list(_companies(raw, "publisher")),
        series=list(_names(raw.get("collections"))),
        themes=list(_names(raw.get("themes"))),
        game_modes=list(_names(raw.get("game_modes"))),
        perspectives=list(_names(raw.get("player_perspectives"))),
        critic_score=score("aggregated_rating"),
        critic_count=raw.get("aggregated_rating_count"),
        player_score=score("rating"),
        player_count=raw.get("rating_count"),
        screenshots=[image for image in images if image][:MAX_SCREENSHOTS],
        trailer_url=_trailer_url(raw.get("videos")),
    )


def parse_game(raw: dict[str, Any], *, with_details: bool = False) -> GameData | None:
    """Parse one game; None when it has no usable ID or name."""
    igdb_id, title = raw.get("id"), str(raw.get("name") or "").strip()
    if not isinstance(igdb_id, int) or not title:
        return None
    released = raw.get("first_release_date")
    release_date = None
    if isinstance(released, int):
        # Before 1970 the timestamp is negative, which fromtimestamp() rejects on some systems
        release_date = (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=released)).date()
    rating = raw.get("total_rating")
    return GameData(
        igdb_id=igdb_id,
        title=title,
        summary=raw.get("summary") or None,
        first_release_date=release_date,
        genres=_names(raw.get("genres")),
        platforms=_names(raw.get("platforms")),
        platform_labels=_platform_labels(raw),
        developers=_companies(raw, "developer"),
        cover_image_id=(raw.get("cover") or {}).get("image_id"),
        rating=round(float(rating), 1) if rating else None,
        rating_count=raw.get("total_rating_count"),
        is_adult=any(theme.get("id") == EROTIC_THEME_ID for theme in raw.get("themes") or []),
        url=raw.get("url"),
        version_parent=raw.get("version_parent"),
        details=_parse_details(raw) if with_details else None,
    )


def id_list(ids: Sequence[int]) -> str:
    """Matches games with any of the IDs."""
    return f"({','.join(str(int(i)) for i in ids)})"


def all_ids(ids: Sequence[int]) -> str:
    """Matches games with every one of the IDs."""
    return f"[{','.join(str(int(i)) for i in ids)}]"


def clean_search(text: str) -> str:
    """Remove what IGDB can't search for. Quotes and backslashes would end the string."""
    return "".join(c for c in text if c.isprintable() and c not in '"\\;').strip()


def base_conditions(game_types: Sequence[int], show_adult: bool) -> list[str]:
    """Conditions of every list: whole games only, no editions, 18+ only when wanted."""
    conditions = [f"game_type = {id_list(game_types)}", "version_parent = null"]
    if not show_adult:
        conditions.append(f"(themes = null | themes != ({EROTIC_THEME_ID}))")
    return conditions


class IgdbClient:
    """Rate-limited IGDB client. One instance per process (`get_igdb_client`)."""

    def __init__(
        self,
        *,
        client_id: str | None = None,
        client_secret: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        interval: float = 0.26,
        backoff_seconds: float = 1.0,
    ) -> None:
        settings = get_settings()
        self._client_id = (settings.igdb_client_id if client_id is None else client_id).strip()
        self._client_secret = (
            settings.igdb_client_secret if client_secret is None else client_secret
        ).strip()
        self._http = http_client or httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0))
        self._spacer = RequestSpacer(interval)
        self._backoff = backoff_seconds
        self._token: str | None = None
        self._token_expires = 0.0
        self._token_lock = asyncio.Lock()

    async def close(self) -> None:
        await self._http.aclose()

    async def _get_token(self, rejected: str | None = None) -> str:
        """Return the app token, renewing it before it expires or when IGDB rejected it."""
        async with self._token_lock:
            is_valid = self._token and time.monotonic() < self._token_expires
            if self._token and is_valid and self._token != rejected:
                return self._token
            response = await request_with_retry(
                # Sent as form data: a URL with the secret could end up in logs
                lambda: self._http.post(
                    TOKEN_URL,
                    data={
                        "client_id": self._client_id,
                        "client_secret": self._client_secret,
                        "grant_type": "client_credentials",
                    },
                ),
                name="Twitch login",
                spacer=RequestSpacer(0),
                backoff_seconds=self._backoff,
            )
            if response.status_code >= 400:
                raise IgdbNotConfiguredError(
                    "IGDB rejected the login. Check IGDB_CLIENT_ID and IGDB_CLIENT_SECRET."
                )
            data = response.json()
            self._token = str(data["access_token"])
            self._token_expires = time.monotonic() + max(0, int(data["expires_in"]) - 300)
            return self._token

    async def check_key(self) -> KeyStatus:
        """Log in and ask IGDB for one game to find out if the keys work (Admin page)."""
        if not self._client_id or not self._client_secret:
            return "missing"
        try:
            async with asyncio.timeout(KEY_CHECK_TIMEOUT_SECONDS):
                await self._query("games", "fields id; limit 1;")
        except IgdbNotConfiguredError:
            return "rejected"
        except (UpstreamError, TimeoutError):
            return "unreachable"
        return "ok"

    async def _query(self, endpoint: str, body: str) -> list[dict[str, Any]]:
        if not self._client_id or not self._client_secret:
            raise IgdbNotConfiguredError(
                "Video games need IGDB keys. Set IGDB_CLIENT_ID and IGDB_CLIENT_SECRET in .env."
            )
        token = await self._get_token()
        for attempt in range(2):
            headers = {"Client-ID": self._client_id, "Authorization": f"Bearer {token}"}
            response = await request_with_retry(
                lambda headers=headers: self._http.post(  # type: ignore[misc]
                    f"{API_URL}/{endpoint}", content=body, headers=headers
                ),
                name="IGDB",
                spacer=self._spacer,
                backoff_seconds=self._backoff,
            )
            if response.status_code != 401 or attempt:
                break
            token = await self._get_token(rejected=token)
        if response.status_code >= 400:
            raise UpstreamError(f"IGDB rejected the request ({response.status_code}).")
        try:
            return cast(list[dict[str, Any]], response.json())
        except ValueError as exc:
            raise UpstreamError("IGDB sent an unreadable answer.") from exc

    async def fetch_games(
        self,
        conditions: Sequence[str],
        *,
        search: str | None = None,
        sort: str | None = None,
        limit: int,
        offset: int = 0,
        cache: BoundedTTLCache | None = igdb_lists_cache,
        with_details: bool = False,
    ) -> list[GameData]:
        """Run a query on /games."""
        body = f"{_GAME_FIELDS}{_DETAIL_FIELDS if with_details else ''};"
        if search is not None:
            body += f' search "{clean_search(search)}";'
        body += f" where {' & '.join(conditions)};"
        if sort:
            body += f" sort {sort};"
        body += f" limit {limit}; offset {offset};"
        if cache is not None and (cached := cache.get(body)) is not None:
            return cast(list[GameData], cached)
        games = [
            game
            for raw in await self._query("games", body)
            if (game := parse_game(raw, with_details=with_details))
        ]
        if cache is not None:
            cache.set(body, games)
        return games

    async def fetch_games_by_id(self, igdb_ids: Sequence[int]) -> dict[int, GameData]:
        """Return up to 500 games by ID with all details, uncached."""
        if not igdb_ids:
            return {}
        games = await self.fetch_games(
            [f"id = {id_list(igdb_ids)}"], limit=len(igdb_ids), cache=None, with_details=True
        )
        return {game.igdb_id: game for game in games}

    async def fetch_game(self, igdb_id: int) -> GameData:
        cached = igdb_details_cache.get(igdb_id)
        if cached is not None:
            return cast(GameData, cached)
        game = (await self.fetch_games_by_id([igdb_id])).get(igdb_id)
        if game is None:
            raise UpstreamNotFoundError("IGDB doesn't know this video game.")
        igdb_details_cache.set(igdb_id, game)
        return game

    async def fetch_time_to_beat(self, igdb_id: int) -> TimeToBeat:
        """Return the average completion times; empty when nobody has sent any."""
        cached = igdb_details_cache.get(("time_to_beat", igdb_id))
        if cached is not None:
            return cast(TimeToBeat, cached)
        rows = await self._query(
            "game_time_to_beats",
            f"fields hastily,normally,completely,count; where game_id = {igdb_id}; limit 1;",
        )
        row = rows[0] if rows else {}

        def minutes(name: str) -> int | None:
            seconds = row.get(name)
            return round(seconds / 60) or None if isinstance(seconds, int) else None

        times = TimeToBeat(
            hastily=minutes("hastily"),
            normally=minutes("normally"),
            completely=minutes("completely"),
            count=row.get("count") or 0,
        )
        igdb_details_cache.set(("time_to_beat", igdb_id), times)
        return times

    async def fetch_trending(self) -> list[GameData]:
        """Return the most visited games on IGDB, best first, 18+ included."""
        cached = igdb_trending_cache.get("games")
        if cached is not None:
            return cast(list[GameData], cached)
        rows = await self._query(
            "popularity_primitives",
            f"fields game_id,value; where popularity_type = {POPULARITY_TYPE_VISITS};"
            f" sort value desc; limit {TRENDING_SIZE};",
        )
        ranks = {row["game_id"]: rank for rank, row in enumerate(rows) if row.get("game_id")}
        games: list[GameData] = []
        if ranks:
            games = await self.fetch_games(
                [
                    f"id = {id_list(list(ranks))}",
                    *base_conditions(STANDALONE_GAME_TYPES, show_adult=True),
                ],
                limit=TRENDING_SIZE,
                cache=None,
            )
            games.sort(key=lambda game: ranks[game.igdb_id])
        igdb_trending_cache.set("games", games)
        return games

    async def fetch_filters(self) -> GameFilters:
        """Return the values offered in the Discover filter."""
        cached = igdb_details_cache.get("filters")
        if cached is not None:
            return cast(GameFilters, cached)

        async def options(endpoint: str, where: str = "") -> list[tuple[int, str]]:
            rows = await self._query(endpoint, f"fields name; {where}sort name asc; limit 100;")
            return [(row["id"], row["name"]) for row in rows]

        order = {platform_id: i for i, platform_id in enumerate(PLATFORM_IDS)}
        platforms = await options("platforms", f"where id = {id_list(PLATFORM_IDS)}; ")
        filters = GameFilters(
            genres=await options("genres"),
            # 18+ games are a setting, not a filter (S-12)
            themes=[t for t in await options("themes") if t[0] != EROTIC_THEME_ID],
            game_modes=await options("game_modes"),
            platforms=sorted(platforms, key=lambda p: order.get(p[0], len(order))),
        )
        igdb_details_cache.set("filters", filters)
        return filters


_client: IgdbClient | None = None


def get_igdb_client() -> IgdbClient:
    """Return the shared client of this process."""
    global _client
    if _client is None:
        _client = IgdbClient()
    return _client


async def close_igdb_client() -> None:
    global _client
    if _client is not None:
        await _client.close()
        _client = None
