"""Library, History and Calendar behaviour on real Postgres (T-5, T-6, C-1)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.catalog.models import Media
from app.screen.models import Episode, ImdbEpisode, ImdbRating
from app.tracking.models import ListItem, Rating, WatchEvent
from app.users.models import List, User

pytestmark = pytest.mark.docker


async def _watch(client: httpx.AsyncClient, headers: dict[str, str], **body: object) -> None:
    res = await client.post("/api/v1/watch-events", headers=headers, json=body)
    assert res.status_code == 201, res.text


async def test_bulk_remove_also_deletes_only_own_history(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    second_user_headers: dict[str, str],
    session_factory: async_sessionmaker[AsyncSession],
    sample_catalog_media: dict[str, Media],
) -> None:
    movie, show = str(sample_catalog_media["movie"].id), str(sample_catalog_media["tv"].id)
    for headers in (user_headers, second_user_headers):
        await _watch(async_client, headers, media_id=movie)
    await _watch(async_client, user_headers, media_id=show, season_number=1, episode_number=1)

    res = await async_client.post(
        "/api/v1/library/bulk",
        headers=user_headers,
        json={"media_ids": [movie], "action": "delete"},
    )
    assert res.json()["updated"] == 1
    async with session_factory() as session:
        left = (await session.execute(select(WatchEvent.user_id, WatchEvent.media_id))).all()
    assert sorted(str(mid) for _, mid in left) == sorted([movie, show])
    assert len({uid for uid, _ in left}) == 2


async def test_history_and_library_filters(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_catalog_media: dict[str, Media],
) -> None:
    movie, show = str(sample_catalog_media["movie"].id), str(sample_catalog_media["tv"].id)
    await _watch(async_client, user_headers, media_id=movie)
    await _watch(async_client, user_headers, media_id=show, season_number=1, episode_number=1)

    async def ids(path: str, **params: object) -> list[str]:
        res = await async_client.get(f"/api/v1/{path}", headers=user_headers, params=params)
        assert res.status_code == 200, res.text
        return [i["media_id"] for i in res.json()["items"]]

    title = (await async_client.get("/api/v1/watch-events", headers=user_headers)).json()
    movie_title = next(i["title"] for i in title["items"] if i["media_id"] == movie)
    assert await ids("watch-events", kind="tv") == [show]
    assert await ids("watch-events", q=movie_title[1:].upper()) == [movie]
    assert await ids("watch-events", kind="tv", q=movie_title) == []
    assert await ids("library", q=movie_title, sort_by="title") == [movie]

    await async_client.put(
        "/api/v1/ratings", headers=user_headers, json={"media_id": movie, "rating": 8}
    )
    assert await ids("library", unrated=True) == [show]


async def test_calendar_flags_watched_episodes(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    session_factory: async_sessionmaker[AsyncSession],
    sample_catalog_media: dict[str, Media],
) -> None:
    show = sample_catalog_media["tv"]
    today = datetime.now(UTC).date()
    async with session_factory() as session:
        for number in (11, 12):
            session.add(
                Episode(
                    show_media_id=show.id,
                    season_number=1,
                    episode_number=number,
                    air_date=today - timedelta(days=1),
                )
            )
        await session.commit()
    await _watch(async_client, user_headers, media_id=str(show.id), season_number=1,
                 episode_number=11)

    res = await async_client.get(
        "/api/v1/calendar",
        headers=user_headers,
        params={"start_date": str(today - timedelta(days=2)), "end_date": str(today)},
    )
    flags = {
        i["episode_number"]: i["is_watched"]
        for i in res.json()["items"]
        if i["media_id"] == str(show.id)
    }
    assert flags[11] is True
    assert flags[12] is False


async def test_completed_movie_logs_one_watch(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_catalog_media: dict[str, Media],
) -> None:
    movie = str(sample_catalog_media["movie"].id)

    async def watches() -> int:
        res = await async_client.get("/api/v1/watch-events", headers=user_headers)
        return len(res.json()["items"])

    async def set_status(status: str) -> None:
        body = {"media_id": movie, "status": status}
        res = await async_client.put("/api/v1/library", headers=user_headers, json=body)
        assert res.json()["status"] == status

    await set_status("plan_to_watch")
    assert await watches() == 0
    await set_status("completed")
    await set_status("completed")
    assert await watches() == 1


@pytest.mark.parametrize("bulk", [False, True])
async def test_watching_dropped_show_resumes_it(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_catalog_media: dict[str, Media],
    bulk: bool,
) -> None:
    show = str(sample_catalog_media["tv"].id)
    first = {"media_id": show, "season_number": 1, "episode_number": 1}
    second = {**first, "episode_number": 2}
    await _watch(async_client, user_headers, **first)

    async def put(**body: object) -> dict[str, object]:
        res = await async_client.put(
            "/api/v1/library", headers=user_headers, json={"media_id": show, **body}
        )
        return dict(res.json())

    await put(status="dropped", is_followed=False)
    # A rating does not resume it
    await async_client.put(
        "/api/v1/ratings", headers=user_headers, json={"media_id": show, "rating": 3}
    )
    assert (await put(notes="x"))["status"] == "dropped"

    if bulk:
        res = await async_client.post(
            "/api/v1/watch-events/bulk", headers=user_headers, json={"items": [first]}
        )
        assert res.status_code == 201
    else:
        await _watch(async_client, user_headers, **first)
    entry = await put(notes="y")
    assert (entry["status"], entry["is_followed"]) == ("watching", False)

    # Removing a watch does not resume it
    await put(status="dropped")
    await _watch(async_client, user_headers, **second)
    await put(status="dropped")
    res = await async_client.post(
        "/api/v1/watch-events/unwatch", headers=user_headers, json=second
    )
    assert res.json()["removed"] >= 1
    assert (await put(notes="z"))["status"] == "dropped"


async def test_reordering_keeps_every_loaded_title(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_user: User,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        lst = List(user_id=sample_user.id, name="Long", kind="custom")
        media = [Media(kind="movie", tmdb_id=n, title=f"M{n}") for n in range(1, 151)]
        session.add_all([lst, *media])
        await session.flush()
        session.add_all(
            # Imported lists can have gaps
            ListItem(list_id=lst.id, media_id=m.id, position=n * 3) for n, m in enumerate(media, 1)
        )
        await session.commit()
    ids = [str(m.id) for m in media]
    url = f"/api/v1/lists/{lst.id}"
    for loaded in (150, 100):
        ids[0], ids[1] = ids[1], ids[0]
        page = (
            await async_client.put(
                f"{url}/order", headers=user_headers, json={"media_ids": ids[:loaded]}
            )
        ).json()
        assert [item["media_id"] for item in page["items"]] == ids[:loaded]
        assert (page["next_cursor"] is None) == (loaded == 150)
    rest = await async_client.get(
        f"{url}/items", headers=user_headers, params={"limit": 100, "cursor": page["next_cursor"]}
    )
    assert [item["media_id"] for item in rest.json()["items"]] == ids[100:]


async def test_rating_of_an_episode_that_imdb_lists_twice_counts_once(
    async_client: httpx.AsyncClient,
    user_headers: dict[str, str],
    sample_user: User,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        show = Media(kind="tv", tmdb_id=77, imdb_id="tt77", title="Show")
        session.add(show)
        for tconst, rating, votes in (("tt78", 5, 10), ("tt79", 9, 1000)):
            session.add(ImdbRating(tconst=tconst, rating=rating, votes=votes))
            session.add(ImdbEpisode(tconst=tconst, parent_tconst="tt77", season=1, episode=1))
        await session.flush()
        session.add(
            Rating(
                user_id=sample_user.id, media_id=show.id, season_number=1, episode_number=1,
                rating=8, rated_at=datetime.now(UTC),
            )
        )
        await session.commit()
    ratings = (await async_client.get("/api/v1/stats", headers=user_headers)).json()["ratings"]
    assert ratings["total_ratings"] == 1
    imdb = next(p for p in ratings["provider_comparisons"] if p["provider"] == "imdb")
    assert (imdb["shared_count"], imdb["provider_average"]) == (1, 9.0)
