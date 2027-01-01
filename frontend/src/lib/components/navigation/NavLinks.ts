import { KINDS, type MediaKind } from '$lib/utils/media';

export interface NavItem {
  path: string;
  label: string;
  /** Name in Icons.svelte. */
  icon: string;
  /** Name below the symbol in the narrow bar on computers, when the label is too long. */
  short?: string;
}

const SHORT: Partial<Record<MediaKind, string>> = { tv: 'TV', boardgame: 'Board', game: 'Games' };

/** Home and the sections the user has not hidden. */
export function catalogNavItems(visible: MediaKind[]): NavItem[] {
  return [
    { path: '/', label: 'Home', icon: 'home' },
    ...visible.map((kind) => ({
      path: KINDS[kind].path,
      label: KINDS[kind].section,
      icon: KINDS[kind].icon,
      short: SHORT[kind]
    }))
  ];
}

export const TRACKING_NAV_ITEMS: NavItem[] = [
  { path: '/continue-watching', label: 'Watching', icon: 'play' },
  { path: '/lists', label: 'Lists', icon: 'lists' },
  { path: '/library', label: 'Library', icon: 'library' },
  { path: '/history', label: 'History', icon: 'history' },
  { path: '/calendar', label: 'Calendar', icon: 'calendar' },
  { path: '/stats', label: 'Stats', icon: 'stats' }
];

export function isPathActive(path: string, currentPath: string): boolean {
  if (path === '/') return currentPath === '/';
  return currentPath === path || currentPath.startsWith(path + '/');
}
