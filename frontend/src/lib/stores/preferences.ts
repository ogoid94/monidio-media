import { writable } from 'svelte/store';

const HIDE_SPOILERS_KEY = 'monidio_hide_spoilers';
const HIDE_FUTURE_CW_KEY = 'monidio_hide_future_cw';
const CALENDAR_LOOKAHEAD_KEY = 'monidio_calendar_lookahead_days';
const CW_SORT_KEY = 'monidio_cw_sort';

export const CALENDAR_LOOKAHEAD_OPTIONS = [7, 14, 30, 60, 90] as const;
export type CalendarLookaheadDays = (typeof CALENDAR_LOOKAHEAD_OPTIONS)[number];
export type ContinueWatchingSort = 'last_watched' | 'created_at';

export function normalizeContinueWatchingSort(value: unknown): ContinueWatchingSort {
  return value === 'created_at' ? 'created_at' : 'last_watched';
}

export function normalizeLookaheadDays(value: unknown): CalendarLookaheadDays {
  const num = typeof value === 'number' ? value : Number(value);
  return CALENDAR_LOOKAHEAD_OPTIONS.includes(num as CalendarLookaheadDays)
    ? (num as CalendarLookaheadDays)
    : 30;
}

function readBoolean(key: string): boolean {
  if (typeof window === 'undefined') return false;
  try {
    return window.localStorage.getItem(key) === 'true';
  } catch {
    return false;
  }
}

function writeBoolean(key: string, value: boolean) {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(key, value ? 'true' : 'false');
  } catch {
    // ignore storage quota errors
  }
}

function readLookaheadDays(): CalendarLookaheadDays {
  if (typeof window === 'undefined') return 30;
  try {
    return normalizeLookaheadDays(window.localStorage.getItem(CALENDAR_LOOKAHEAD_KEY));
  } catch {
    return 30;
  }
}

function readContinueWatchingSort(): ContinueWatchingSort {
  if (typeof window === 'undefined') return 'last_watched';
  try {
    return normalizeContinueWatchingSort(window.localStorage.getItem(CW_SORT_KEY));
  } catch {
    return 'last_watched';
  }
}

export const hideSpoilers = writable<boolean>(readBoolean(HIDE_SPOILERS_KEY));
export const hideFutureContinueWatching = writable<boolean>(readBoolean(HIDE_FUTURE_CW_KEY));
export const calendarLookaheadDays = writable<CalendarLookaheadDays>(readLookaheadDays());
export const continueWatchingSort = writable<ContinueWatchingSort>(readContinueWatchingSort());

export function setHideSpoilers(value: boolean) {
  hideSpoilers.set(value);
  writeBoolean(HIDE_SPOILERS_KEY, value);
}

export function setHideFutureContinueWatching(value: boolean) {
  hideFutureContinueWatching.set(value);
  writeBoolean(HIDE_FUTURE_CW_KEY, value);
}

export function setCalendarLookaheadDays(days: CalendarLookaheadDays) {
  const normalized = normalizeLookaheadDays(days);
  calendarLookaheadDays.set(normalized);
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(CALENDAR_LOOKAHEAD_KEY, String(normalized));
  } catch {
    // ignore storage quota errors
  }
}

export function setContinueWatchingSort(sort: ContinueWatchingSort) {
  const normalized = normalizeContinueWatchingSort(sort);
  continueWatchingSort.set(normalized);
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(CW_SORT_KEY, normalized);
  } catch {
    // ignore storage quota errors
  }
}
