"""Stremio account: sign-in by link, library and watched episodes (INGESTION §8)."""

from __future__ import annotations

import base64
import binascii
import zlib
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.upstream import RequestSpacer, UpstreamError, request_with_retry
from app.sync.cinemeta import UNNUMBERED, Video
from app.sync.remote import (
    WHOLE,
    RemoteTitle,
    SignedOutError,
    as_int,
    episode_key,
    plausible,
)

API_URL = "https://api.strem.io/api"
LINK_URL = "https://link.stremio.com/api/v2"
REQUEST_INTERVAL_SECONDS = 0.1
#: More than any show needs; stops a manipulated value from filling the memory
MAX_BITFIELD_BYTES = 8192

_COLLECTION = "libraryItem"
_NO_SESSION = 1
_LINK_PENDING = 101
_KINDS: dict[str, Any] = {"movie": "movie", "series": "tv"}


class StremioClient:
    """The API that the Stremio apps use."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        interval: float = REQUEST_INTERVAL_SECONDS,
        backoff_seconds: float = 1.0,
    ) -> None:
        self._http = http_client
        self._spacer = RequestSpacer(interval)
        self._backoff = backoff_seconds

    async def _send(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        response = await request_with_retry(
            lambda: self._http.request(method, url, **kwargs),
            name="Stremio",
            spacer=self._spacer,
            backoff_seconds=self._backoff,
        )
        try:
            data = response.json()
        except ValueError as exc:
            raise UpstreamError("Stremio sent an unreadable answer.") from exc
        if not isinstance(data, dict) or not ("result" in data or "error" in data):
            raise UpstreamError("Stremio sent an unreadable answer.")
        return data

    async def _call(self, method: str, body: dict[str, Any]) -> Any:
        data = await self._send("POST", f"{API_URL}/{method}", json=body)
        if error := data.get("error"):
            code = error.get("code") if isinstance(error, dict) else None
            if code == _NO_SESSION:
                raise SignedOutError("Stremio has signed this app out. Connect again.")
            raise UpstreamError(f"Stremio refused the request (error {code}).")
        return data["result"]

    async def create_link(self) -> tuple[str, str]:
        """Return (code, page): the user signs in on that page to allow the connection."""
        data = await self._send("GET", f"{LINK_URL}/create", params={"type": "Create"})
        result = data.get("result") or {}
        if not result.get("code") or not str(result.get("link")).startswith("https://"):
            raise UpstreamError("Stremio did not send a sign-in link. Try again later.")
        return str(result["code"]), str(result["link"])

    async def read_link(self, code: str) -> str | None:
        """Return the key once the user has signed in on the page, None before that."""
        data = await self._send("GET", f"{LINK_URL}/read", params={"type": "Read", "code": code})
        if error := data.get("error"):
            if error.get("code") == _LINK_PENDING:
                return None
            raise UpstreamError(f"Stremio refused the link (error {error.get('code')}).")
        key = (data.get("result") or {}).get("authKey")
        return str(key) if key else None

    async def fetch_account(self, key: str) -> tuple[str, str]:
        """Return (ID, email) of the signed-in user."""
        user = await self._call("getUser", {"type": "GetUser", "authKey": key})
        return str(user["_id"]), str(user.get("email") or "Stremio")

    async def fetch_versions(self, key: str) -> dict[str, int]:
        """Return when each library item was last changed (milliseconds)."""
        rows = await self._call("datastoreMeta", {"authKey": key, "collection": _COLLECTION})
        return {str(item_id): as_int(changed) for item_id, changed in rows}

    async def fetch_items(self, key: str, ids: Sequence[str]) -> list[dict[str, Any]]:
        """Return library items with everything Stremio stores about them."""
        items = await self._call(
            "datastoreGet",
            {"authKey": key, "collection": _COLLECTION, "ids": list(ids), "all": False},
        )
        return [item for item in items if isinstance(item, dict) and item.get("_id")]

    async def save_items(self, key: str, items: Sequence[dict[str, Any]]) -> None:
        await self._call(
            "datastorePut", {"authKey": key, "collection": _COLLECTION, "changes": list(items)}
        )

    async def sign_out(self, key: str) -> None:
        await self._call("logout", {"type": "Logout", "authKey": key})


# ---------------------------------------------------------------------------
# Watched episodes: "<last watched video>:<its position>:<zlib + base64 bit list>"
# ---------------------------------------------------------------------------
def read_watched(value: str, videos: Sequence[Video]) -> set[int] | None:
    """Return the positions of the watched videos; None when they can't be told.

    The list may have changed since: the last watched video says by how much it has shifted.
    """
    try:
        last_video, length, encoded = value.rsplit(":", 2)
        stream = zlib.decompressobj()
        bits = stream.decompress(base64.b64decode(encoded), MAX_BITFIELD_BYTES)
        shift = int(length) - 1
    except (ValueError, binascii.Error, zlib.error):
        return None
    if not any(bits):
        return set()
    position = next((i for i, video in enumerate(videos) if video.id == last_video), None)
    if position is None:
        return None
    shift -= position
    watched = set()
    for index in range(len(videos)):
        bit = index + shift
        if 0 <= bit < len(bits) * 8 and bits[bit // 8] >> (bit % 8) & 1:
            watched.add(index)
    return watched


def write_watched(watched: Iterable[int], videos: Sequence[Video]) -> str:
    """Return the value for these positions, in the format of `read_watched`."""
    positions = set(watched)
    bits = bytearray((len(videos) + 7) // 8)
    for index in positions:
        bits[index // 8] |= 1 << (index % 8)
    last = max(positions, default=0)
    encoded = base64.b64encode(zlib.compress(bytes(bits), 6)).decode()
    return f"{videos[last].id}:{last + 1}:{encoded}"


# ---------------------------------------------------------------------------
# Library items
# ---------------------------------------------------------------------------
def parse_date(value: Any) -> datetime | None:
    """Parse one of Stremio's ISO dates; empty text means none."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def format_date(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def item_kind(item: dict[str, Any]) -> Any:
    """Return "movie" or "tv"; None for channels and other types."""
    return _KINDS.get(str(item.get("type")))


