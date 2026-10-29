export interface NavItem {
  path: string;
  label: string;
  icon:
    | 'home'
    | 'movies'
    | 'tv'
    | 'anime'
    | 'play'
    | 'lists'
    | 'library'
    | 'history'
    | 'calendar'
    | 'stats'
    | 'admin'
    | 'settings'
    | 'about';
  adminOnly?: boolean;
  mobilePrimary?: boolean;
  /** Desktop dock grouping (docs/UI_REVAMP_SPEC.md section 4.2). */
  group?: 'catalog' | 'tracking';
}

export const PRIMARY_NAV_ITEMS: NavItem[] = [
  { path: '/', label: 'Discover', icon: 'home', mobilePrimary: true, group: 'catalog' },
  { path: '/anime', label: 'Anime', icon: 'anime', mobilePrimary: true, group: 'catalog' },
  { path: '/movies', label: 'Movies', icon: 'movies', mobilePrimary: true, group: 'catalog' },
  { path: '/tv', label: 'TV Shows', icon: 'tv', mobilePrimary: true, group: 'catalog' },
  { path: '/continue-watching', label: 'Watching', icon: 'play', group: 'tracking' },
  { path: '/lists', label: 'Lists', icon: 'lists', group: 'tracking' },
  { path: '/library', label: 'Library', icon: 'library', group: 'tracking' },
  { path: '/history', label: 'History', icon: 'history', group: 'tracking' },
  { path: '/calendar', label: 'Calendar', icon: 'calendar', group: 'tracking' },
  { path: '/stats', label: 'Stats', icon: 'stats', group: 'tracking' }
];

export const ADMIN_NAV_ITEM: NavItem = {
  path: '/admin',
  label: 'Admin',
  icon: 'admin',
  adminOnly: true
};

export const FOOTER_NAV_ITEMS: NavItem[] = [
  { path: '/settings', label: 'Settings', icon: 'settings' },
  { path: '/about', label: 'About', icon: 'about' }
];

export function isPathActive(path: string, currentPath: string): boolean {
  if (path === '/') return currentPath === '/';
  return currentPath === path || currentPath.startsWith(path + '/');
}

export function filterNavByAccess(items: NavItem[], admin: boolean): NavItem[] {
  return items.filter((item) => !item.adminOnly || admin);
}
