"""Anime in a Trakt export: find the AniList entries and report what has no match (I-10)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.anime.service import (
    AnimeMatch,
    AnimeShowLookup,
    NoAnimeMatchError,
    load_anime_movie_lookup,
    load_anime_show_lookup,
)
from app.catalog.anibridge import AniBridgeMapping
from app.imports.schemas import ImportCounts, ImportDecisionEntry, ImportReport
from app.imports.titles import MediaKey, TitleRef, media_key
from app.imports.trakt import ParsedTraktExport, TraktRatingItem, TraktWatchItem

MAX_LISTED_ITEMS = 12

@dataclass(frozen=True, slots=True)
class Target:
    """The title and position an item of the export is saved on."""

    media_id: uuid.UUID
    title: str
    season_number: int | None = None
    episode_number: int | None = None


def to_target(match: AnimeMatch) -> Target:
    return Target(match.media_id, match.title, None, match.episode_number)


class TraktAnimeMatcher:
    """Turns TMDB positions of anime into AniList ones and collects what doesn't fit."""

    def __init__(
        self,
        lookup: AnimeShowLookup,
        movies: dict[int, list[AnimeMatch]],
        tmdb_ids: dict[MediaKey, int],
    ) -> None:
        self._lookup = lookup
        self._movies = movies
        self._tmdb_ids = tmdb_ids
        #: (title, TMDB ID, reason) -> items of the export
        self._left_out: dict[tuple[str, int | None, str], dict[str, None]] = {}

    @classmethod
    async def load(
        cls, session: AsyncSession, parsed: ParsedTraktExport, tmdb_ids: dict[MediaKey, int]
    ) -> TraktAnimeMatcher:
        """Load the mappings of the anime shows in the export."""
        last_episodes: dict[tuple[int, int], int] = {}

        def note(ref: TitleRef, positions: Iterable[tuple[int | None, int | None]]) -> None:
            tmdb_id = tmdb_ids.get(media_key(ref))
            if tmdb_id is None or ref.kind != "tv":
                return
            for season, episode in positions:
                if season is not None and episode is not None:
                    key = (tmdb_id, season)
                    last_episodes[key] = max(last_episodes.get(key, 1), episode)

        items: list[TraktWatchItem | TraktRatingItem] = [*parsed.watches, *parsed.ratings]
        for item in items:
            note(item.media, [(item.season_number, item.episode_number)])
        for summary in parsed.watched_summaries:
            note(summary.media, [(season, episode) for season, episode, _ in summary.episodes])
        shows = {tmdb_id for key, tmdb_id in tmdb_ids.items() if key[0] == "tv"}
        movies = {tmdb_id for key, tmdb_id in tmdb_ids.items() if key[0] == "movie"}
        return cls(
            await load_anime_show_lookup(session, shows, last_episodes),
            await load_anime_movie_lookup(session, movies),
            tmdb_ids,
        )

    def _movie(self, ref: TitleRef) -> list[AnimeMatch]:
        matches = self._movies.get(self._tmdb_ids[media_key(ref)])
        if not matches:
            raise NoAnimeMatchError("No matching AniList entry")
        return matches

    def _movie_entry(self, ref: TitleRef) -> Target:
        match = self._movie(ref)[0]
        return Target(match.media_id, match.title)

    def _leave_out(self, ref: TitleRef, item: str, reason: NoAnimeMatchError) -> None:
        key = (ref.title, self._tmdb_ids.get(media_key(ref)), str(reason))
        self._left_out.setdefault(key, {})[item] = None

    def watch(self, ref: TitleRef, season: int | None, episode: int | None) -> list[Target]:
        """Return the AniList episodes of a watched episode."""
        try:
            if ref.kind == "movie":
                matches = self._movie(ref)
            elif season is None or episode is None:
                raise NoAnimeMatchError("The export doesn't say which episodes were watched")
            else:
                tmdb_id = self._tmdb_ids[media_key(ref)]
                matches = self._lookup.find_episode(tmdb_id, season, episode)
        except NoAnimeMatchError as exc:
            self._leave_out(ref, "watched" if episode is None else f"S{season}E{episode}", exc)
            return []
        return [to_target(match) for match in matches]

    def rating(self, ref: TitleRef, season: int | None, episode: int | None) -> list[Target]:
        """Return what a rating of an episode, a season or a show belongs to."""
        label = "rating"
        try:
            if ref.kind == "movie":
                return [self._movie_entry(ref)]
            tmdb_id = self._tmdb_ids[media_key(ref)]
            if season is None:
                return [to_target(self._lookup.find_show(tmdb_id))]
            label = f"season {season} rating"
            if episode is None:
                return [to_target(self._lookup.find_season(tmdb_id, season))]
            label = f"S{season}E{episode} rating"
            return [to_target(m) for m in self._lookup.find_episode(tmdb_id, season, episode)]
        except NoAnimeMatchError as exc:
            self._leave_out(ref, label, exc)
            return []

    def listed(self, ref: TitleRef, where: str) -> list[Target]:
        """Return the entry a show starts with: watchlist and lists hold whole shows."""
        try:
            if ref.kind == "movie":
                return [self._movie_entry(ref)]
            return [to_target(self._lookup.find_first_entry(self._tmdb_ids[media_key(ref)]))]
        except NoAnimeMatchError as exc:
            self._leave_out(ref, where, exc)
            return []

    async def add_to_report(
        self, session: AsyncSession, counts: ImportCounts, report: ImportReport
    ) -> None:
        """List the anime that was left out, with a warning (AN-SEG-4)."""
        for (title, tmdb_id, reason), items in self._left_out.items():
            shown = ", ".join(list(items)[:MAX_LISTED_ITEMS])
            more = len(items) - MAX_LISTED_ITEMS
            report.anime_skipped.append(
                ImportDecisionEntry(
                    title=title,
                    external_id=tmdb_id,
                    field=shown + (f" and {more} more" if more > 0 else ""),
                    reason=reason,
                )
            )
            counts.anime_skipped += len(items)
            if title not in report.anime_skipped_titles:
                report.anime_skipped_titles.append(title)
        report.anime_skipped_count = counts.anime_skipped
        if not counts.anime_skipped:
            return
        titles = ", ".join(report.anime_skipped_titles[:10])
        mappings = await session.execute(select(AniBridgeMapping.id).limit(1))
        if mappings.first() is None:
            advice = (
                "The anime episode mappings are not loaded yet. Ask an admin to run the "
                "AniBridge sync, then upload the file again."
            )
        else:
            advice = "Add them by hand or import them with a MyAnimeList (MAL) export."
        report.warnings.append(
            f"{counts.anime_skipped} anime item(s) in your Trakt export have no exact match on "
            f"AniList and were not imported ({titles}). {advice}"
        )
