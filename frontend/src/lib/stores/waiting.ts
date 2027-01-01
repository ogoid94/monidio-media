import { derived, get, writable } from 'svelte/store';
import { api } from '$lib/api';
import { formatHours, todayIso } from '$lib/utils/dates';
import { visibleKinds } from './preferences';

/** What is behind the links to the user's own pages. Null until it is known: the numbers are an
 * extra, so without an answer there are just none. */
interface OwnPages {
  watching: number | null;
  today: number | null;
  lists: number | null;
  titles: number | null;
  monthMinutes: number | null;
  lastWatched: string | null;
}

const pages = writable<OwnPages>({
  watching: null,
  today: null,
  lists: null,
  titles: null,
  monthMinutes: null,
  lastWatched: null
});
const set = (change: Partial<OwnPages>) => pages.update((old) => ({ ...old, ...change }));

/** Titles to continue and releases of today. */
export const waitingCount = derived(pages, (p) => (p.watching ?? 0) + (p.today ?? 0));

/** Short numbers by path, for the phone. */
export const waitingShort = derived(pages, (p): Record<string, string> => ({
  '/continue-watching': p.watching ? `${p.watching}` : '',
  '/calendar': p.today ? `${p.today} today` : '',
  '/lists': p.lists === null ? '' : `${p.lists}`
}));

const count = (n: number, one: string, more: string) => `${n.toLocaleString()} ${n === 1 ? one : more}`;

/** A few words by path, for the account menu. */
export const waitingText = derived(pages, (p): Record<string, string> => ({
  '/continue-watching': p.watching === null ? '' : p.watching ? `${p.watching} to continue` : 'Nothing open',
  '/calendar': p.today === null ? '' : p.today ? `${p.today} today` : 'Nothing today',
  '/lists': p.lists === null ? '' : count(p.lists, 'list', 'lists'),
  '/library': p.titles === null ? '' : count(p.titles, 'title', 'titles'),
  '/history': p.lastWatched ?? '',
  '/stats': p.monthMinutes === null ? '' : `${formatHours(p.monthMinutes)} this month`
}));

/** What waits for the user. */
export async function loadWaiting(): Promise<void> {
  const today = todayIso();
  await Promise.allSettled([
    api.GET('/api/v1/library/time-left').then(({ data }) => {
      if (data) set({ watching: data.watching.titles });
    }),
    api
      .GET('/api/v1/calendar', {
        params: { query: { view: 'list', start_date: today, end_date: today } }
      })
      .then(({ data }) => {
        if (!data) return;
        const kinds = get(visibleKinds);
        const open = (data.items ?? []).filter((i) => !i.is_watched && kinds.includes(i.kind));
        set({ today: new Set(open.map((i) => i.media_id)).size });
      })
  ]);
}

export async function loadListCount(): Promise<void> {
  const { data } = await api.GET('/api/v1/lists').catch(() => ({ data: undefined }));
  if (data) set({ lists: data.length });
}

/** Everything the account menu says. */
export async function loadOwnPages(): Promise<void> {
  await Promise.allSettled([
    loadWaiting(),
    loadListCount(),
    api.GET('/api/v1/stats').then(({ data }) => {
      if (!data) return;
      const all = data.completion.find((c) => c.scope === 'overall') ?? null;
      set({
        titles: all ? all.total : data.completion.reduce((sum, c) => sum + c.total, 0),
        monthMinutes: data.watch_time.this_month_minutes
      });
    }),
    api.GET('/api/v1/watch-events', { params: { query: { limit: 1 } } }).then(({ data }) => {
      if (data) set({ lastWatched: data.items[0]?.title ?? 'Nothing yet' });
    })
  ]);
}
