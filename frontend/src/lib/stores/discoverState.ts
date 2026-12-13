import { browser } from '$app/environment';

// Clear sessionStorage caches on hard browser refresh so F5 always fetches fresh data
if (browser) {
  try {
    const navEntries = performance.getEntriesByType?.('navigation') as
      | PerformanceNavigationTiming[]
      | undefined;
    if (navEntries?.[0]?.type === 'reload') {
      for (const s of ['movie', 'tv', 'anime']) {
        sessionStorage.removeItem(`discover_state_${s}`);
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
  hiddenStatuses: string[];
  sortBy: string;
  sortDir: 'asc' | 'desc';
  items: any[];
  cursor: string | null;
  libraryStatus?: string;
  hideUnreleased?: boolean;
  appliedQueryParams?: Record<string, any> | null;
}

const memoryStore: Record<string, DiscoverState> = {};

export function getDiscoverStateWithoutClearing(sectionKey: string): DiscoverState | null {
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
  return getDiscoverStateWithoutClearing(sectionKey);
}

export function syncMediaStatusInDiscoverState(opts: {
  mediaId?: string | null;
  tmdbId?: number | null;
  anilistId?: number | null;
  status?: string | null;
  imdbRating?: number | null;
  tmdbRating?: number | null;
}): void {
  const sections = ['movie', 'tv', 'anime'];
  for (const sec of sections) {
    const state = getDiscoverStateWithoutClearing(sec);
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
          status:
            opts.status !== undefined && item.media_id && 'status' in item && !('airingStatus' in item)
              ? opts.status
              : item.status,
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

export function clearOtherSections(currentSectionKey: string): void {
  const allSections = ['movie', 'tv', 'anime'];
  for (const s of allSections) {
    if (s !== currentSectionKey) {
      clearDiscoverState(s);
    }
  }
}
