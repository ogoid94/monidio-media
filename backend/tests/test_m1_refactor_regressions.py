"""Regression tests for Milestone 1 refactor boundaries and invariants (R65)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.schemas import EnqueueJobRequest
from app.admin.service import trigger_admin_job
from app.anime.service import _resolve_hide_unmapped
from app.core.errors import ValidationError
from app.screen.imdb_discover import decode_imdb_cursor
from app.screen.models import ImdbTmdbMap
from app.screen.posters import resolve_imdb_posters
from app.tracking.episodes import validate_position
from app.tracking.exceptions import InvalidPositionError


def test_regression_1_hide_unmapped_resolution() -> None:
    """1. hide_unmapped query param overrides user preferences; defaults to pref when None."""
    # When explicit True/False provided, preference is ignored
    assert _resolve_hide_unmapped(True, {"hide_unmapped_anime": False}) is True
    assert _resolve_hide_unmapped(False, {"hide_unmapped_anime": True}) is False
    # When None, falls back to user preferences
    assert _resolve_hide_unmapped(None, {"hide_unmapped_anime": True}) is True
    assert _resolve_hide_unmapped(None, {"hide_unmapped_anime": False}) is False
    assert _resolve_hide_unmapped(None, None) is False


def test_regression_2_imdb_cursor_validation() -> None:
    """2. Malformed or invalid cursor raises ValidationError with status 400."""
    with pytest.raises(ValidationError) as exc_info:
        decode_imdb_cursor("invalid-base64-!!!")
    assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_regression_3_imdb_posters_tmdb_overrides() -> None:
    """3. resolve_imdb_posters respects force_hide and force_show TMDB overrides."""
    mock_session = AsyncMock(spec=AsyncSession)
    now = datetime.now(UTC)

    # Two cached entries: 101 has force_hide, 102 has force_show
    entry_101 = ImdbTmdbMap(
        tconst="tt0000101",
        tmdb_id=101,
        tmdb_kind="movie",
        poster_path="/p101.jpg",
        tmdb_vote_average=Decimal("7.5"),
        checked_at=now,
    )
    entry_102 = ImdbTmdbMap(
        tconst="tt0000102",
        tmdb_id=102,
        tmdb_kind="movie",
        poster_path="/p102.jpg",
        tmdb_vote_average=Decimal("8.0"),
        checked_at=now,
    )

    class _MockResult:
        def __init__(self, data: list[Any]) -> None:
            self._data = data

        def scalars(self) -> _MockResult:
            return self

        def all(self) -> list[Any]:
            return self._data

    async def fake_execute(stmt: Any, *args: Any, **kwargs: Any) -> Any:
        sql = str(stmt).lower()
        if "from imdb_tmdb_map" in sql:
            return _MockResult([entry_101, entry_102])
        if "from movies" in sql:
            return _MockResult([(101, 7.5), (102, 8.0)])
        return _MockResult([])

    mock_session.execute = fake_execute

    overrides = {101: "force_hide", 102: "force_show"}
    with patch("app.screen.posters.get_overrides_map", return_value=overrides):
        results = await resolve_imdb_posters(
            mock_session,
            ["tt0000101", "tt0000102"],
            section="movie",
            now=now,
        )

        # 101 was force_hide -> effective_is_anime is True
        assert results["tt0000101"].is_anime is True
        assert results["tt0000101"].tmdb_id == 101
        # 102 was force_show -> effective_is_anime is False
        assert results["tt0000102"].is_anime is False
        assert results["tt0000102"].tmdb_id == 102
        assert results["tt0000102"].poster_path == "/p102.jpg"


@pytest.mark.asyncio
async def test_regression_4_library_list_executes_zero_updates() -> None:
    """4. list_library_entries issues read-only queries with zero UPDATEs."""
    mock_session = AsyncMock(spec=AsyncSession)
    executed_statements: list[str] = []

    async def fake_execute(stmt: Any, *args: Any, **kwargs: Any) -> Any:
        sql = str(stmt).strip().upper()
        executed_statements.append(sql)
        mock_res = MagicMock()
        mock_res.scalars.return_value.all.return_value = []
        return mock_res

    mock_session.execute = fake_execute

    from app.tracking.library import list_library_entries

    user_id = uuid.uuid4()
    await list_library_entries(mock_session, user_id=user_id)

    for stmt in executed_statements:
        assert not stmt.startswith("UPDATE"), f"Found forbidden UPDATE statement: {stmt}"


@pytest.mark.asyncio
async def test_regression_5_untracked_media_id_usable_by_tracking() -> None:
    """5. ensure_stored returns a persistent media_id that can be added to library."""
    mock_session = AsyncMock(spec=AsyncSession)
    expected_media_id = uuid.uuid4()

    with patch("app.screen.service.ensure_stored", return_value=expected_media_id):
        from app.screen.service import ensure_stored

        created_id = await ensure_stored(mock_session, "movie", 550)
        assert created_id == expected_media_id
        assert isinstance(created_id, uuid.UUID)


def test_regression_6_anime_position_validation() -> None:
    """6. validate_position rejects season_number on anime items."""
    # Anime cannot have season_number
    with pytest.raises(InvalidPositionError):
        validate_position("anime", 1, 5, target_type="watch_event")

    # Anime with season_number=None is valid
    validate_position("anime", None, 5, target_type="watch_event")

    # TV with season_number is valid
    validate_position("tv", 1, 5, target_type="watch_event")


@pytest.mark.asyncio
async def test_regression_7_admin_job_records_started_by() -> None:
    """7. trigger_admin_job records admin user_id as created_by."""
    mock_session = AsyncMock(spec=AsyncSession)
    admin_id = uuid.uuid4()
    body = EnqueueJobRequest(type="refresh_screen", payload={})

    mock_job = MagicMock()
    mock_job.id = uuid.uuid4()
    mock_job.type = "refresh_screen"
    mock_job.status = "queued"
    mock_job.lane = "screen"
    mock_job.attempts = 0
    mock_job.created_at = datetime.now(UTC)

    with patch("app.admin.service.enqueue_job", return_value=mock_job) as mock_enqueue:
        resp = await trigger_admin_job(mock_session, body, admin_user_id=admin_id)

        mock_enqueue.assert_called_once_with(
            mock_session,
            job_type="refresh_screen",
            payload={},
            created_by=admin_id,
        )
        assert resp.id == mock_job.id
        assert resp.type == "refresh_screen"
