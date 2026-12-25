"""Nuvio account: sign-in, profiles, library and watch history (INGESTION §8)."""

from __future__ import annotations

import re
import zlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.core.errors import DomainError, ValidationError
from app.core.upstream import RequestSpacer, UpstreamError, request_with_retry
from app.sync.remote import (
    WHOLE,
    RemoteTitle,
    SignedOutError,
    as_int,
    episode_key,
    from_millis,
)

BASE_URL = "https://api.nuvio.tv"
#: Nuvio publishes this key for every app that isn't its own; it is not a secret
PUBLIC_KEY = "sb_publishable_1Clq8rlTVACkdcZuqr6_AD__xUUC_EN"
REQUEST_INTERVAL_SECONDS = 0.1
PAGE_SIZE = 500
MAX_PAGES = 200

_KINDS: dict[str, Any] = {"movie": "movie", "series": "tv"}
#: Episodes are saved as "Breaking Bad S01E01"
_EPISODE_SUFFIX = re.compile(r"\s+S\d+E\d+$")


@dataclass(frozen=True, slots=True)
class Tokens:
    """A sign-in: the access token lasts an hour, the refresh token works once."""

    access: str
    refresh: str
    expires_at: datetime

    @classmethod
    def from_answer(cls, data: dict[str, Any]) -> Tokens:
        lifetime = timedelta(seconds=as_int(data.get("expires_in")) or 3600)
        return cls(
            str(data["access_token"]), str(data["refresh_token"]), datetime.now(UTC) + lifetime
        )

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Tokens:
        return cls(data["access"], data["refresh"], datetime.fromisoformat(data["expires_at"]))

    def to_json(self) -> dict[str, str]:
        return {
            "access": self.access,
            "refresh": self.refresh,
            "expires_at": self.expires_at.isoformat(),
        }


