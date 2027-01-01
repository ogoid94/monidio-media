import type { MediaKind } from './media';

/** The tabs of a section's page, also listed below the section in the side panel. */
export type SectionMode = 'discover' | 'trending' | 'for-you' | 'library';
export interface SectionTab {
  id: SectionMode;
  label: string;
}

const DISCOVER: SectionTab = { id: 'discover', label: 'Discover' };
const TRENDING: SectionTab = { id: 'trending', label: 'Trending' };
const FOR_YOU: SectionTab = { id: 'for-you', label: 'For You' };
const LIBRARY: SectionTab = { id: 'library', label: 'My Library' };

export const SECTION_TABS: Record<MediaKind, SectionTab[]> = {
  anime: [DISCOVER, TRENDING, FOR_YOU, LIBRARY],
  movie: [DISCOVER, TRENDING, FOR_YOU, LIBRARY],
  tv: [DISCOVER, TRENDING, FOR_YOU, LIBRARY],
  book: [{ id: 'discover', label: 'Search' }, LIBRARY],
  boardgame: [{ id: 'discover', label: 'Browse' }, LIBRARY],
  game: [DISCOVER, TRENDING, LIBRARY]
};

export function parseMode(value: string | null): SectionMode | null {
  return value === 'discover' || value === 'trending' || value === 'for-you' || value === 'library'
    ? value
    : null;
}