def item_state(item: dict[str, Any]) -> dict[str, Any]:
    state = item.get("state")
    return state if isinstance(state, dict) else {}


def parse_item(
    item: dict[str, Any],
    version: int,
    videos: Sequence[Video],
    *,
    synced_at: datetime | None,
    now: datetime,
) -> RemoteTitle:
    """Turn a library item into what the sync works with.

    Stremio keeps one date per title. It belongs to the video played last; episodes that
    became watched since the last sync at `synced_at` get it too, or the date of the change.
    Everything else has no known date.
    """
    state = item_state(item)
    title = RemoteTitle(
        external_id=str(item["_id"]),
        kind=item_kind(item),
        title=str(item.get("name") or item["_id"]),
        version=version,
        in_library=not item.get("removed") and not item.get("temp"),
    )
    last_watched = plausible(parse_date(state.get("lastWatched")), now)
    if title.kind == "movie":
        title.plays = max(as_int(state.get("timesWatched")), as_int(state.get("flaggedWatched")))
        if title.plays:
            title.watched[WHOLE] = last_watched
        return title

    if not state.get("watched"):
        return title
    positions = read_watched(str(state["watched"]), videos)
    if positions is None:
        title.problem = "Stremio's episode list has changed, so its watched episodes are unclear"
        return title
    recent = None
    if synced_at is not None:
        changed = plausible(datetime.fromtimestamp(version / 1000, UTC), now)
        recent = next((d for d in (last_watched, changed) if d and d > synced_at), None)
    for index in positions:
        video = videos[index]
        if video.season == UNNUMBERED:
            continue
        is_last_played = video.id == state.get("video_id")
        key = episode_key(video.season, video.episode)
        title.watched[key] = last_watched if is_last_played else recent
    return title


def new_item(external_id: str, kind: str, title: str, now: datetime) -> dict[str, Any]:
    """Return a title that isn't in the account yet, like Stremio creates it for a played one."""
    return {
        "_id": external_id,
        "name": title,
        "type": "movie" if kind == "movie" else "series",
        "poster": f"https://images.metahub.space/poster/small/{external_id}/img",
        "posterShape": "poster",
        "removed": True,
        "temp": True,
        "_ctime": format_date(now),
        "_mtime": format_date(now),
        "state": {
            "lastWatched": None,
            "timeWatched": 0,
            "timeOffset": 0,
            "overallTimeWatched": 0,
            "timesWatched": 0,
            "flaggedWatched": 0,
            "duration": 0,
            "video_id": None,
            "watched": None,
            "noNotif": False,
        },
        "behaviorHints": {
            "defaultVideoId": external_id if kind == "movie" else None,
            "featuredVideoId": None,
            "hasScheduledVideos": kind != "movie",
        },
    }
