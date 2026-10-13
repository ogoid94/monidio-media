export interface NavItem {
  path: string;
  label: string;
  icon: 'home' | 'movies' | 'tv' | 'anime' | 'lists' | 'history' | 'calendar' | 'stats' | 'admin' | 'settings' | 'about';
  adminOnly?: boolean;
  mobilePrimary?: boolean;
}

export const PRIMARY_NAV_ITEMS: NavItem[] = [
  { path: '/', label: 'Discover', icon: 'home', mobilePrimary: true },
  { path: '/anime', label: 'Anime', icon: 'anime', mobilePrimary: true },
  { path: '/movies', label: 'Movies', icon: 'movies', mobilePrimary: true },
  { path: '/tv', label: 'TV Shows', icon: 'tv', mobilePrimary: true },
  { path: '/lists', label: 'Lists', icon: 'lists' },
  { path: '/history', label: 'History', icon: 'history' },
  { path: '/calendar', label: 'Calendar', icon: 'calendar' },
  { path: '/stats', label: 'Stats', icon: 'stats' }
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
