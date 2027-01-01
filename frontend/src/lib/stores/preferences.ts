import { derived, writable, type Writable } from 'svelte/store';
import { ALL_KINDS, type MediaKind } from '$lib/utils/media';

export const CALENDAR_LOOKAHEAD_OPTIONS = [7, 14, 30, 60, 90] as const;
export type CalendarLookaheadDays = (typeof CALENDAR_LOOKAHEAD_OPTIONS)[number];
export type ContinueWatchingSort = 'last_watched' | 'created_at';

export function normalizeLookaheadDays(value: unknown): CalendarLookaheadDays {
  return CALENDAR_LOOKAHEAD_OPTIONS.find((days) => days === Number(value)) ?? 30;
}

const toBoolean = (value: unknown) => value === true || value === 'true';
const toSort = (value: unknown): ContinueWatchingSort =>
  value === 'created_at' ? 'created_at' : 'last_watched';

/** From the server a list, from this browser "book,game". */
const toKinds = (value: unknown): MediaKind[] => {
  const names = Array.isArray(value) ? value : String(value ?? '').split(',');
  return ALL_KINDS.filter((kind) => names.includes(kind));
};

/** A setting kept in this browser. `parse` also supplies the default. */
function browserSetting<T>(key: string, parse: (value: unknown) => T) {
  let stored: string | null = null;
  try {
    stored = window.localStorage.getItem(key);
  } catch {
    // Storage is blocked: use the default
  }
  const store: Writable<T> = writable(parse(stored));

  function set(value: unknown) {
    const parsed = parse(value);
    store.set(parsed);
    stored = String(parsed);
    try {
      window.localStorage.setItem(key, stored);
    } catch {
      // Storage is blocked or full: the setting lasts until the page closes
    }
  }

  /** Take the value saved on the server, unless this browser already has its own. */
  function adopt(value: unknown) {
    if (stored === null && value != null) set(value);
  }

  return { store, set, adopt };
}

const spoilers = browserSetting('monidio_hide_spoilers', toBoolean);
const futureContinueWatching = browserSetting('monidio_hide_future_cw', toBoolean);
const lookahead = browserSetting('monidio_calendar_lookahead_days', normalizeLookaheadDays);
const watchingSort = browserSetting('monidio_cw_sort', toSort);
const collapsedPanel = browserSetting('monidio_menu_collapsed', toBoolean);
// The server's value always wins; this copy only avoids a flash of hidden sections on start
const hidden = browserSetting('monidio_hidden_sections', toKinds);

export const hideSpoilers = spoilers.store;
export const hideFutureContinueWatching = futureContinueWatching.store;
export const calendarLookaheadDays = lookahead.store;
export const continueWatchingSort = watchingSort.store;
/** Main menu on computers shows only icons. Each browser keeps its own. */
export const menuCollapsed = collapsedPanel.store;
export const hiddenSections = hidden.store;
/** Sections shown in the navigation, search and section tabs. */
export const visibleKinds = derived(hiddenSections, (kinds) =>
  ALL_KINDS.filter((kind) => !kinds.includes(kind))
);

export const setMenuCollapsed: (value: boolean) => void = collapsedPanel.set;
export const setHideSpoilers: (value: boolean) => void = spoilers.set;
export const setHideFutureContinueWatching: (value: boolean) => void = futureContinueWatching.set;
export const setCalendarLookaheadDays: (days: CalendarLookaheadDays) => void = lookahead.set;
export const setContinueWatchingSort: (sort: ContinueWatchingSort) => void = watchingSort.set;

/** On a new device, start with the preferences saved in Settings elsewhere. */
export function adoptSavedPreferences(preferences: Record<string, unknown> | null | undefined) {
  spoilers.adopt(preferences?.hide_spoilers);
  futureContinueWatching.adopt(preferences?.hide_future_continue_watching);
  lookahead.adopt(preferences?.calendar_lookahead_days);
  watchingSort.adopt(preferences?.continue_watching_sort);
  if (preferences) hidden.set(preferences.hidden_sections);
}
