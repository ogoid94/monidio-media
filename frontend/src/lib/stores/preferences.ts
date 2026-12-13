import { writable } from 'svelte/store';

const STORAGE_KEY = 'monidio_hide_spoilers';

function readInitialHideSpoilers(): boolean {
  if (typeof window === 'undefined') return false;
  try {
    return window.localStorage.getItem(STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

export const hideSpoilers = writable<boolean>(readInitialHideSpoilers());

export function setHideSpoilers(value: boolean) {
  hideSpoilers.set(value);
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(STORAGE_KEY, value ? 'true' : 'false');
  } catch {
    // ignore storage quota errors
  }
}
