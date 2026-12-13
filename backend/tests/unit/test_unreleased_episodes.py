"""Unreleased-episode guard (Continue Watching must not offer/accept unaired episodes)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.catalog.models import Media
from app.tracking import episodes as episodes_mod
from app.tracking.episodes import assert_episode_released
from app.tracking.exceptions import InvalidPositionError


class _ScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


class _Session:
    def __init__(self, value: Any = None) -> None:
        self._value = value

    async def execute(self, *_a: Any, **_k: Any) -> _ScalarResult:
        return _ScalarResult(self._value)


@pytest.mark.asyncio
async def test_anime_episode_beyond_aired_count_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _aired(_s: Any, _m: Any) -> int:
        return 4

    monkeypatch.setattr(episodes_mod, "get_aired_anime_episode_count", _aired)
    media = Media(id=uuid.uuid4(), kind="anime", anilist_id=1, title="A")
    await assert_episode_released(_Session(), media, None, 4)  # type: ignore[arg-type]
    with pytest.raises(InvalidPositionError, match="unreleased episode"):
        await assert_episode_released(_Session(), media, None, 5)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_tv_future_episode_rejected_past_allowed() -> None:
    media = Media(id=uuid.uuid4(), kind="tv", tmdb_id=1, title="T")
    today = datetime.now(UTC).date()
    with pytest.raises(InvalidPositionError, match="unreleased episode"):
        await assert_episode_released(
            _Session(today + timedelta(days=3)), media, 1, 2  # type: ignore[arg-type]
        )
    await assert_episode_released(
        _Session(today - timedelta(days=3)), media, 1, 2  # type: ignore[arg-type]
    )
    await assert_episode_released(_Session(None), media, 1, 2)  # type: ignore[arg-type]
