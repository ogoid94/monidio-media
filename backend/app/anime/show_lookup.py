"""Match episodes of TMDB and TVDB shows with AniList episodes, using AniBridge (I-10, SY-6)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.models import AnimeEntry
from app.catalog.anibridge import (
    AniBridgeMapping,
    edges_with_anilist,
    edges_with_titles,
    map_episode_across_ranges,
    parse_scope,
)

#: Bounds open-ended mappings; no show has more episodes in one season
MAX_EPISODES = 5000

type ShowProvider = Literal["tmdb_show", "tvdb_show"]
type ShowSeason = tuple[int, int]
type ShowEpisode = tuple[int, int, int]


class NoAnimeMatchError(LookupError):
    """There is no exact match. The message says why and ends up in the import report."""


@dataclass(frozen=True, slots=True)
class AnimeMatch:
    """An AniList entry, or one of its episodes."""

    media_id: uuid.UUID
    title: str
    episode_number: int | None = None


@dataclass(slots=True)
class AnimeShowLookup:
    """The mapped episodes of some shows, in the numbering of TMDB or TVDB."""

    #: AniList ID -> (media ID, title)
    entries: dict[int, tuple[uuid.UUID, str]] = field(default_factory=dict)
    #: AniList entries in each season
    seasons: dict[ShowSeason, set[int]] = field(default_factory=lambda: defaultdict(set))
    #: AniList (entry, episode) pairs of each episode
    episodes: dict[ShowEpisode, set[tuple[int, int]]] = field(
        default_factory=lambda: defaultdict(set)
    )
    #: Episodes that are stored as several AniList episodes on purpose
    combined: set[ShowEpisode] = field(default_factory=set)
    #: Last episode of (show, season, AniList entry, AniList episode)
    last_parts: dict[tuple[int, int, int, int], int] = field(default_factory=dict)

    def _match(self, anilist_id: int, episode: int | None = None) -> AnimeMatch:
        if anilist_id not in self.entries:
            raise NoAnimeMatchError(f"AniList entry {anilist_id} is not in the anime catalogue")
        media_id, title = self.entries[anilist_id]
        return AnimeMatch(media_id, title, episode)

    def find_episode(self, show_id: int, season: int, episode: int) -> list[AnimeMatch]:
        """Return the AniList episodes of an episode.

        Empty for the first parts of an AniList episode that the show splits: it was only seen
        once its last part was.
        """
        key = (show_id, season, episode)
        targets = sorted(self.episodes.get(key, ()))
        if not targets:
            raise NoAnimeMatchError("No matching AniList episode")
        is_one_entry = len({anilist_id for anilist_id, _ in targets}) == 1
        if len(targets) > 1 and not (is_one_entry and key in self.combined):
            raise NoAnimeMatchError("Matches several AniList episodes")
        return [
            self._match(anilist_id, number)
            for anilist_id, number in targets
            if self.last_parts[(show_id, season, anilist_id, number)] == episode
        ]

    def find_season(self, show_id: int, season: int) -> AnimeMatch:
        """Return the AniList entry of a season, if there is exactly one."""
        return self._single(self.seasons.get((show_id, season), set()))

    def _regular_seasons(self, show_id: int) -> dict[int, set[int]]:
        return {
            season: anilist_ids
            for (seen_id, season), anilist_ids in self.seasons.items()
            if seen_id == show_id and season > 0
        }

    def find_show(self, show_id: int) -> AnimeMatch:
        """Return the AniList entry of a show, if its regular seasons are exactly one."""
        return self._single(set().union(*self._regular_seasons(show_id).values()))

    def _single(self, anilist_ids: set[int]) -> AnimeMatch:
        if not anilist_ids:
            raise NoAnimeMatchError("No matching AniList entry")
        if len(anilist_ids) > 1:
            raise NoAnimeMatchError(f"Split into {len(anilist_ids)} entries on AniList")
        return self._match(next(iter(anilist_ids)))

    def find_first_entry(self, show_id: int) -> AnimeMatch:
        """Return the AniList entry a show starts with."""
        seasons = self._regular_seasons(show_id)
        if not seasons:
            raise NoAnimeMatchError("No matching AniList entry")
        first = min(seasons)
        if len(seasons[first]) == 1:
            return self.find_season(show_id, first)
        matches = self.find_episode(show_id, first, 1)
        if not matches:
            raise NoAnimeMatchError("No matching AniList entry")
        return AnimeMatch(matches[0].media_id, matches[0].title)

    def positions(self) -> dict[tuple[int, int], list[ShowEpisode]]:
        """Return the show episodes of each AniList (entry, episode), without unclear ones."""
        found: dict[tuple[int, int], list[ShowEpisode]] = defaultdict(list)
        for position, targets in sorted(self.episodes.items()):
            if len({anilist_id for anilist_id, _ in targets}) == 1:
                for target in targets:
                    found[target].append(position)
        return found


async def _load_entries(
    session: AsyncSession, anilist_ids: Collection[int]
) -> list[tuple[int, uuid.UUID, str, int | None]]:
    """Return (AniList ID, media ID, title, number of episodes)."""
    if not anilist_ids:
        return []
    rows = await session.execute(
        select(
            AnimeEntry.anilist_id,
            AnimeEntry.media_id,
            func.coalesce(
                AnimeEntry.title_english, AnimeEntry.title_romaji, AnimeEntry.title_native
            ),
            AnimeEntry.episodes,
        ).where(AnimeEntry.anilist_id.in_(anilist_ids))
    )
    return [(row[0], row[1], row[2] or f"Anime #{row[0]}", row[3]) for row in rows]


async def load_anime_show_lookup(
    session: AsyncSession,
    show_ids: Collection[int],
    last_episodes: Mapping[ShowSeason, int],
    *,
    provider: ShowProvider = "tmdb_show",
) -> AnimeShowLookup:
    """Load the AniBridge mappings of these shows.

    `last_episodes` is the highest episode number of interest per season. Mappings without an
    end ("13-") are followed up to there.
    """
    lookup = AnimeShowLookup()
    if not show_ids:
        return lookup
    edges = (
        await session.scalars(
            select(AniBridgeMapping).where(edges_with_titles(provider, show_ids))
        )
    ).all()
    anilist_ids = {
        edge.source_id if edge.source_provider == "anilist" else edge.target_id for edge in edges
    }
    if not anilist_ids:
        return lookup
    totals: dict[int, int | None] = {}
    for anilist_id, media_id, title, episodes in await _load_entries(session, anilist_ids):
        lookup.entries[anilist_id] = (media_id, title)
        totals[anilist_id] = episodes or None

    for edge in edges:
        _add_edge(lookup, edge, totals, last_episodes)
    return lookup


def _is_open_ended(edge: AniBridgeMapping) -> bool:
    segments: list[dict[str, Any]] = edge.target_segments
    return edge.source_end is None or any(segment.get("end") is None for segment in segments)


def _add_edge(
    lookup: AnimeShowLookup,
    edge: AniBridgeMapping,
    totals: Mapping[int, int | None],
    last_episodes: Mapping[ShowSeason, int],
) -> None:
    from_anilist = edge.source_provider == "anilist"
    if from_anilist:
        anilist_id, show_id, scope = edge.source_id, edge.target_id, edge.target_scope
    else:
        anilist_id, show_id, scope = edge.target_id, edge.source_id, edge.source_scope
    season = parse_scope(scope)
    if season is None:
        return
    lookup.seasons[(show_id, season)].add(anilist_id)
    has_ratio = edge.ratio is not None and abs(edge.ratio) > 1
    if has_ratio and _is_open_ended(edge):
        return  # which side is split can't be told without both lengths

    total = totals.get(anilist_id)
    last = min(last_episodes.get((show_id, season), 1), MAX_EPISODES)
    pairs, _ = map_episode_across_ranges(
        source_start=edge.source_start,
        source_end=edge.source_end,
        target_segments=edge.target_segments,
        ratio=edge.ratio,
        source_max_ep=total if from_anilist else last,
        target_max_ep=None if from_anilist else total,
        fallback_open_length=last,
    )
    per_episode: dict[int, int] = defaultdict(int)
    for source, target in pairs:
        number, number_in_show = (source, target) if from_anilist else (target, source)
        if total is not None and number > total:
            continue
        per_episode[number_in_show] += 1
        lookup.episodes[(show_id, season, number_in_show)].add((anilist_id, number))
        part_key = (show_id, season, anilist_id, number)
        lookup.last_parts[part_key] = max(lookup.last_parts.get(part_key, 0), number_in_show)
    if has_ratio:
        lookup.combined.update(
            (show_id, season, number_in_show)
            for number_in_show, count in per_episode.items()
            if count > 1
        )


async def load_anime_movie_lookup(
    session: AsyncSession, tmdb_ids: Collection[int]
) -> dict[int, list[AnimeMatch]]:
    """Return the AniList episodes behind these TMDB movies (usually episode 1 of one entry).

    Movies that several entries claim are left out.
    """
    if not tmdb_ids:
        return {}
    edges = await session.scalars(
        select(AniBridgeMapping).where(edges_with_titles("tmdb_movie", tmdb_ids))
    )
    episodes: dict[int, set[tuple[int, int]]] = defaultdict(set)
    for edge in edges:
        from_anilist = edge.source_provider == "anilist"
        pairs, _ = map_episode_across_ranges(
            source_start=edge.source_start,
            source_end=edge.source_end,
            target_segments=edge.target_segments,
            ratio=edge.ratio,
        )
        tmdb_id, anilist_id = (
            (edge.target_id, edge.source_id) if from_anilist else (edge.source_id, edge.target_id)
        )
        episodes[tmdb_id].update(
            (anilist_id, source if from_anilist else target) for source, target in pairs
        )
    entries = {
        anilist_id: (media_id, title)
        for anilist_id, media_id, title, _ in await _load_entries(
            session, {anilist_id for found in episodes.values() for anilist_id, _ in found}
        )
    }
    return {
        tmdb_id: [AnimeMatch(*entries[anilist_id], number) for anilist_id, number in sorted(found)]
        for tmdb_id, found in episodes.items()
        if len({anilist_id for anilist_id, _ in found}) == 1
        and next(iter(found))[0] in entries
    }


async def find_tvdb_shows(session: AsyncSession, tmdb_ids: Collection[int]) -> dict[int, int]:
    """Return the TVDB show of these TMDB anime shows: the one with the most shared entries."""
    if not tmdb_ids:
        return {}
    rows = await session.execute(
        sa.text(
            """
            WITH edges AS (
                SELECT source_id AS anilist_id, target_provider AS provider,
                       target_id AS show_id, target_scope AS scope
                FROM anibridge_mappings WHERE source_provider = 'anilist'
                UNION
                SELECT target_id, source_provider, source_id, source_scope
                FROM anibridge_mappings WHERE target_provider = 'anilist'
            )
            SELECT DISTINCT ON (tmdb.show_id) tmdb.show_id, tvdb.show_id
            FROM edges tmdb
            JOIN edges tvdb ON tvdb.anilist_id = tmdb.anilist_id
                AND tvdb.provider = 'tvdb_show' AND tvdb.scope <> 's0'
            WHERE tmdb.provider = 'tmdb_show' AND tmdb.scope <> 's0'
                AND tmdb.show_id = ANY(:tmdb_ids)
            GROUP BY tmdb.show_id, tvdb.show_id
            ORDER BY tmdb.show_id, count(DISTINCT tmdb.anilist_id) DESC, tvdb.show_id
            """
        ),
        {"tmdb_ids": list(tmdb_ids)},
    )
    return {tmdb_id: tvdb_id for tmdb_id, tvdb_id in rows}


async def find_tmdb_titles(
    session: AsyncSession,
    anilist_ids: Collection[int],
    provider: Literal["tmdb_show", "tmdb_movie"],
) -> dict[int, list[int]]:
    """Return the TMDB shows or movies of these AniList entries."""
    if not anilist_ids:
        return {}
    edges = await session.scalars(
        select(AniBridgeMapping).where(edges_with_anilist(provider, anilist_ids))
    )
    found: dict[int, set[int]] = defaultdict(set)
    for edge in edges:
        if edge.source_provider == "anilist":
            found[edge.source_id].add(edge.target_id)
        else:
            found[edge.target_id].add(edge.source_id)
    return {anilist_id: sorted(tmdb_ids) for anilist_id, tmdb_ids in found.items()}
