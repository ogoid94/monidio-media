"""Tests for Stats & Yearly Recap (PRD §9, DATA_MODEL §7)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.models import AnimeEntry, MalStat
from app.catalog.service import get_or_create
from app.screen.models import Episode, ImdbEpisode, ImdbRating, Movie, Show
from app.stats.aggregators import compute_screen_time_period, group_days
from app.stats.service import get_user_stats
from app.tracking.models import LibraryEntry, Rating, WatchEvent
from app.users.service import get_or_create_user


async def _seed_user_stats_fixture(session: AsyncSession) -> tuple[str, str]:
    """Seed User A with movie, TV, and anime watch events, ratings, and metadata."""
    suffix = uuid.uuid4().hex[:6]
    rand_offset = (int(suffix, 16) % 500000) + 1000

    email_a = f"stats_a_{suffix}@example.com"
    email_b = f"stats_b_{suffix}@example.com"
    user_a = await get_or_create_user(session, email=email_a)
    user_b = await get_or_create_user(session, email=email_b)

    movie_tmdb_id = rand_offset + 101
    tv_tmdb_id = rand_offset + 202
    anime_anilist_id = rand_offset + 303
    anime_mal_id = rand_offset + 3030
    movie_imdb_id = f"tt{movie_tmdb_id:07d}"
    tv_imdb_id = f"tt{tv_tmdb_id:07d}"
    ep_imdb_id = f"tt{tv_tmdb_id + 50:07d}"
    dropped_tmdb_id = rand_offset + 404

    # 1. Movie (runtime 120m, IMDb 8.5, TMDB 8.0) watched twice (rewatch counts!)
    movie_media = await get_or_create(
        session,
        kind="movie",
        tmdb_id=movie_tmdb_id,
        imdb_id=movie_imdb_id,
        title="Inception Test",
        release_year=2010,
    )
    session.add(
        ImdbRating(tconst=movie_imdb_id, rating=Decimal("8.5"), votes=50000)
    )
    session.add(
        Movie(
            media_id=movie_media.id,
            tmdb_id=movie_tmdb_id,
            imdb_id=movie_imdb_id,
            title="Inception Test",
            release_date=date(2010, 7, 16),
            runtime=120,
            genres=["Sci-Fi", "Action"],
            countries=["US", "GB"],
            vote_average=Decimal("8.00"),
            vote_count=10000,
            credits={
                "cast": [{"name": "Leonardo DiCaprio", "profile_path": "/leo.jpg"}],
                "crew": [
                    {
                        "name": "Christopher Nolan",
                        "job": "Director",
                        "profile_path": "/nolan.jpg",
                    }
                ],
            },
        )
    )
    await session.flush()

    # 2. TV Show: Episode 1 has explicit runtime (50m); Episode 2 has NULL runtime
    # (must fallback to show average runtime = 50m per DATA_MODEL §7)
    tv_media = await get_or_create(
        session,
        kind="tv",
        tmdb_id=tv_tmdb_id,
        imdb_id=tv_imdb_id,
        title="Severance Test",
        release_year=2022,
    )
    session.add(
        ImdbRating(tconst=tv_imdb_id, rating=Decimal("8.7"), votes=40000)
    )
    session.add(
        ImdbRating(tconst=ep_imdb_id, rating=Decimal("9.2"), votes=5000)
    )
    session.add(
        ImdbEpisode(
            tconst=ep_imdb_id,
            parent_tconst=tv_imdb_id,
            season=1,
            episode=1,
        )
    )
    session.add(
        Show(
            media_id=tv_media.id,
            tmdb_id=tv_tmdb_id,
            imdb_id=tv_imdb_id,
            name="Severance Test",
            origin_country=["US"],
            first_air_date=date(2022, 2, 18),
            networks=["Apple TV+"],
            genres=["Drama", "Sci-Fi"],
            vote_average=Decimal("8.40"),
            vote_count=3000,
            credits={
                "cast": [{"name": "Adam Scott", "profile_path": "/adam.jpg"}],
                "directors": [{"name": "Ben Stiller", "profile_path": "/ben.jpg"}],
            },
        )
    )
    await session.flush()
    session.add_all(
        [
            Episode(
                show_media_id=tv_media.id,
                season_number=1,
                episode_number=1,
                name="Good News About Hell",
                runtime=50,
                vote_average=Decimal("8.60"),
            ),
            Episode(
                show_media_id=tv_media.id,
                season_number=1,
                episode_number=2,
                name="Half Loop",
                runtime=None,  # Tests fallback to show average (50 min)
                vote_average=Decimal("8.20"),
            ),
        ]
    )
    await session.flush()

    # 3. Anime entry (duration_min 24m, AniList 90 -> 9.0, MAL 9.10)
    anime_media = await get_or_create(
        session,
        kind="anime",
        anilist_id=anime_anilist_id,
        mal_id=anime_mal_id,
        title="Frieren Test",
        release_year=2023,
    )
    session.add(
        MalStat(
            mal_id=anime_mal_id,
            score=Decimal("9.10"),
            members=800000,
            mal_url=f"https://myanimelist.net/anime/{anime_mal_id}",
        )
    )
    session.add(
        AnimeEntry(
            media_id=anime_media.id,
            anilist_id=anime_anilist_id,
            mal_id=anime_mal_id,
            anilist_url=f"https://anilist.co/anime/{anime_anilist_id}",
            title_english="Frieren Test",
            season_year=2023,
            episodes=28,
            duration_min=24,
            genres=["Fantasy", "Adventure"],
            studios=["Madhouse"],
            country_of_origin="JP",
            anilist_average_score=90,
            anilist_popularity=250000,
        )
    )
    await session.flush()

    # 4. Library entries (2 completed, 1 watching, plus 1 dropped movie for drop rate)
    dropped_movie = await get_or_create(
        session,
        kind="movie",
        tmdb_id=dropped_tmdb_id,
        title="Dropped Film",
        release_year=2015,
    )
    session.add_all(
        [
            LibraryEntry(user_id=user_a.id, media_id=movie_media.id, status="completed"),
            LibraryEntry(user_id=user_a.id, media_id=tv_media.id, status="watching"),
            LibraryEntry(user_id=user_a.id, media_id=anime_media.id, status="completed"),
            LibraryEntry(user_id=user_a.id, media_id=dropped_movie.id, status="dropped"),
        ]
    )

    # 5. Watch events:
    # - Inception: watched 2025-10-15 and rewatched 2026-10-19
    # - Severance S1E1: watched 2026-10-18
    # - Severance S1E2: watched 2026-10-20
    # - Frieren: standalone anime watched 2026-10-20
    session.add_all(
        [
            WatchEvent(
                user_id=user_a.id,
                media_id=movie_media.id,
                watched_at=datetime(2025, 10, 15, 20, 0, tzinfo=UTC),
                play_index=1,
            ),
            WatchEvent(
                user_id=user_a.id,
                media_id=movie_media.id,
                watched_at=datetime(2026, 10, 19, 21, 0, tzinfo=UTC),
                play_index=2,
            ),
            WatchEvent(
                user_id=user_a.id,
                media_id=tv_media.id,
                season_number=1,
                episode_number=1,
                watched_at=datetime(2026, 10, 18, 20, 0, tzinfo=UTC),
                play_index=1,
            ),
            WatchEvent(
                user_id=user_a.id,
                media_id=tv_media.id,
                season_number=1,
                episode_number=2,
                watched_at=datetime(2026, 10, 20, 20, 0, tzinfo=UTC),
                play_index=1,
            ),
            WatchEvent(
                user_id=user_a.id,
                media_id=anime_media.id,
                watched_at=datetime(2026, 10, 20, 21, 30, tzinfo=UTC),
                play_index=1,
            ),
        ]
    )

    # 6. Ratings:
    # - Inception: user=9 (TMDB 8.0, IMDb 8.5)
    # - Severance Show: user=8 (TMDB 8.4, IMDb 8.7)
    # - Severance S1E1: user=10 (TMDB 8.6, IMDb 9.2)
    # - Frieren: user=10 (AniList 9.0, MAL 9.1)
    session.add_all(
        [
            Rating(
                user_id=user_a.id,
                media_id=movie_media.id,
                rating=9,
                rated_at=datetime(2025, 10, 15, 22, 0, tzinfo=UTC),
            ),
            Rating(
                user_id=user_a.id,
                media_id=tv_media.id,
                rating=8,
                rated_at=datetime(2026, 10, 18, 21, 0, tzinfo=UTC),
            ),
            Rating(
                user_id=user_a.id,
                media_id=tv_media.id,
                season_number=1,
                episode_number=1,
                rating=10,
                rated_at=datetime(2026, 10, 19, 21, 0, tzinfo=UTC),
            ),
            Rating(
                user_id=user_a.id,
                media_id=anime_media.id,
                rating=10,
                rated_at=datetime(2026, 10, 20, 22, 0, tzinfo=UTC),
            ),
        ]
    )

    await session.commit()
    return user_a.email, user_b.email


@pytest.mark.asyncio
async def test_stats_watch_time_breakdowns_and_comparisons(
    db_session: AsyncSession,
) -> None:
    """Verify watch time rules (incl. rewatches & TV avg fallback), comparisons, and streaks."""
    email_a, _ = await _seed_user_stats_fixture(db_session)
    user_a = await get_or_create_user(db_session, email=email_a)

    res = await get_user_stats(
        db_session,
        user_a.id,
        now_utc=datetime(2026, 10, 20, 22, 0, tzinfo=UTC),
    )

    # Movie: 2 plays * 120 = 240m; TV: 50m + 50m (fallback) = 100m; Anime: 24m -> Total = 364m
    assert res.watch_time.total_minutes == 364
    assert res.watch_time.total_events == 5

    sec_map = {s.section: s for s in res.watch_time.per_section}
    assert sec_map["movie"].minutes == 240
    assert sec_map["movie"].event_count == 2
    assert sec_map["tv"].minutes == 100
    assert sec_map["tv"].event_count == 2
    assert sec_map["anime"].minutes == 24
    assert sec_map["anime"].event_count == 1

    # Breakdowns
    genre_map = {g.label: g for g in res.breakdowns.genres}
    assert genre_map["Sci-Fi"].minutes == 340  # 240m movie + 100m TV
    assert genre_map["Fantasy"].minutes == 24
    assert res.breakdowns.studios[0].label == "Madhouse"
    assert res.breakdowns.networks[0].label == "Apple TV+"
    decade_labels = {d.label for d in res.breakdowns.decades}
    assert {"2010s", "2020s"}.issubset(decade_labels)
    country_labels = {c.label for c in res.breakdowns.countries}
    assert {"US", "GB", "JP"}.issubset(country_labels)

    # Ratings & Provider comparisons (MAL, AniList, TMDB, IMDb)
    assert res.ratings.total_ratings == 4
    assert res.ratings.overall_average == 9.25
    prov_map = {p.provider: p for p in res.ratings.provider_comparisons}
    assert prov_map["mal"].shared_count == 1
    assert prov_map["mal"].user_average == 10.0
    assert prov_map["mal"].provider_average == 9.1
    assert prov_map["anilist"].shared_count == 1
    assert prov_map["anilist"].provider_average == 9.0
    assert prov_map["tmdb"].shared_count == 3  # Movie + Show + S1E1
    assert prov_map["imdb"].shared_count == 3  # Movie + Show + S1E1

    # Completion & Drop Rates (2 completed, 1 watching, 1 dropped -> 50% completed, 25% dropped)
    all_comp = next(c for c in res.completion if c.scope == "all")
    assert all_comp.total == 4
    assert all_comp.completion_rate == 50.0
    assert all_comp.drop_rate == 25.0

    # Streaks (Oct 18, 19, 20 in 2026 -> 3-day current & longest streak)
    assert res.streaks.current_streak_days == 3
    assert res.streaks.longest_streak_days == 3
    assert res.streaks.total_active_days == 4

    # People (Actors & Directors)
    actor_names = {a.name for a in res.people.actors}
    director_names = {d.name for d in res.people.directors}
    assert {"Leonardo DiCaprio", "Adam Scott"}.issubset(actor_names)
    assert {"Christopher Nolan", "Ben Stiller"}.issubset(director_names)

    # Yearly Recap for 2026 vs 2025
    assert res.recap.year == 2026
    assert res.recap.total_minutes == 244  # 120m movie + 100m TV + 24m anime in 2026
    assert 2025 in res.recap.available_years

    recap_2025 = await get_user_stats(
        db_session,
        user_a.id,
        recap_year=2025,
        now_utc=datetime(2026, 10, 20, 22, 0, tzinfo=UTC),
    )
    assert recap_2025.recap.year == 2025
    assert recap_2025.recap.total_minutes == 120
    assert recap_2025.recap.movies_watched == 1

    # Activity summary (All Time vs This Month in Oct 2026)
    assert res.activity_summary.all_time.movies == 1
    assert res.activity_summary.all_time.shows == 1
    assert res.activity_summary.all_time.anime == 1
    assert res.activity_summary.all_time.episodes == 3
    assert res.activity_summary.all_time.plays == 5
    assert res.activity_summary.all_time.minutes == 364
    assert res.activity_summary.all_time.ratings == 4

    assert res.activity_summary.this_month.movies == 1
    assert res.activity_summary.this_month.shows == 1
    assert res.activity_summary.this_month.anime == 1
    assert res.activity_summary.this_month.episodes == 3
    assert res.activity_summary.this_month.plays == 4
    assert res.activity_summary.this_month.minutes == 244
    assert res.activity_summary.this_month.ratings == 3

    # Screen Time (Last 7 Days & Last 30 Days)
    # Note: user timezone defaults to Europe/Zurich (UTC+2 in Oct -> hours 22/23 local)
    st_7 = res.screen_time.last_7_days
    assert st_7.days == 7
    assert len(st_7.daily_breakdown) == 7
    assert len(st_7.hourly_breakdown) == 24
    assert st_7.total_minutes == 244
    assert st_7.previous_total_minutes == 0
    assert st_7.total_change_pct is None
    assert st_7.peak_hour_start is not None
    assert st_7.peak_hour_end == (st_7.peak_hour_start + 3) % 24
    assert st_7.waking_hours_pct == round((244 / (7 * 16 * 60)) * 100.0, 1)

    st_30 = res.screen_time.last_30_days
    assert st_30.days == 30
    assert len(st_30.daily_breakdown) == 30
    assert st_30.total_minutes == 244


@pytest.mark.asyncio
async def test_stats_endpoint_and_user_isolation(
    async_client: httpx.AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Ensure User B sees zero data from User A on GET /api/v1/stats."""
    email_a, email_b = await _seed_user_stats_fixture(db_session)

    resp_a = await async_client.get(
        "/api/v1/stats",
        headers={"X-Dev-Auth-Email": email_a},
    )
    assert resp_a.status_code == 200
    data_a = resp_a.json()
    assert data_a["watch_time"]["total_minutes"] == 364
    assert data_a["ratings"]["total_ratings"] == 4

    resp_b = await async_client.get(
        "/api/v1/stats",
        headers={"X-Dev-Auth-Email": email_b},
    )
    assert resp_b.status_code == 200
    data_b = resp_b.json()
    assert data_b["watch_time"]["total_minutes"] == 0
    assert data_b["watch_time"]["total_events"] == 0
    assert data_b["ratings"]["total_ratings"] == 0
    assert data_b["people"]["actors"] == []
    assert data_b["activity_summary"]["all_time"]["plays"] == 0
    assert data_b["screen_time"]["last_7_days"]["total_minutes"] == 0
    assert data_b["screen_time"]["last_7_days"]["peak_hour_start"] is None
    assert data_b["screen_time"]["last_7_days"]["total_change_pct"] is None
    assert data_b["screen_time"]["last_7_days"]["waking_hours_pct"] == 0.0


