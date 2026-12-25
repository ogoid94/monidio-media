"""Stand-ins for Stremio, its catalogue and Nuvio that behave like the real services."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs

import httpx

from app.screen.service import TmdbNotFoundError
from app.sync.cinemeta import Video
from app.sync.stremio import write_watched


def millis(value: datetime) -> int:
    return round(value.timestamp() * 1000)


def iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


class FakeServices:
    """One HTTP transport for all three hosts. `down` holds the hosts that answer 503."""

    def __init__(self) -> None:
        self.down: set[str] = set()
        self.calls: list[str] = []
        # Stremio
        self.link_key: str | None = None
        self.sessions: dict[str, dict[str, Any]] = {}
        self.library: dict[str, dict[str, Any]] = {}
        self.series: dict[str, tuple[str, list[Video]]] = {}
        # Nuvio
        self.password = "correct horse"
        self.profiles = [{"profile_index": 1, "name": "Main"}]
        self.access = "access-0"
        self.refresh = "refresh-0"
        self.token_number = 0
        self.is_token_expired = False
        self.nuvio_library: dict[int, list[dict[str, Any]]] = {}
        self.nuvio_watched: dict[int, list[dict[str, Any]]] = {}
        self.event_number = 1

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        self.calls.append(f"{host}{path}")
        if host in self.down:
            return httpx.Response(503, headers={"Retry-After": "0"})
        body = json.loads(request.content) if request.content else {}
        if host == "link.stremio.com":
            return self._link(path)
        if host == "api.strem.io":
            return self._stremio(path.rsplit("/", 1)[1], body)
        if host == "v3-cinemeta.strem.io":
            return self._cinemeta(path.rsplit("/", 1)[1].removesuffix(".json"))
        assert host == "api.nuvio.tv", f"unexpected request to {host}"
        return self._nuvio(request, path, body)

    # --- Stremio -----------------------------------------------------------------------------
    def _link(self, path: str) -> httpx.Response:
        if path.endswith("create"):
            link = {"success": True, "code": "AB12", "link": "https://link.stremio.com/AB12"}
            return httpx.Response(200, json={"result": link})
        if self.link_key is None:
            error = {"code": 101, "message": "Invalid or expired token"}
            return httpx.Response(200, json={"error": error})
        return httpx.Response(200, json={"result": {"success": True, "authKey": self.link_key}})

    def _stremio(self, method: str, body: dict[str, Any]) -> httpx.Response:
        user = self.sessions.get(body.get("authKey", ""))
        if user is None:
            error = {"code": 1, "message": "Session does not exist"}
            return httpx.Response(200, json={"result": None, "error": error})
        result: Any = {"success": True}
        if method == "getUser":
            result = user
        elif method == "datastoreMeta":
            result = [
                [key, millis(datetime.fromisoformat(item["_mtime"]))]
                for key, item in self.library.items()
            ]
        elif method == "datastoreGet":
            result = [self.library[key] for key in body["ids"] if key in self.library]
        elif method == "datastorePut":
            for item in body["changes"]:
                self.library[item["_id"]] = item
        elif method == "logout":
            del self.sessions[body["authKey"]]
        return httpx.Response(200, json={"result": result})

    def _cinemeta(self, imdb_id: str) -> httpx.Response:
        if imdb_id not in self.series:
            return httpx.Response(404, text="Not found")
        name, videos = self.series[imdb_id]
        raw = [
            {"id": v.id, "season": v.season, "number": v.episode, "released": v.released}
            for v in reversed(videos)
        ]
        return httpx.Response(200, json={"meta": {"id": imdb_id, "name": name, "videos": raw}})

    def add_series(self, imdb_id: str, name: str, seasons: dict[int, int]) -> list[Video]:
        videos = [
            Video(f"{imdb_id}:{season}:{number}", season, number, f"20{season + 10}-01-01")
            for season, count in sorted(seasons.items())
            for number in range(1, count + 1)
        ]
        self.series[imdb_id] = (name, videos)
        return videos

    def add_item(
        self,
        item_id: str,
        kind: str,
        name: str,
        *,
        changed: datetime,
        saved: bool = True,
        **state: Any,
    ) -> dict[str, Any]:
        """Put a title into the Stremio library, like the apps do."""
        item = {
            "_id": item_id,
            "name": name,
            "type": kind,
            "removed": not saved,
            "temp": False,
            "_mtime": iso(changed),
            "unknownField": "kept",
            "state": {"timesWatched": 0, "timeOffset": 0, "lastWatched": None, **state},
        }
        self.library[item_id] = item
        return item

    def watch_in_stremio(
        self, item_id: str, name: str, episodes: list[tuple[int, int]], at: datetime
    ) -> None:
        """Mark exactly these episodes as watched; the last one is the one played at `at`."""
        videos = self.series[item_id][1]
        index = {(video.season, video.episode): i for i, video in enumerate(videos)}
        season, number = episodes[-1]
        self.add_item(
            item_id,
            "series",
            name,
            changed=at,
            watched=write_watched([index[episode] for episode in episodes], videos),
            video_id=f"{item_id}:{season}:{number}",
            lastWatched=iso(at),
        )

    # --- Nuvio -------------------------------------------------------------------------------
    def _token_answer(self) -> httpx.Response:
        self.token_number += 1
        self.access = f"access-{self.token_number}"
        self.refresh = f"refresh-{self.token_number}"
        self.is_token_expired = False
        return httpx.Response(
            200,
            json={
                "access_token": self.access,
                "refresh_token": self.refresh,
                "expires_in": 3600,
                "user": {"id": "nuvio-user", "email": "me@example.com"},
            },
        )

    def _nuvio(self, request: httpx.Request, path: str, body: dict[str, Any]) -> httpx.Response:
        assert request.headers["apikey"]
        if path == "/auth/v1/token":
            if parse_qs(request.url.query.decode())["grant_type"] == ["password"]:
                if body["password"] != self.password:
                    return httpx.Response(400, json={"error_code": "invalid_credentials"})
                return self._token_answer()
            if body["refresh_token"] != self.refresh:  # every one of them works only once
                return httpx.Response(400, json={"error_code": "refresh_token_not_found"})
            return self._token_answer()
        is_signed = request.headers.get("Authorization") == f"Bearer {self.access}"
        if not is_signed or self.is_token_expired:
            return httpx.Response(401, json={"code": "PGRST301"})
        if path == "/auth/v1/logout":
            assert request.url.query == b"scope=local"
            self.access = self.refresh = "signed out"
            return httpx.Response(204)
        return httpx.Response(200, json=self._nuvio_call(path.rsplit("/", 1)[1], body))

    def _nuvio_call(self, function: str, body: dict[str, Any]) -> Any:
        if function == "sync_pull_profiles":
            return self.profiles
        profile = body["p_profile_id"]
        library = self.nuvio_library.setdefault(profile, [])
        watched = self.nuvio_watched.setdefault(profile, [])
        if function.endswith("_delta_cursor"):
            return self.event_number
        if function == "sync_pull_library":
            return library[body["p_offset"] : body["p_offset"] + body["p_limit"]]
        if function == "sync_pull_watched_items":
            start = (body["p_page"] - 1) * body["p_page_size"]
            return watched[start : start + body["p_page_size"]]
        assert len(body["p_items"]) <= 500
        self.event_number += 1
        if function == "sync_push_library_items":
            library.extend(body["p_items"])
            return None
        assert function == "sync_push_watched_items"
        assert all(item["watched_at"] and item["title"] for item in body["p_items"])
        watched.extend(body["p_items"])
        return None

    def watch_in_nuvio(
        self,
        content_id: str,
        kind: str,
        title: str,
        at: datetime,
        *,
        season: int | None = None,
        episode: int | None = None,
        profile: int = 1,
    ) -> None:
        """Log a play; the same position again only changes its date, like in Nuvio."""
        self.event_number += 1
        rows = self.nuvio_watched.setdefault(profile, [])
        identity = {
            "content_id": content_id, "content_type": kind, "season": season, "episode": episode,
        }
        rows[:] = [row for row in rows if any(row[key] != identity[key] for key in identity)]
        rows.append({**identity, "title": title, "watched_at": millis(at)})


class FakeTmdb:
    """Knows a few titles by TMDB and IMDb ID."""

    def __init__(self) -> None:
        self.details: dict[tuple[str, int], dict[str, Any]] = {}
        self.anime: set[tuple[str, int]] = set()
        self.is_down = False

    def add(
        self,
        kind: str,
        tmdb_id: int,
        name: str,
        imdb_id: str | None = None,
        *,
        seasons: dict[int, int] | None = None,
        status: str = "Ended",
        is_anime: bool = False,
    ) -> None:
        if is_anime:
            self.anime.add((kind, tmdb_id))
        self.details[(kind, tmdb_id)] = {
            "id": tmdb_id,
            "name": name,
            "title": name,
            "status": status,
            "release_date": "2010-01-01",
            "first_air_date": "2010-01-01",
            "poster_path": f"/{tmdb_id}.jpg",
            "genres": [{"id": 16, "name": "Animation"}] if is_anime else [],
            "original_language": "ja" if is_anime else "en",
            "origin_country": ["JP"] if is_anime else ["US"],
            "seasons": [
                {
                    "season_number": number,
                    "name": f"Season {number}",
                    "episode_count": count,
                    "air_date": "2010-01-01",
                }
                for number, count in (seasons or {}).items()
            ],
            "external_ids": {"imdb_id": imdb_id},
        }

    async def fetch_details(self, kind: str, tmdb_id: int, **_: Any) -> dict[str, Any]:
        if self.is_down:
            raise RuntimeError("TMDB is down")
        if (kind, tmdb_id) not in self.details:
            raise TmdbNotFoundError("unknown")
        return self.details[(kind, tmdb_id)]

    async def fetch_season_details(self, tmdb_id: int, season: int, **_: Any) -> dict[str, Any]:
        count = {
            s["season_number"]: s["episode_count"] for s in self.details[("tv", tmdb_id)]["seasons"]
        }[season]
        return {
            "episodes": [
                {"episode_number": n, "name": f"Episode {n}", "air_date": "2010-01-01"}
                for n in range(1, count + 1)
            ]
        }

    async def find_by_external_id(self, external_id: Any, **_: Any) -> dict[str, Any]:
        if self.is_down:
            raise RuntimeError("TMDB is down")
        answer: dict[str, Any] = {"movie_results": [], "tv_results": []}
        for (kind, tmdb_id), details in self.details.items():
            if details["external_ids"]["imdb_id"] == external_id:
                answer[f"{kind}_results"].append({"id": tmdb_id})
        return answer


