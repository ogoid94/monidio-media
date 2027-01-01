import { get, writable } from 'svelte/store';
import { api } from '$lib/api';
import { authStore, currentUser } from './auth';
import { toast } from './toast';

interface Changes {
  timezone?: string;
  show_adult?: boolean;
  preferences?: Record<string, unknown>;
}

/** The settings as the user sees them: a change shows at once, before the server has it. */
export const shownSettings = writable<Required<Changes>>({
  timezone: 'Europe/Zurich',
  show_adult: false,
  preferences: {}
});

let waiting = 0;
let queue: Promise<unknown> = Promise.resolve();

function showSaved() {
  const saved = get(currentUser)?.settings;
  if (!saved || waiting > 0) return;
  shownSettings.set({
    timezone: saved.timezone ?? 'Europe/Zurich',
    show_adult: Boolean(saved.show_adult),
    preferences: (saved.preferences as Record<string, unknown> | undefined) ?? {}
  });
}
currentUser.subscribe(showSaved);

/** Save changed settings; returns whether it worked. One request at a time, because the server
 * replaces all preferences. */
export function saveSettings(changes: Changes): Promise<boolean> {
  waiting += 1;
  shownSettings.update((shown) => ({
    ...shown,
    ...changes,
    preferences: { ...shown.preferences, ...changes.preferences }
  }));
  const result = queue.then(async () => {
    const saved = get(currentUser)?.settings?.preferences as Record<string, unknown> | undefined;
    const body = changes.preferences
      ? { ...changes, preferences: { ...saved, ...changes.preferences } }
      : changes;
    let isSaved = false;
    try {
      isSaved = (await api.PATCH('/api/v1/me/settings', { body })).response.ok;
    } catch {
      // Reported below
    }
    if (!isSaved) toast.error('The setting could not be saved.');
    waiting -= 1;
    // Also after a failure: it puts the old value back
    await authStore.fetchMe();
    showSaved();
    return isSaved;
  });
  queue = result;
  return result;
}