def test_compute_screen_time_period_deltas_and_peak_wrap() -> None:
    """Verify previous-period percentage deltas and circular 24h peak window calculation."""
    today = date(2026, 12, 13)
    daily_activity = {
        date(2026, 12, 5): {"movie": 100, "tv": 0, "anime": 0, "events": 1},  # previous 7d window
        date(2026, 12, 12): {"movie": 90, "tv": 0, "anime": 0, "events": 2},  # current 7d window
        date(2026, 12, 13): {"movie": 60, "tv": 0, "anime": 0, "events": 1},  # current 7d window
    }
    dated_events = [
        (date(2026, 12, 12), 23, 60),
        (date(2026, 12, 12), 0, 30),
        (date(2026, 12, 13), 1, 60),
    ]
    res = compute_screen_time_period(daily_activity, dated_events, today, days=7)
    assert res.total_minutes == 150
    assert res.previous_total_minutes == 100
    assert res.total_change_pct == 50.0
    assert res.daily_average_minutes == round(150 / 7, 1)
    assert res.previous_daily_average_minutes == round(100 / 7, 1)
    assert res.daily_average_change_pct == 49.7
    assert res.peak_hour_start == 23
    assert res.peak_hour_end == 2
    assert res.waking_hours_pct == round((150 / (7 * 16 * 60)) * 100.0, 1)


def test_group_days_keeps_empty_periods_up_to_today() -> None:
    days = {
        date(2026, 9, 30): {"movie": 90, "tv": 0, "anime": 0, "events": 1},
        date(2026, 11, 2): {"movie": 0, "tv": 40, "anime": 0, "events": 1},
    }
    months = group_days(days, lambda d: f"{d:%Y-%m}", date(2026, 12, 24))

    assert list(months) == ["2026-09", "2026-10", "2026-11", "2026-12"]
    assert months["2026-10"]["events"] == 0
    assert months["2026-11"]["tv"] == 40
