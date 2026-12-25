"""Episode lists of Cinemeta, the catalogue Stremio numbers its episodes by."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

import httpx

from app.core.cache import cinemeta_videos_cache
from app.core.upstream import RequestSpacer, UpstreamError, request_with_retry

BASE_URL = "https://v3-cinemeta.strem.io"
REQUEST_INTERVAL_SECONDS = 0.1
#: Videos that aren't an episode; they come first in Stremio's order
UNNUMBERED = -1


@dataclass(frozen=True, slots=True)
class Video:
    """An episode as Stremio knows it."""

    id: str
    season: int
    episode: int
    released: str


@dataclass(frozen=True, slots=True)
class Series:
    """A show with its episodes in the order Stremio uses for its list of watched ones."""

    name: str = ""
    videos: tuple[Video, ...] = ()


def parse_series(meta: dict[str, Any]) -> Series:
    videos = []
    for raw in meta.get("videos") or []:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        season, episode = raw.get("season"), raw.get("episode", raw.get("number"))
        if not isinstance(season, int) or not isinstance(episode, int):
            season = episode = UNNUMBERED
        videos.append(Video(str(raw["id"]), season, episode, str(raw.get("released") or "")))
    videos.sort(key=lambda video: (video.season, video.episode, video.released))
    return Series(str(meta.get("name") or ""), tuple(videos))


class CinemetaClient:
    """Reads the public catalogue; it needs no account."""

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

    async def fetch_series(self, imdb_id: str, *, use_cache: bool = True) -> Series:
        """Return a show; it has no episodes when the catalogue doesn't know it."""
        if use_cache and (cached := cinemeta_videos_cache.get(imdb_id)) is not None:
            return cast(Series, cached)
        response = await request_with_retry(
            lambda: self._http.get(
                f"{BASE_URL}/meta/series/{imdb_id}.json", follow_redirects=True
            ),
            name="Stremio's catalogue",
            spacer=self._spacer,
            backoff_seconds=self._backoff,
        )
        series = Series()
        if response.status_code != 404:
            try:
                response.raise_for_status()
                series = parse_series(response.json().get("meta") or {})
            except (httpx.HTTPStatusError, ValueError, AttributeError) as exc:
                raise UpstreamError("Stremio's catalogue sent an unreadable answer.") from exc
        cinemeta_videos_cache.set(imdb_id, series)
        return series