class NuvioClient:
    """Requests on behalf of one signed-in user."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        tokens: Tokens | None = None,
        *,
        on_refresh: Callable[[Tokens], Awaitable[None]] | None = None,
        interval: float = REQUEST_INTERVAL_SECONDS,
        backoff_seconds: float = 1.0,
    ) -> None:
        self._http = http_client
        self.tokens = tokens
        self._on_refresh = on_refresh
        self._spacer = RequestSpacer(interval)
        self._backoff = backoff_seconds

    async def _post(self, path: str, body: dict[str, Any], *, signed: bool) -> httpx.Response:
        headers = {"apikey": PUBLIC_KEY}
        if signed and self.tokens:
            headers["Authorization"] = f"Bearer {self.tokens.access}"
        return await request_with_retry(
            lambda: self._http.post(f"{BASE_URL}{path}", json=body, headers=headers),
            name="Nuvio",
            spacer=self._spacer,
            backoff_seconds=self._backoff,
        )

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json() if response.content else None
        except ValueError as exc:
            raise UpstreamError("Nuvio sent an unreadable answer.") from exc

    async def sign_in(self, email: str, password: str) -> tuple[str, str]:
        """Sign in and return (ID, email) of the user."""
        response = await self._post(
            "/auth/v1/token?grant_type=password",
            {"email": email, "password": password},
            signed=False,
        )
        data = self._json(response)
        if response.status_code in (400, 401, 403, 422):
            reason = data.get("error_code") if isinstance(data, dict) else None
            if reason == "email_not_confirmed":
                raise ValidationError("Confirm your email address with Nuvio first.")
            raise ValidationError("Nuvio doesn't accept this email and password.")
        try:
            response.raise_for_status()
            self.tokens = Tokens.from_answer(data)
            user = data["user"]
            return str(user["id"]), str(user.get("email") or email)
        except (httpx.HTTPStatusError, KeyError, TypeError) as exc:
            raise UpstreamError("Nuvio sent an unexpected answer to the sign-in.") from exc

    @staticmethod
    def _is_expiring(tokens: Tokens) -> bool:
        return tokens.expires_at <= datetime.now(UTC) + timedelta(minutes=2)

    async def _refresh(self) -> None:
        assert self.tokens is not None
        response = await self._post(
            "/auth/v1/token?grant_type=refresh_token",
            {"refresh_token": self.tokens.refresh},
            signed=False,
        )
        if response.status_code in (400, 401, 403):
            raise SignedOutError("Nuvio has signed this app out. Connect again.")
        try:
            response.raise_for_status()
            self.tokens = Tokens.from_answer(self._json(response))
        except (httpx.HTTPStatusError, KeyError, TypeError) as exc:
            raise UpstreamError("Nuvio sent an unexpected answer to the sign-in.") from exc
        if self._on_refresh:
            await self._on_refresh(self.tokens)

    async def _call(self, function: str, body: dict[str, Any] | None = None) -> Any:
        if self.tokens is None:
            raise SignedOutError("Nuvio is not signed in.")
        is_new = self._is_expiring(self.tokens)
        if is_new:
            await self._refresh()
        path = f"/rest/v1/rpc/{function}"
        response = await self._post(path, body or {}, signed=True)
        if response.status_code == 401 and not is_new:
            await self._refresh()
            response = await self._post(path, body or {}, signed=True)
        if response.status_code == 401:
            raise SignedOutError("Nuvio has signed this app out. Connect again.")
        if response.status_code >= 400:
            raise UpstreamError(f"Nuvio refused the request (HTTP {response.status_code}).")
        return self._json(response)

    async def fetch_profiles(self) -> list[dict[str, Any]]:
        """Return [{"id": 1, "name": "Main"}, …]."""
        rows = await self._call("sync_pull_profiles")
        profiles = [
            {"id": as_int(row.get("profile_index")), "name": str(row.get("name") or "Profile")}
            for row in rows or []
        ]
        return sorted(profiles, key=lambda profile: profile["id"]) or [{"id": 1, "name": "Main"}]

    async def fetch_cursor(self, profile_id: int) -> dict[str, int]:
        """Return event numbers that go up with every change of the library or history."""
        body = {"p_profile_id": profile_id}
        return {
            "library": as_int(await self._call("sync_get_library_delta_cursor", body)),
            "watched": as_int(await self._call("sync_get_watched_items_delta_cursor", body)),
        }

    async def _pages(
        self, function: str, page_body: Callable[[int], dict[str, int]]
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for page in range(MAX_PAGES):
            batch = await self._call(function, page_body(page)) or []
            rows += [row for row in batch if isinstance(row, dict)]
            if len(batch) < PAGE_SIZE:
                break
        return rows

    async def fetch_titles(self, profile_id: int, now: datetime) -> list[RemoteTitle]:
        """Return the library and the watch history of a profile, joined by title."""
        library = await self._pages(
            "sync_pull_library",
            lambda page: {
                "p_profile_id": profile_id, "p_limit": PAGE_SIZE, "p_offset": page * PAGE_SIZE,
            },
        )
        history = await self._pages(
            "sync_pull_watched_items",
            lambda page: {
                "p_profile_id": profile_id, "p_page": page + 1, "p_page_size": PAGE_SIZE,
            },
        )
        titles: dict[tuple[str, str], RemoteTitle] = {}

        def get_title(row: dict[str, Any], name: Any) -> RemoteTitle | None:
            kind, external_id = _KINDS.get(str(row.get("content_type"))), row.get("content_id")
            if kind is None or not external_id:
                return None
            return titles.setdefault(
                (kind, str(external_id)),
                RemoteTitle(
                    str(external_id), kind, str(name or external_id), 0, has_exact_dates=True
                ),
            )

        for row in library:
            if title := get_title(row, row.get("name")):
                title.in_library = True
        for row in history:
            season, episode = row.get("season"), row.get("episode")
            title = get_title(row, _EPISODE_SUFFIX.sub("", str(row.get("title") or "")))
            if title is None:
                continue
            if title.kind == "movie":
                key = WHOLE
            elif isinstance(season, int) and isinstance(episode, int):
                key = episode_key(season, episode)
            else:
                continue
            date = from_millis(row.get("watched_at"), now)
            known = title.watched.get(key)
            title.watched[key] = max((d for d in (known, date) if d), default=None)
        for title in titles.values():
            state = (title.in_library, sorted(title.watched.items()))
            title.version = zlib.crc32(repr(state).encode())
        return list(titles.values())

    async def save_library(self, profile_id: int, items: Sequence[dict[str, Any]]) -> None:
        """Add titles to the library; the others in it stay as they are."""
        for start in range(0, len(items), PAGE_SIZE):
            await self._call(
                "sync_push_library_items",
                {"p_profile_id": profile_id, "p_items": list(items[start : start + PAGE_SIZE])},
            )

    async def save_watched(self, profile_id: int, items: Sequence[dict[str, Any]]) -> None:
        """Add plays to the watch history; nothing is removed."""
        for start in range(0, len(items), PAGE_SIZE):
            await self._call(
                "sync_push_watched_items",
                {"p_profile_id": profile_id, "p_items": list(items[start : start + PAGE_SIZE])},
            )

    async def sign_out(self) -> None:
        """End this sign-in only; without the scope Nuvio would sign out every device."""
        if self.tokens and self._is_expiring(self.tokens):
            await self._refresh()
        response = await self._post("/auth/v1/logout?scope=local", {}, signed=True)
        if response.status_code >= 400:
            raise DomainError(f"Nuvio answered HTTP {response.status_code}")
