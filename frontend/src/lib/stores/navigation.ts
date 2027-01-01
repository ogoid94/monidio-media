import { writable } from 'svelte/store';
import type { MediaKind } from '$lib/utils/media';
import type { SectionMode } from '$lib/utils/sections';

/** The section page on screen and its tab, null on every other page. */
export const openSection = writable<{ kind: MediaKind; mode: SectionMode } | null>(null);

/** True once the user has moved between pages inside the app, so "Back" can use the history. */
let hasInAppHistory = false;

export function markInAppNavigation() {
  hasInAppHistory = true;
}

export function canGoBack(): boolean {
  return hasInAppHistory;
}
