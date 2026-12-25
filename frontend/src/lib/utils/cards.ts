import type { AnimeCardItem, LibraryEntryResponse, ScreenCardItem, TitleCardItem } from '$lib/api';
import { historyCount, isTitleKind } from './media';

/** MediaCard props for an anime catalog item. */
export function animeCard(item: AnimeCardItem & { reason?: string | null }) {
  return {
    kind: 'anime' as const,
    mediaId: item.media_id,
    anilistId: item.anilist_id,
    title: item.display_title,
    releaseYear: item.season_year ?? null,
    posterPath: item.cover_image ?? null,
    malScore: item.mal_score ?? null,
    anilistScore: item.anilist_average_score ?? null,
    status: item.library_status ?? null,
    isAdult: item.is_adult ?? false,
    airingStatus: item.status ?? null,
    reason: item.reason ?? null
  };
}

type ScreenItem = Pick<
  ScreenCardItem,
  | 'tmdb_id'
  | 'imdb_id'
  | 'title'
  | 'release_year'
  | 'release_date'
  | 'is_unreleased'
  | 'poster_path'
  | 'tmdb_vote_average'
  | 'imdb_rating'
  | 'library_status'
> & { reason?: string | null };

/** MediaCard props for a movie or TV item. */
export function screenCard(item: ScreenItem, kind: 'movie' | 'tv') {
  return {
    kind,
    tmdbId: item.tmdb_id,
    tconst: item.imdb_id ?? null,
    title: item.title,
    releaseYear: item.release_year ?? null,
    releaseDate: item.release_date ?? null,
    isUnreleasedOverride: item.is_unreleased ?? null,
    posterPath: item.poster_path ?? null,
    tmdbRating: item.tmdb_vote_average ?? null,
    imdbRating: item.imdb_rating ?? null,
    status: item.library_status ?? null,
    reason: item.reason ?? null
  };
}

/** MediaCard props for a book, board game or video game. */
export function titleCard(item: TitleCardItem) {
  return {
    kind: item.kind,
    externalId: item.external_id,
    title: item.title,
    subtitle: item.subtitle ?? null,
    tags: item.tags ?? [],
    details: item.details ?? null,
    releaseYear: item.release_year ?? null,
    releaseDate: item.release_date ?? null,
    isUnreleasedOverride: item.is_unreleased ?? false,
    posterPath: item.poster_path ?? null,
    score: item.score ?? null,
    votes: item.votes ?? null,
    status: item.library_status ?? null
  };
}

/** Hours played or number of reads and plays, for titles without episodes. */
export function titleProgress(entry: LibraryEntryResponse): string | null {
  if (!isTitleKind(entry.kind)) return null;
  if (entry.hours_played) return `${entry.hours_played} h`;
  return entry.play_count ? historyCount(entry.kind, entry.play_count) : null;
}
