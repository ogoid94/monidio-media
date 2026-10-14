"""Streamed, memory-bounded TSV parsers for IMDb non-commercial dataset files."""

from __future__ import annotations

import gzip
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TextIO

MOVIE_TITLE_TYPES = frozenset({"movie", "tvMovie", "short", "tvSpecial"})
TV_TITLE_TYPES = frozenset({"tvSeries", "tvMiniSeries"})
ALLOWED_TITLE_TYPES = MOVIE_TITLE_TYPES | TV_TITLE_TYPES


@dataclass(slots=True)
class ImdbTitleRow:
    """Cleaned row for imdb_titles."""

    tconst: str
    section: str
    title_type: str
    primary_title: str
    original_title: str | None
    start_year: int | None
    end_year: int | None
    runtime_min: int | None
    genres: list[str]
    is_adult: bool
    rating: Decimal
    votes: int


@dataclass(slots=True)
class ImdbEpisodeRow:
    """Cleaned row for imdb_episodes."""

    tconst: str
    parent_tconst: str
    season: int
    episode: int


def _open_tsv(path: Path) -> TextIO:
    """Open either a .gz compressed or plain text TSV file for streaming."""
    if path.suffix == ".gz":
        return gzip.open(path, mode="rt", encoding="utf-8", errors="replace")
    return path.open(mode="r", encoding="utf-8", errors="replace")


def parse_nullable_int(val: str) -> int | None:
    """Parse an integer from TSV or return None on '\\N' or non-numeric strings."""
    if not val or val == r"\N":
        return None
    try:
        return int(val)
    except ValueError:
        return None


def parse_ratings_map(
    ratings_path: Path,
    *,
    min_votes: int = 100,
) -> dict[str, tuple[Decimal, int]]:
    """Stream title.ratings.tsv(.gz) and return {tconst: (rating, votes)} for votes >= min_votes."""
    kept: dict[str, tuple[Decimal, int]] = {}
    with _open_tsv(ratings_path) as fh:
        header = fh.readline()
        if not header:
            return kept
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) < 3:
                continue
            tconst, rating_str, votes_str = parts[0], parts[1], parts[2]
            if not tconst or not tconst.startswith("tt"):
                continue
            votes = parse_nullable_int(votes_str)
            if votes is None or votes < min_votes:
                continue
            try:
                rating = Decimal(rating_str)
            except InvalidOperation:
                continue
            kept[tconst] = (rating, votes)
    return kept


def iter_basics_batches(
    basics_path: Path,
    ratings_map: dict[str, tuple[Decimal, int]],
    *,
    batch_size: int = 5000,
) -> Iterator[list[ImdbTitleRow]]:
    """Stream title.basics.tsv(.gz) and yield batches of valid titles present in ratings_map."""
    batch: list[ImdbTitleRow] = []
    with _open_tsv(basics_path) as fh:
        header = fh.readline()
        if not header:
            return
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) < 9:
                continue
            tconst = parts[0]
            rating_votes = ratings_map.get(tconst)
            if rating_votes is None:
                continue

            title_type = parts[1]
            if title_type not in ALLOWED_TITLE_TYPES:
                continue

            section = "tv" if title_type in TV_TITLE_TYPES else "movie"
            primary_title = parts[2] if parts[2] != r"\N" else ""
            if not primary_title:
                continue
            original_title = parts[3] if parts[3] and parts[3] != r"\N" else None
            is_adult = parts[4] == "1"
            start_year = parse_nullable_int(parts[5])
            end_year = parse_nullable_int(parts[6])
            runtime_min = parse_nullable_int(parts[7])

            genres_raw = parts[8]
            if genres_raw and genres_raw != r"\N":
                genres = [g.strip() for g in genres_raw.split(",") if g.strip()][:3]
            else:
                genres = []

            rating, votes = rating_votes
            batch.append(
                ImdbTitleRow(
                    tconst=tconst,
                    section=section,
                    title_type=title_type,
                    primary_title=primary_title,
                    original_title=original_title,
                    start_year=start_year,
                    end_year=end_year,
                    runtime_min=runtime_min,
                    genres=genres,
                    is_adult=is_adult,
                    rating=rating,
                    votes=votes,
                )
            )
            if len(batch) >= batch_size:
                yield batch
                batch = []
    if batch:
        yield batch


def iter_episode_batches(
    episodes_path: Path,
    ratings_map: dict[str, tuple[Decimal, int]],
    *,
    batch_size: int = 5000,
) -> Iterator[list[ImdbEpisodeRow]]:
    """Stream title.episode.tsv(.gz) and yield episodes in ratings_map with numeric season/ep."""
    batch: list[ImdbEpisodeRow] = []
    with _open_tsv(episodes_path) as fh:
        header = fh.readline()
        if not header:
            return
        for line in fh:
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) < 4:
                continue
            tconst, parent_tconst, season_str, ep_str = (
                parts[0],
                parts[1],
                parts[2],
                parts[3],
            )
            if tconst not in ratings_map:
                continue
            if not parent_tconst or parent_tconst == r"\N":
                continue
            season = parse_nullable_int(season_str)
            episode = parse_nullable_int(ep_str)
            if season is None or episode is None or season < 0 or episode < 0:
                continue

            batch.append(
                ImdbEpisodeRow(
                    tconst=tconst,
                    parent_tconst=parent_tconst,
                    season=season,
                    episode=episode,
                )
            )
            if len(batch) >= batch_size:
                yield batch
                batch = []
    if batch:
        yield batch
