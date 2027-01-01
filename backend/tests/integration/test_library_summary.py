"""Titles per status with their latest covers, on real Postgres (R131)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.catalog.models import Media

pytestmark = pytest.mark.docker


async def test_library_summary(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    second_user_headers: dict[str, str],
    sample_catalog_media: dict[str, Media],
) -> None:
    async def summary(headers: dict[str, str], **params: Any) -> dict[str, dict[str, Any]]:
        res = await async_client.get("/api/v1/library/summary", headers=headers, params=params)
        assert res.status_code == 200
        return {row["status"]: row for row in res.json()}

    for kind, status in (("movie", "completed"), ("tv", "watching"), ("anime", "watching")):
        res = await async_client.put(
            "/api/v1/library",
            headers=user_headers,
            json={"media_id": str(sample_catalog_media[kind].id), "status": status},
        )
        assert res.status_code == 200

    every = await summary(user_headers)
    counts = {status: row["count"] for status, row in every.items()}
    assert counts == {"watching": 2, "completed": 1, "plan_to_watch": 0, "dropped": 0}
    assert every["dropped"]["covers"] == []

    # The covers are those of the first titles in the list, the ones changed last
    page = await async_client.get(
        "/api/v1/library", headers=user_headers, params={"status": "watching"}
    )
    assert every["watching"]["covers"] == [
        {"kind": item["kind"], "poster_path": item["poster_path"]}
        for item in page.json()["items"]
        if item["poster_path"]
    ]

    movies = await summary(user_headers, kind="movie")
    assert movies["completed"]["count"] == 1
    assert movies["watching"]["count"] == 0

    other = await summary(second_user_headers)
    assert all(row["count"] == 0 for row in other.values())

    bad = await async_client.get(
        "/api/v1/library/summary", headers=user_headers, params={"kind": "song"}
    )
    assert bad.status_code == 422
