<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type WatchEventResponse } from '$lib/api';

  let items: WatchEventResponse[] = [];
  let nextCursor: string | null = null;
  let loading = false;
  let editingId: string | null = null;
  let editDateVal = '';

  async function loadHistory(reset = false) {
    loading = true;
    const { data } = await api.GET('/api/v1/watch-events', {
      params: {
        query: {
          limit: 50,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });
    if (data) {
      items = reset ? data.items : [...items, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
    loading = false;
  }

  export function toDatetimeLocalValue(isoString: string | null | undefined): string {
    if (!isoString) return '';
    const d = new Date(isoString);
    if (isNaN(d.getTime())) return '';
    const pad = (n: number) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function startEdit(ev: WatchEventResponse) {
    editingId = ev.id;
    editDateVal = toDatetimeLocalValue(ev.watched_at);
  }

  async function saveDate(eventId: string) {
    const iso = editDateVal ? new Date(editDateVal).toISOString() : null;
    const { data, response } = await api.PATCH('/api/v1/watch-events/{event_id}', {
      params: { path: { event_id: eventId } },
      body: { watched_at: iso }
    });
    if (response.ok && data) {
      items = items.map((i) => (i.id === eventId ? data : i));
      editingId = null;
    }
  }

  async function removeEvent(eventId: string) {
    const { response } = await api.DELETE('/api/v1/watch-events/{event_id}', {
      params: { path: { event_id: eventId } }
    });
    if (response.ok) {
      items = items.filter((i) => i.id !== eventId);
    }
  }

  function hrefForItem(ev: WatchEventResponse): string {
    if (ev.kind === 'anime' && ev.anilist_id) return `/anime/${ev.anilist_id}`;
    if (ev.kind === 'movie' && ev.tmdb_id) return `/movies/${ev.tmdb_id}`;
    if (ev.kind === 'tv' && ev.tmdb_id) return `/tv/${ev.tmdb_id}`;
    return '/';
  }

  onMount(() => loadHistory(true));
</script>

<svelte:head>
  <title>History — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Watch History</h1>
    <p class="text-sm text-neutral-400 mt-1">
      Chronological watch events, episode plays, and rewatches.
    </p>
  </div>

  {#if items.length > 0}
    <div class="space-y-2.5">
      {#each items as ev (ev.id)}
        <div class="p-4 rounded-xl bg-neutral-900 border border-neutral-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div class="space-y-1">
            <div class="flex flex-wrap items-center gap-2">
              <span class="px-2 py-0.5 rounded bg-neutral-800 text-[10px] font-bold uppercase text-neutral-300">
                {ev.kind}
              </span>
              <a href={hrefForItem(ev)} class="text-sm font-semibold text-neutral-100 hover:text-indigo-400">
                {ev.title}
              </a>
              {#if ev.season_number != null && ev.episode_number != null}
                <span class="text-xs text-indigo-400 font-medium">
                  S{ev.season_number}E{ev.episode_number}
                </span>
              {:else if ev.episode_number != null}
                <span class="text-xs text-indigo-400 font-medium">
                  Episode {ev.episode_number}
                </span>
              {/if}
              {#if ev.play_index > 1}
                <span class="px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 text-[10px] font-bold">
                  Play #{ev.play_index}
                </span>
              {/if}
            </div>
            <p class="text-xs text-neutral-400">
              {ev.watched_at ? new Date(ev.watched_at).toLocaleString() : 'Unknown date'}
            </p>
          </div>

          <div class="flex items-center gap-2">
            {#if editingId === ev.id}
              <label for="edit-date-{ev.id}" class="sr-only">Watched At</label>
              <input
                id="edit-date-{ev.id}"
                type="datetime-local"
                bind:value={editDateVal}
                class="rounded-lg bg-neutral-950 border border-neutral-800 px-2.5 py-1 text-xs text-neutral-100"
              />
              <button
                type="button"
                on:click={() => saveDate(ev.id)}
                class="px-2.5 py-1 rounded bg-emerald-600 text-xs font-medium text-white"
              >
                Save
              </button>
              <button
                type="button"
                on:click={() => (editingId = null)}
                class="px-2.5 py-1 rounded bg-neutral-800 text-xs text-neutral-300"
              >
                Cancel
              </button>
            {:else}
              <button
                type="button"
                on:click={() => startEdit(ev)}
                class="px-2.5 py-1 rounded bg-neutral-800 hover:bg-neutral-700 text-xs text-neutral-300"
              >
                Edit Date
              </button>
              <button
                type="button"
                on:click={() => removeEvent(ev.id)}
                class="px-2.5 py-1 rounded bg-rose-950/40 hover:bg-rose-900/50 border border-rose-800/50 text-xs text-rose-300"
              >
                Delete
              </button>
            {/if}
          </div>
        </div>
      {/each}
    </div>
  {:else if !loading}
    <div class="p-8 rounded-xl bg-neutral-900 border border-neutral-800 text-center">
      <p class="text-neutral-400 text-sm">No watch events recorded yet.</p>
    </div>
  {/if}

  {#if nextCursor}
    <div class="flex justify-center pt-4">
      <button
        type="button"
        disabled={loading}
        on:click={() => loadHistory(false)}
        class="px-5 py-2 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs font-semibold text-neutral-200"
      >
        {loading ? 'Loading...' : 'Load More'}
      </button>
    </div>
  {/if}
</section>
