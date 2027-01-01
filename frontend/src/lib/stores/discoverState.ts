import { browser } from '$app/environment';
import type { TitleCardItem } from '$lib/api';
import type { TitleKind } from '$lib/utils/media';

/** The page with the list of each section. */
const LIST_PAGES = { movie: '/movies', tv: '/tv', anime: '/anime' };

// Refreshing a list in the browser fetches fresh data. Refreshing another page, such as that of a
// title, keeps the list to go back to.
if (browser) {
  try {
    const navEntries = performance.getEntriesByType?.('navigation') as
      | PerformanceNavigationTiming[]
      | undefined;
    if (navEntries?.[0]?.type === 'reload') {
      // Not the current address: this may run later, on the page opened after the refreshed one
      const refreshed = new URL(navEntries[0].name).pathname;
      for (const [section, path] of Object.entries(LIST_PAGES)) {
        if (refreshed === path) sessionStorage.removeItem(`discover_state_${section}`);
      }
    }
  } catch {
    // Ignore navigation timing errors
  }
}

export interface DiscoverState {
  mode: string;
  query: string;
  selectedGenres: string[];
  excludedGenres?: string[];
  selectedLanguages?: string[];
  excludedLanguages?: string[];
  yearFrom: number | null;
  yearTo: number | null;
  runtimeMin: number | null;
  runtimeMax: number | null;
  minRating: number | null;
  minVotes: number | null;
  minImdbRating?: number | null;
  minImdbVotes?: number | null;
  ratingSource?: 'imdb' | 'tmdb';
  animeScoreSource?: 'anilist' | 'mal';
  season?: string;
  format?: string;
  airingStatus?: string;
  studio?: string;
  hiddenStatuses: string[];
  sortBy: string;
  sortDir: 'asc' | 'desc';
  items: any[];
  cursor: string | null;
  hideUnreleased?: boolean;
  appliedQueryParams?: Record<string, any> | null;
}

const memoryStore: Record<string, DiscoverState> = {};

/** Last results of the books, board games and video games pages, to return to after a detail page. */
export interface TitleResults {
  /** The filters these results belong to. */
  key: string;
  items: TitleCardItem[];
  cursor: string | null;
}
export const titleResults: Partial<Record<TitleKind, TitleResults>> = {};


function readDiscoverState(sectionKey: string): DiscoverState | null {
  if (memoryStore[sectionKey]) {
    return memoryStore[sectionKey];
  }
  if (browser) {
    try {
      const stored = sessionStorage.getItem(`discover_state_${sectionKey}`);
      if (stored) {
        const parsed = JSON.parse(stored);
        memoryStore[sectionKey] = parsed;
        return parsed;
      }
    } catch {
      // Ignore sessionStorage errors
    }
  }
  return null;
}

export function getDiscoverState(sectionKey: string): DiscoverState | null {
  clearOtherSections(sectionKey);
  return readDiscoverState(sectionKey);
}

export function syncMediaStatusInDiscoverState(opts: {
  mediaId?: string | null;
  tmdbId?: number | null;
  anilistId?: number | null;
  /** With kind: a book, board game or video game. */
  externalId?: string | null;
  kind?: string;
  status?: string | null;
  imdbRating?: number | null;
  tmdbRating?: number | null;
}): void {
  const results = titleResults[opts.kind as TitleKind];
  if (results && opts.externalId) {
    results.items = results.items.map((item) =>
      item.external_id === opts.externalId ? { ...item, library_status: opts.status } : item
    );
    return;
  }

  const sections = ['movie', 'tv', 'anime'];
  for (const sec of sections) {
    const state = readDiscoverState(sec);
    if (!state) continue;

    const matchAndUpdate = (item: any) => {
      if (!item) return item;
      const matchesMedia = opts.mediaId && item.media_id === opts.mediaId;
      const matchesTmdb = opts.tmdbId != null && item.tmdb_id === opts.tmdbId;
      const matchesAnilist = opts.anilistId != null && item.anilist_id === opts.anilistId;
      if (matchesMedia || matchesTmdb || matchesAnilist) {
        const nextStatus = opts.status !== undefined ? opts.status : item.library_status;
        return {
          ...item,
          media_id: opts.mediaId ?? item.media_id,
          library_status: nextStatus,
          in_library: opts.status !== undefined ? opts.status !== null : item.in_library,
          imdb_rating:
            opts.imdbRating !== undefined && opts.imdbRating !== null
              ? opts.imdbRating
              : item.imdb_rating,
          tmdb_vote_average:
            opts.tmdbRating !== undefined && opts.tmdbRating !== null
              ? opts.tmdbRating
              : item.tmdb_vote_average
        };
      }
      return item;
    };

    const filterHidden = (list: any[]) =>
      list.map(matchAndUpdate).filter(
        (it) =>
          !(
            opts.status &&
            state.hiddenStatuses?.includes(opts.status) &&
            ((opts.mediaId && it.media_id === opts.mediaId) ||
              (opts.tmdbId != null && it.tmdb_id === opts.tmdbId) ||
              (opts.anilistId != null && it.anilist_id === opts.anilistId))
          )
      );

    if (Array.isArray(state.items)) state.items = filterHidden(state.items);

    saveDiscoverState(sec, state);
  }
}

export function saveDiscoverState(sectionKey: string, state: DiscoverState): void {
  memoryStore[sectionKey] = state;
  if (browser) {
    try {
      sessionStorage.setItem(`discover_state_${sectionKey}`, JSON.stringify(state));
    } catch {
      // Ignore quota errors
    }
  }
}

export function clearDiscoverState(sectionKey: string): void {
  delete memoryStore[sectionKey];
  if (browser) {
    try {
      sessionStorage.removeItem(`discover_state_${sectionKey}`);
    } catch {
      // Ignore
    }
  }
}

/** Forget all cached lists, after a change that affects many titles. */
export function clearAllResults(): void {
  for (const section of ['movie', 'tv', 'anime']) clearDiscoverState(section);
  for (const kind of Object.keys(titleResults) as TitleKind[]) delete titleResults[kind];
}

export function clearOtherSections(currentSectionKey: string): void {
  const allSections = ['movie', 'tv', 'anime'];
  for (const s of allSections) {
    if (s !== currentSectionKey) {
      clearDiscoverState(s);
    }
  }
}
