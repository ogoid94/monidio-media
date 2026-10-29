"""IMDb ratings and episodes lookup and local matching fallback routines."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.screen.models import (
    ImdbEpisode,
    ImdbRating,
    ImdbTitle,
)

logger = logging.getLogger(__name__)


def parse_year(date_str: str | None) -> int | None:
    """Extract 4-digit release year from ISO date string."""
    if not date_str or len(date_str) < 4:
        return None
    try:
        return int(date_str[:4])
    except ValueError:
        return None


async def get_imdb_ratings_by_tconsts(
    session: AsyncSession,
    tconsts: list[str],
) -> dict[str, tuple[float, int]]:
    """Batch-fetch (rating, votes) from imdb_ratings for a list of tconsts."""
    clean_ids = list({tc for tc in tconsts if tc})
    if not clean_ids:
        return {}
    stmt = select(ImdbRating).where(ImdbRating.tconst.in_(clean_ids))
    res = await session.execute(stmt)
    rows = res.scalars().all()
    return {
        row.tconst: (float(row.rating), int(row.votes))
        for row in rows
        if row.tconst in clean_ids
    }


async def match_imdb_ratings_by_title_and_year(
    session: AsyncSession,
    kind: Literal["movie", "tv"],
    items: Sequence[Mapping[str, Any]],
) -> dict[int, tuple[str, float, int]]:
    """Fast local SQL fallback matching uncached TMDB items against imdb_titles by (title, year).

    Uses ix_imdb_titles_section_start_year without making any external TMDB HTTP requests.
    Returns {tmdb_id: (tconst, rating, votes)}.
    """
    if not items:
        return {}

    candidates: list[tuple[int, set[str], int]] = []
    years: set[int] = set()
    all_titles: set[str] = set()

    for item in items:
        cid = item.get("id")
        if not isinstance(cid, int) or cid <= 0:
            continue
        date_str = item.get("release_date") if kind == "movie" else item.get("first_air_date")
        yr = parse_year(date_str if isinstance(date_str, str) else None)
        if yr is None:
            continue

        item_titles: set[str] = set()
        for k in ("title", "name", "original_title", "original_name"):
            val = item.get(k)
            if isinstance(val, str) and val.strip():
                item_titles.add(val.strip().lower())
        if not item_titles:
            continue

        candidates.append((cid, item_titles, yr))
        years.add(yr)
        all_titles.update(item_titles)

    if not candidates or not years or not all_titles:
        return {}

    try:
        stmt = (
            select(
                ImdbTitle.tconst,
                ImdbTitle.primary_title,
                ImdbTitle.original_title,
                ImdbTitle.start_year,
                ImdbTitle.rating,
                ImdbTitle.votes,
            )
            .where(
                ImdbTitle.section == kind,
                ImdbTitle.start_year.in_(list(years)),
                sa.or_(
                    sa.func.lower(ImdbTitle.primary_title).in_(list(all_titles)),
                    sa.func.lower(ImdbTitle.original_title).in_(list(all_titles)),
                ),
            )
            .order_by(ImdbTitle.votes.desc())
        )
        rows = (await session.execute(stmt)).all()
    except Exception as exc:
        logger.debug("Local imdb_titles fallback query failed: %s", exc)
        return {}

    # Index rows by (year, lower_title) keeping highest-voted match first
    by_year_and_title: dict[tuple[int, str], tuple[str, float, int]] = {}
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) < 6:
            continue
        tconst, p_title, o_title, s_year, rating, votes = row
        if not tconst or s_year is None or rating is None or votes is None:
            continue
        entry = (str(tconst), float(rating), int(votes))
        yr_int = int(s_year)
        if isinstance(p_title, str) and p_title.strip():
            key_p = (yr_int, p_title.strip().lower())
            if key_p not in by_year_and_title:
                by_year_and_title[key_p] = entry
        if isinstance(o_title, str) and o_title.strip():
            key_o = (yr_int, o_title.strip().lower())
            if key_o not in by_year_and_title:
                by_year_and_title[key_o] = entry

    matched: dict[int, tuple[str, float, int]] = {}
    for cid, item_titles, yr in candidates:
        best: tuple[str, float, int] | None = None
        for t_lower in item_titles:
            cand = by_year_and_title.get((yr, t_lower))
            if cand is not None and (best is None or cand[2] > best[2]):
                best = cand
        if best is not None:
            matched[cid] = best

    return matched


async def get_episode_imdb_ratings(
    session: AsyncSession,
    parent_tconst: str | None,
    season_number: int,
) -> dict[int, tuple[str, float, int]]:
    """Return {episode_number: (tconst, rating, votes)} for a show's season."""
    if not parent_tconst:
        return {}

    stmt = (
        select(ImdbEpisode, ImdbRating)
        .join(ImdbRating, ImdbEpisode.tconst == ImdbRating.tconst)
        .where(
            ImdbEpisode.parent_tconst == parent_tconst,
            ImdbEpisode.season == season_number,
        )
    )
    res = await session.execute(stmt)
    rows = res.all()
    out: dict[int, tuple[str, float, int]] = {}
    for ep_row, rating_row in rows:
        out[int(ep_row.episode)] = (
            ep_row.tconst,
            float(rating_row.rating),
            int(rating_row.votes),
        )
    return out


# Aliases for backwards compatibility
_match_imdb_ratings_by_title_and_year = match_imdb_ratings_by_title_and_year
_parse_year = parse_year
