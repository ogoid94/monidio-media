import { browser } from '$app/environment';
import { writable, get } from 'svelte/store';

export type ThemePreference = 'system' | 'light' | 'dark';
export type ResolvedTheme = 'light' | 'dark';

const STORAGE_KEY = 'monidio_theme';
const LIGHT_THEME_COLOR = '#f5f6fa';
const DARK_THEME_COLOR = '#06070b';

function readStoredPreference(): ThemePreference {
  if (!browser) return 'system';
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw === 'light' || raw === 'dark' || raw === 'system') return raw;
  } catch {
    // ignore storage errors
  }
  return 'system';
}

function getSystemTheme(): ResolvedTheme {
  if (!browser || typeof window.matchMedia !== 'function') return 'dark';
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function resolveTheme(pref: ThemePreference): ResolvedTheme {
  return pref === 'system' ? getSystemTheme() : pref;
}

function applyThemeToDom(resolved: ResolvedTheme): void {
  if (!browser) return;
  const root = document.documentElement;
  root.classList.remove('light', 'dark');
  root.classList.add(resolved);
  root.style.colorScheme = resolved;

  const metaTheme = document.querySelector('meta[name="theme-color"]');
  if (metaTheme) {
    metaTheme.setAttribute('content', resolved === 'light' ? LIGHT_THEME_COLOR : DARK_THEME_COLOR);
  }
  const metaScheme = document.querySelector('meta[name="color-scheme"]');
  if (metaScheme) {
    metaScheme.setAttribute('content', resolved);
  }
}

const initialPref = readStoredPreference();
const initialResolved = resolveTheme(initialPref);

export const themePreference = writable<ThemePreference>(initialPref);
export const resolvedTheme = writable<ResolvedTheme>(initialResolved);

if (browser) {
  applyThemeToDom(initialResolved);

  themePreference.subscribe((pref) => {
    try {
      localStorage.setItem(STORAGE_KEY, pref);
    } catch {
      // ignore storage errors
    }
    const nextResolved = resolveTheme(pref);
    resolvedTheme.set(nextResolved);
    applyThemeToDom(nextResolved);
  });

  if (typeof window.matchMedia === 'function') {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const handleMediaChange = () => {
      if (get(themePreference) === 'system') {
        const nextResolved = getSystemTheme();
        resolvedTheme.set(nextResolved);
        applyThemeToDom(nextResolved);
      }
    };
    mq.addEventListener('change', handleMediaChange);
  }
}

export function setTheme(pref: ThemePreference): void {
  themePreference.set(pref);
}

export function cycleTheme(): void {
  const current = get(resolvedTheme);
  setTheme(current === 'dark' ? 'light' : 'dark');
}
