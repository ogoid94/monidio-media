"""Unit tests for library sorting, quick-add, bulk actions, and user data export."""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import status

from app.catalog.models import Media
from app.core.db import get_db_session
from app.main import app
from app.tracking.exceptions import TrackingNotFoundError
from app.tracking.export import export_user_data, export_user_library_csv
from app.tracking.library import (
    bulk_library_action,
    list_library_entries,
    quick_upsert_library_entry,
)
from app.tracking.lists import bulk_remove_list_items
from app.tracking.models import LibraryEntry, ListItem, Rating, WatchEvent
from app.tracking.schemas import (
    BulkActionResponse,
    LibraryBulkActionRequest,
    LibraryEntryResponse,
    LibraryPageResponse,
    LibraryQuickUpsertRequest,
)
from app.users.dependencies import get_current_user
from app.users.models import List, User


class _FakeResult:
    def __init__(self, items: list[Any] | Any = None, rowcount: int = 0) -> None:
        self._items = items
        self.rowcount = rowcount

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        if self._items is None:
            return []
        if isinstance(self._items, list):
            return self._items
        return [self._items]

    def scalar_one_or_none(self) -> Any:
        if isinstance(self._items, list):
            return self._items[0] if self._items else None
        return self._items


def _sample_entry_response(
    user_id: uuid.UUID,
    media_id: uuid.UUID,
    *,
    kind: str = "movie",
    title: str = "Inception",
    entry_status: str = "plan_to_watch",
) -> LibraryEntryResponse:
    now = datetime.now(UTC)
    return LibraryEntryResponse(
        id=uuid.uuid4(),
        user_id=user_id,
        media_id=media_id,
        kind=kind,  # type: ignore[arg-type]
        tmdb_id=27205 if kind == "movie" else None,
        anilist_id=None,
        title=title,
        release_year=2010,
        poster_path="/poster.jpg",
        is_adult=False,
        status=entry_status,  # type: ignore[arg-type]
        is_followed=False,
        notes=None,
        title_rating=9,
        episodes_watched=0,
        total_episodes=None,
        next_episode=None,
        status_updated_at=now,
        notes_updated_at=None,
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def current_test_user() -> User:
    return User(
        id=uuid.uuid4(),
        email="user@example.com",
        cf_sub="user-sub",
        is_disabled=False,
        created_at=datetime.now(UTC),
    )


@pytest.fixture
async def client(current_test_user: User) -> AsyncGenerator[httpx.AsyncClient, None]:
    mock_db = AsyncMock()
    mock_db.commit = AsyncMock()

    async def _db() -> AsyncGenerator[Any, None]:
        yield mock_db

    app.dependency_overrides[get_db_session] = _db
    app.dependency_overrides[get_current_user] = lambda: current_test_user

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_library_sort_params_forwarded_and_validated(
    client: httpx.AsyncClient,
    current_test_user: User,
) -> None:
    expected = LibraryPageResponse(
        items=[_sample_entry_response(current_test_user.id, uuid.uuid4())],
        next_cursor=None,
    )
    with patch(
        "app.tracking.router.list_library_entries",
        new_callable=AsyncMock,
        return_value=expected,
    ) as mock_list:
        for sort_by in ("updated_at", "rating", "title", "release_year"):
            for sort_dir in ("asc", "desc"):
                res = await client.get(
                    "/api/v1/library",
                    params={"sort_by": sort_by, "sort_dir": sort_dir},
                )
                assert res.status_code == status.HTTP_200_OK
                assert mock_list.call_args.kwargs["sort_by"] == sort_by
                assert mock_list.call_args.kwargs["sort_dir"] == sort_dir

        bad = await client.get("/api/v1/library", params={"sort_by": "invalid"})
        assert bad.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT


@pytest.mark.asyncio
async def test_list_library_entries_offset_cursor_and_sorting() -> None:
    user_id = uuid.uuid4()
    media_id = uuid.uuid4()
    now = datetime.now(UTC)
    entry_a = LibraryEntry(
        id=uuid.uuid4(),
        user_id=user_id,
        media_id=media_id,
        status="completed",
        is_followed=True,
        status_updated_at=now,
        created_at=now,
        updated_at=now,
    )
    entry_b = LibraryEntry(
        id=uuid.uuid4(),
        user_id=user_id,
        media_id=uuid.uuid4(),
        status="watching",
        is_followed=True,
        status_updated_at=now,
        created_at=now,
        updated_at=now,
    )

    session = MagicMock()
    session.execute = AsyncMock(return_value=_FakeResult([entry_a, entry_b]))
    hydrated = [
        _sample_entry_response(user_id, entry_a.media_id, title="Alpha", entry_status="completed")
    ]

    with patch(
        "app.tracking.library.hydrate_library_entries",
        new_callable=AsyncMock,
        return_value=hydrated,
    ):
        page = await list_library_entries(
            session,
            user_id,
            sort_by="rating",
            sort_dir="desc",
            limit=1,
        )
        assert len(page.items) == 1
        assert page.next_cursor is not None

        # Passing the offset cursor advances cleanly and rejects mismatched cursor
        page2 = await list_library_entries(
            session,
            user_id,
            sort_by="title",
            sort_dir="asc",
            limit=1,
            cursor=page.next_cursor,
        )
        assert len(page2.items) == 1

        with pytest.raises(ValueError, match="Invalid library cursor timestamp"):
            await list_library_entries(
                session,
                user_id,
                sort_by="updated_at",
                sort_dir="desc",
                cursor=page.next_cursor,
            )


@pytest.mark.asyncio
async def test_quick_upsert_library_entry_resolves_external_ids(
    client: httpx.AsyncClient,
    current_test_user: User,
) -> None:
    mid = uuid.uuid4()
    fake_media = Media(id=mid, kind="movie", tmdb_id=550, title="Fight Club")
    expected = _sample_entry_response(
        current_test_user.id,
        mid,
        title="Fight Club",
        entry_status="plan_to_watch",
    )

    session = AsyncMock()
    with (
        patch(
            "app.tracking.library.get_or_create",
            new_callable=AsyncMock,
            return_value=fake_media,
        ),
        patch(
            "app.tracking.library.upsert_library_entry",
            new_callable=AsyncMock,
            return_value=expected,
        ) as mock_upsert,
    ):
        res = await quick_upsert_library_entry(
            session,
            current_test_user.id,
            LibraryQuickUpsertRequest(kind="movie", tmdb_id=550, status="plan_to_watch"),
        )
        assert res.media_id == mid
        assert mock_upsert.await_count == 1

    with pytest.raises(ValueError, match="requires media_id or tmdb_id"):
        await quick_upsert_library_entry(
            session,
            current_test_user.id,
            LibraryQuickUpsertRequest(kind="movie", status="plan_to_watch"),
        )

    with patch(
        "app.tracking.router.quick_upsert_library_entry",
        new_callable=AsyncMock,
        side_effect=ValueError("bad id"),
    ):
        resp = await client.post(
            "/api/v1/library/quick",
            json={"kind": "movie", "status": "plan_to_watch"},
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.asyncio
async def test_bulk_library_action_and_router(
    client: httpx.AsyncClient,
    current_test_user: User,
) -> None:
    mid1, mid2 = uuid.uuid4(), uuid.uuid4()
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_FakeResult(rowcount=2))
    session.flush = AsyncMock()

    del_res = await bulk_library_action(
        session,
        current_test_user.id,
        LibraryBulkActionRequest(media_ids=[mid1, mid2, mid1], action="delete"),
    )
    assert del_res.updated == 2

    with pytest.raises(ValueError, match="status is required"):
        await bulk_library_action(
            session,
            current_test_user.id,
            LibraryBulkActionRequest(media_ids=[mid1], action="set_status"),
        )

    with patch(
        "app.tracking.library.upsert_library_entry",
        new_callable=AsyncMock,
        side_effect=[None, TrackingNotFoundError("not found")],
    ):
        status_res = await bulk_library_action(
            session,
            current_test_user.id,
            LibraryBulkActionRequest(
                media_ids=[mid1, mid2],
                action="set_status",
                status="completed",
            ),
        )
        assert status_res.updated == 1
        assert status_res.failed == 1
        assert len(status_res.errors) == 1

    with patch(
        "app.tracking.router.bulk_library_action",
        new_callable=AsyncMock,
        return_value=BulkActionResponse(updated=2, failed=0, errors=[]),
    ):
        api_res = await client.post(
            "/api/v1/library/bulk",
            json={
                "media_ids": [str(mid1), str(mid2)],
                "action": "set_status",
                "status": "completed",
            },
        )
        assert api_res.status_code == status.HTTP_200_OK
        assert api_res.json()["updated"] == 2


@pytest.mark.asyncio
async def test_bulk_remove_list_items_and_router(
    client: httpx.AsyncClient,
    current_test_user: User,
) -> None:
    list_id = uuid.uuid4()
    mid = uuid.uuid4()
    user_list = List(
        id=list_id,
        user_id=current_test_user.id,
        name="Watchlist",
        kind="custom",
    )

    session = AsyncMock()
    session.execute = AsyncMock(
        side_effect=[
            _FakeResult([user_list]),
            _FakeResult(rowcount=1),
        ]
    )
    session.flush = AsyncMock()

    res = await bulk_remove_list_items(session, current_test_user.id, list_id, [mid])
    assert res.updated == 1

    with patch(
        "app.tracking.router.bulk_remove_list_items",
        new_callable=AsyncMock,
        return_value=BulkActionResponse(updated=1),
    ):
        api_res = await client.post(
            f"/api/v1/lists/{list_id}/items/bulk-remove",
            json={"media_ids": [str(mid)]},
        )
        assert api_res.status_code == status.HTTP_200_OK
        assert api_res.json()["updated"] == 1


@pytest.mark.asyncio
async def test_user_data_export_json_and_csv(
    client: httpx.AsyncClient,
    current_test_user: User,
) -> None:
    mid = uuid.uuid4()
    now = datetime.now(UTC)
    entry = LibraryEntry(
        id=uuid.uuid4(),
        user_id=current_test_user.id,
        media_id=mid,
        status="completed",
        is_followed=True,
        notes="Great movie",
        status_updated_at=now,
        created_at=now,
        updated_at=now,
    )
    rating = Rating(
        id=uuid.uuid4(),
        user_id=current_test_user.id,
        media_id=mid,
        season_number=None,
        episode_number=None,
        rating=9,
        created_at=now,
        updated_at=now,
    )
    watch = WatchEvent(
        id=uuid.uuid4(),
        user_id=current_test_user.id,
        media_id=mid,
        season_number=None,
        episode_number=None,
        watched_at=now,
        play_index=1,
        source="app",
        created_at=now,
    )
    lst = List(
        id=uuid.uuid4(),
        user_id=current_test_user.id,
        name="Favourites",
        kind="favourites",
        created_at=now,
        updated_at=now,
    )
    list_item = ListItem(
        list_id=lst.id,
        media_id=mid,
        position=1,
        added_at=now,
    )
    hydrated_row = _sample_entry_response(
        current_test_user.id,
        mid,
        title="Inception",
        entry_status="completed",
    )

    session = AsyncMock()
    session.execute = AsyncMock(
        side_effect=[
            _FakeResult([entry]),
            _FakeResult([rating]),
            _FakeResult([watch]),
            _FakeResult([lst]),
            _FakeResult([list_item]),
        ]
    )
    with (
        patch(
            "app.tracking.export.hydrate_library_entries",
            new_callable=AsyncMock,
            return_value=[hydrated_row],
        ),
        patch(
            "app.tracking.export.fetch_media_metadata_map",
            new_callable=AsyncMock,
            return_value={mid: {"kind": "movie", "title": "Inception"}},
        ),
    ):
        exported = await export_user_data(session, current_test_user.id)
        assert len(exported["library"]) == 1
        assert exported["ratings"][0]["rating"] == 9
        assert exported["watch_events"][0]["title"] == "Inception"
        assert exported["lists"][0]["items"][0]["position"] == 1

    session_csv = AsyncMock()
    session_csv.execute = AsyncMock(return_value=_FakeResult([entry]))
    with patch(
        "app.tracking.export.hydrate_library_entries",
        new_callable=AsyncMock,
        return_value=[hydrated_row],
    ):
        csv_text = await export_user_library_csv(session_csv, current_test_user.id)
        parsed = list(csv.reader(io.StringIO(csv_text)))
        assert parsed[0][0:2] == ["kind", "title"]
        assert parsed[1][0:2] == ["movie", "Inception"]

    with (
        patch(
            "app.tracking.router.export_user_data",
            new_callable=AsyncMock,
            return_value={"exported_at": now.isoformat(), "library": []},
        ),
        patch(
            "app.tracking.router.export_user_library_csv",
            new_callable=AsyncMock,
            return_value="kind,title\nmovie,Inception\n",
        ),
    ):
        json_res = await client.get("/api/v1/me/export", params={"format": "json"})
        assert json_res.status_code == status.HTTP_200_OK
        assert "monidio-media-export-" in json_res.headers["content-disposition"]
        assert json.loads(json_res.text)["library"] == []

        csv_res = await client.get("/api/v1/me/export", params={"format": "csv"})
        assert csv_res.status_code == status.HTTP_200_OK
        assert "monidio-media-library-" in csv_res.headers["content-disposition"]
        assert "movie,Inception" in csv_res.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/api/v1/library", {"q": "\x00"}),
        ("/api/v1/anime/99999999999999", {}),
        ("/api/v1/calendar", {"date": "9999-12-31"}),
    ],
)
async def test_unstorable_values_are_rejected_without_server_error(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_user: User,
    path: str,
    params: dict[str, str],
) -> None:
    response = await async_client.get(path, params=params, headers=user_headers)
    assert response.status_code in (400, 422), response.text
