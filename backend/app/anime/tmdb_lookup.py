"""Find the AniList episodes behind TMDB show episodes with AniBridge (AN-SEG-4, I-10)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.models import AnimeEntry
from app.catalog.anibridge import AniBridgeMapping, map_episode_across_ranges, parse_scope

#: Bounds open-ended mappings; no show has more episodes in one season
MAX_EPISODES = 5000

type TmdbSeason = tuple[int, int]
type TmdbEpisode = tuple[int, int, int]


class NoAnimeMatchError(LookupError):
    """There is no exact match. The message says why and ends up in the import report."""


@dataclass(frozen=True, slots=True)
class AnimeMatch:
    """An AniList entry, or one of its episodes."""

    media_id: uuid.UUID
    title: str
    episode_number: int | None = None


@dataclass(slots=True)
class TmdbAnimeLookup:
    """The mapped episodes of some TMDB shows."""

    #: AniList ID -> (media ID, title)
    entries: dict[int, tuple[uuid.UUID, str]] = field(default_factory=dict)
    #: AniList entries in each TMDB season
    seasons: dict[TmdbSeason, set[int]] = field(default_factory=lambda: defaultdict(set))
    #: AniList (entry, episode) pairs of each TMDB episode
    episodes: dict[TmdbEpisode, set[tuple[int, int]]] = field(
        default_factory=lambda: defaultdict(set)
    )
    #: TMDB episodes that are stored as several AniList episodes on purpose
    combined: set[TmdbEpisode] = field(default_factory=set)
    #: Last TMDB episode of (show, season, AniList entry, AniList episode)
    last_parts: dict[tuple[int, int, int, int], int] = field(default_factory=dict)

    def _match(self, anilist_id: int, episode: int | None = None) -> AnimeMatch:
        if anilist_id not in self.entries:
            raise NoAnimeMatchError(f"AniList entry {anilist_id} is not in the anime catalogue")
        media_id, title = self.entries[anilist_id]
        return AnimeMatch(media_id, title, episode)

    def find_episode(self, tmdb_id: int, season: int, episode: int) -> list[AnimeMatch]:
        """Return the AniList episodes of a TMDB episode.

        Empty for the first parts of an AniList episode that TMDB splits: it was only seen
        once its last part was.
        """
        key = (tmdb_id, season, episode)
        targets = sorted(self.episodes.get(key, ()))
        if not targets:
            raise NoAnimeMatchError("No matching AniList episode")
        is_one_entry = len({anilist_id for anilist_id, _ in targets}) == 1
        if len(targets) > 1 and not (is_one_entry and key in self.combined):
            raise NoAnimeMatchError("Matches several AniList episodes")
        return [
            self._match(anilist_id, number)
            for anilist_id, number in targets
            if self.last_parts[(tmdb_id, season, anilist_id, number)] == episode
        ]

    def find_season(self, tmdb_id: int, season: int) -> AnimeMatch:
        """Return the AniList entry of a season, if there is exactly one."""
        return self._single(self.seasons.get((tmdb_id, season), set()))

    def _regular_seasons(self, tmdb_id: int) -> dict[int, set[int]]:
        return {
            season: anilist_ids
            for (show_id, season), anilist_ids in self.seasons.items()
            if show_id == tmdb_id and season > 0
        }

    def find_show(self, tmdb_id: int) -> AnimeMatch:
        """Return the AniList entry of a show, if its regular seasons are exactly one."""
        return self._single(set().union(*self._regular_seasons(tmdb_id).values()))

    def _single(self, anilist_ids: set[int]) -> AnimeMatch:
        if not anilist_ids:
            raise NoAnimeMatchError("No matching AniList entry")
        if len(anilist_ids) > 1:
            raise NoAnimeMatchError(f"Split into {len(anilist_ids)} entries on AniList")
        return self._match(next(iter(anilist_ids)))

    def find_first_entry(self, tmdb_id: int) -> AnimeMatch:
        """Return the AniList entry a show starts with."""
        seasons = self._regular_seasons(tmdb_id)
        if not seasons:
            raise NoAnimeMatchError("No matching AniList entry")
        first = min(seasons)
        if len(seasons[first]) == 1:
            return self.find_season(tmdb_id, first)
        matches = self.find_episode(tmdb_id, first, 1)
        if not matches:
            raise NoAnimeMatchError("No matching AniList entry")
        return AnimeMatch(matches[0].media_id, matches[0].title)


async def load_tmdb_anime_lookup(
    session: AsyncSession,
    tmdb_ids: Collection[int],
    last_episodes: Mapping[TmdbSeason, int],
) -> TmdbAnimeLookup:
    """Load the AniBridge mappings of these shows.

    `last_episodes` is the highest episode number of interest per season. Mappings without an
    end ("13-") are followed up to there.
    """
    lookup = TmdbAnimeLookup()
    if not tmdb_ids:
        return lookup
    edges = (
        await session.scalars(
            select(AniBridgeMapping).where(
                or_(
                    and_(
                        AniBridgeMapping.source_provider == "tmdb_show",
                        AniBridgeMapping.source_id.in_(tmdb_ids),
                    ),
                    and_(
                        AniBridgeMapping.target_provider == "tmdb_show",
                        AniBridgeMapping.target_id.in_(tmdb_ids),
                    ),
                )
            )
        )
    ).all()
    anilist_ids = {
        edge.source_id if edge.source_provider == "anilist" else edge.target_id for edge in edges
    }
    if not anilist_ids:
        return lookup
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
    totals: dict[int, int | None] = {}
    for anilist_id, media_id, title, episodes in rows:
        lookup.entries[anilist_id] = (media_id, title or f"Anime #{anilist_id}")
        totals[anilist_id] = episodes or None

    for edge in edges:
        _add_edge(lookup, edge, totals, last_episodes)
    return lookup


def _is_open_ended(edge: AniBridgeMapping) -> bool:
    segments: list[dict[str, Any]] = edge.target_segments
    return edge.source_end is None or any(segment.get("end") is None for segment in segments)


def _add_edge(
    lookup: TmdbAnimeLookup,
    edge: AniBridgeMapping,
    totals: Mapping[int, int | None],
    last_episodes: Mapping[TmdbSeason, int],
) -> None:
    from_anilist = edge.source_provider == "anilist"
    if from_anilist:
        anilist_id, tmdb_id, scope = edge.source_id, edge.target_id, edge.target_scope
    else:
        anilist_id, tmdb_id, scope = edge.target_id, edge.source_id, edge.source_scope
    season = parse_scope(scope)
    if season is None:
        return
    lookup.seasons[(tmdb_id, season)].add(anilist_id)
    has_ratio = edge.ratio is not None and abs(edge.ratio) > 1
    if has_ratio and _is_open_ended(edge):
        return  # which side is split can't be told without both lengths

    total = totals.get(anilist_id)
    last = min(last_episodes.get((tmdb_id, season), 1), MAX_EPISODES)
    pairs, _ = map_episode_across_ranges(
        source_start=edge.source_start,
        source_end=edge.source_end,
        target_segments=edge.target_segments,
        ratio=edge.ratio,
        source_max_ep=total if from_anilist else last,
        target_max_ep=None if from_anilist else total,
        fallback_open_length=last,
    )
    per_tmdb_episode: dict[int, int] = defaultdict(int)
    for source, target in pairs:
        number, tmdb_number = (source, target) if from_anilist else (target, source)
        if total is not None and number > total:
            continue
        per_tmdb_episode[tmdb_number] += 1
        lookup.episodes[(tmdb_id, season, tmdb_number)].add((anilist_id, number))
        part_key = (tmdb_id, season, anilist_id, number)
        lookup.last_parts[part_key] = max(lookup.last_parts.get(part_key, 0), tmdb_number)
    if has_ratio:
        lookup.combined.update(
            (tmdb_id, season, tmdb_number)
            for tmdb_number, count in per_tmdb_episode.items()
            if count > 1
        )
