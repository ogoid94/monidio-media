"""Random Pick from the whole library, on real Postgres (R141)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.boardgames.models import BoardGame
from app.catalog.models import Media
from app.screen.models import Movie

pytestmark = pytest.mark.docker


async def test_random_pick(
    async_client: httpx.AsyncClient,
    db_session: AsyncSession,
    user_headers: dict[str, str],
    second_user_headers: dict[str, str],
) -> None:
    async def pick(headers: dict[str, str] = user_headers, **params: Any) -> dict[str, Any] | None:
        res = await async_client.get("/api/v1/library/random", headers=headers, params=params)
        assert res.status_code == 200
        data: dict[str, Any] | None = res.json()
        return data

    owned, wished = (
        Media(kind="boardgame", title="Ark Nova", bgg_id=1),
        Media(kind="boardgame", title="Wingspan", bgg_id=2),
    )
    movie = Media(kind="movie", title="Dune", tmdb_id=3)
    db_session.add_all([owned, wished, movie])
    await db_session.flush()
    db_session.add_all(
        BoardGame(media_id=m.id, bgg_id=m.bgg_id, title=m.title) for m in (owned, wished)
    )
    db_session.add(Movie(media_id=movie.id, tmdb_id=3, title="Dune"))
    await db_session.commit()
    for body in (
        {"media_id": str(owned.id), "ownership": "owned", "status": "watching"},
        {"media_id": str(wished.id), "ownership": "wishlist"},
        {"media_id": str(movie.id), "status": "plan_to_watch"},
    ):
        res = await async_client.put("/api/v1/library", headers=user_headers, json=body)
        assert res.status_code == 200, res.text

    # The last pick is left out, so two titles take turns; the wishlist never comes up
    first = await pick()
    assert first is not None
    second = await pick(exclude=first["media_id"])
    assert second is not None
    assert {first["title"], second["title"]} == {"Ark Nova", "Dune"}

    async def title(**params: Any) -> str | None:
        chosen = await pick(**params)
        return chosen["title"] if chosen else None

    assert await title(kind="boardgame") == "Ark Nova"
    # The only match comes again
    assert await title(kind="boardgame", exclude=str(owned.id)) == "Ark Nova"
    assert await title(ownership="wishlist") == "Wingspan"
    assert await title(status="plan_to_watch") == "Dune"
    assert await title(q="wing") is None
    assert await pick(second_user_headers) is None
