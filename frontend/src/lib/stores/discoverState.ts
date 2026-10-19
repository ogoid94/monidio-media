import { browser } from '$app/environment';

export interface DiscoverState {
  mode: string;
  query: string;
  selectedGenres: string[];
  yearFrom: number | null;
  yearTo: number | null;
  runtimeMin: number | null;
  runtimeMax: number | null;
  minRating: number | null;
  minVotes: number | null;
  hiddenStatuses: string[];
  sortBy: string;
  sortDir: 'asc' | 'desc';
  items: any[];
  cursor: string | null;
  totalLoaded?: number;
  discoverSource?: 'tmdb' | 'imdb';
  libraryStatus?: string;
  tmdbItems?: any[];
  imdbItems?: any[];
  hideUnreleased?: boolean;
}

const memoryStore: Record<string, DiscoverState> = {};

export function getDiscoverState(sectionKey: string): DiscoverState | null {
  clearOtherSections(sectionKey);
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
