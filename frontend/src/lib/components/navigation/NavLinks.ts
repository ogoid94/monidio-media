import { KINDS, type MediaKind } from '$lib/utils/media';

export interface NavItem {
  path: string;
  label: string;
  /** Name in Icons.svelte. */
  icon: string;
}

/** Home and the sections the user has not hidden. */
export function catalogNavItems(visible: MediaKind[]): NavItem[] {
  return [
    { path: '/', label: 'Home', icon: 'home' },
    ...visible.map((kind) => ({
      path: KINDS[kind].path,
      label: KINDS[kind].section,
      icon: KINDS[kind].icon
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

export const ADMIN_NAV_ITEM: NavItem = { path: '/admin', label: 'Admin', icon: 'admin' };

export const FOOTER_NAV_ITEMS: NavItem[] = [
  { path: '/settings', label: 'Settings', icon: 'settings' },
  { path: '/about', label: 'About', icon: 'about' }
];

export function isPathActive(path: string, currentPath: string): boolean {
  if (path === '/') return currentPath === '/';
  return currentPath === path || currentPath.startsWith(path + '/');
}
