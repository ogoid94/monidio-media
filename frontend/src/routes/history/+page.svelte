<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type WatchEventResponse } from '$lib/api';

  let items: WatchEventResponse[] = [];
  let nextCursor: string | null = null;
  let loading = false;
  let editingId: string | null = null;
  let editDateVal = '';
  let groupingMode: 'day_show' | 'show' | 'chrono' = 'day_show';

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

  function hrefForItem(ev: { kind: string; tmdb_id?: number | null; anilist_id?: number | null }): string {
    if (ev.kind === 'anime' && ev.anilist_id) return `/anime/${ev.anilist_id}`;
    if (ev.kind === 'movie' && ev.tmdb_id) return `/movies/${ev.tmdb_id}`;
    if (ev.kind === 'tv' && ev.tmdb_id) return `/tv/${ev.tmdb_id}`;
    return '/';
  }

  function formatPoster(p: string | null | undefined): string | null {
    if (!p) return null;
    return p.startsWith('http') ? p : `https://image.tmdb.org/t/p/w200${p}`;
  }

  function getDayKey(dateStr: string | null | undefined): string {
    if (!dateStr) return 'Unknown Date';
    try {
      const d = new Date(dateStr);
      const today = new Date();
      const yesterday = new Date();
      yesterday.setDate(today.getDate() - 1);

      if (d.toDateString() === today.toDateString()) return 'Today';
      if (d.toDateString() === yesterday.toDateString()) return 'Yesterday';

      return d.toLocaleDateString('en-US', {
        weekday: 'short',
        month: 'short',
        day: 'numeric',
        year: d.getFullYear() !== today.getFullYear() ? 'numeric' : undefined
      });
    } catch {
      return dateStr.slice(0, 10);
    }
  }

  interface ShowGroup {
    mediaId: string;
    title: string;
    kind: string;
    posterPath: string | null;
    tmdbId: number | null;
    anilistId: number | null;
    events: WatchEventResponse[];
  }

  interface DayGroup {
    day: string;
    shows: ShowGroup[];
  }

  $: dayShowGroups = ((): DayGroup[] => {
    if (groupingMode !== 'day_show') return [];
    const map = new Map<string, Map<string, ShowGroup>>();
    for (const ev of items) {
      const day = getDayKey(ev.watched_at);
      if (!map.has(day)) map.set(day, new Map());
      const dayMap = map.get(day)!;
      if (!dayMap.has(ev.media_id)) {
        dayMap.set(ev.media_id, {
          mediaId: ev.media_id,
          title: ev.title,
          kind: ev.kind,
          posterPath: ev.poster_path ?? null,
          tmdbId: ev.tmdb_id ?? null,
          anilistId: ev.anilist_id ?? null,
          events: []
        });
      }
      dayMap.get(ev.media_id)!.events.push(ev);
    }
    return Array.from(map.entries()).map(([day, showsMap]) => ({
      day,
      shows: Array.from(showsMap.values())
    }));
  })();

  $: showGroups = ((): ShowGroup[] => {
    if (groupingMode !== 'show') return [];
    const map = new Map<string, ShowGroup>();
    for (const ev of items) {
      if (!map.has(ev.media_id)) {
        map.set(ev.media_id, {
          mediaId: ev.media_id,
          title: ev.title,
          kind: ev.kind,
          posterPath: ev.poster_path ?? null,
          tmdbId: ev.tmdb_id ?? null,
          anilistId: ev.anilist_id ?? null,
          events: []
        });
      }
      map.get(ev.media_id)!.events.push(ev);
    }
    return Array.from(map.values());
  })();

  onMount(() => loadHistory(true));
</script>

<svelte:head>
  <title>History — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">Watch History</h1>
      <p class="text-sm text-slate-400 mt-1">
        Chronological watch events, episode plays, and rewatches.
      </p>
    </div>

    <!-- Grouping Mode Switcher -->
    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start sm:self-auto">
      {#each [
        { id: 'day_show', label: 'By Day & Show' },
        { id: 'show', label: 'By Show' },
        { id: 'chrono', label: 'Chronological' }
      ] as opt}
        <button
          type="button"
          on:click={() => (groupingMode = opt.id as any)}
          class="px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all {groupingMode === opt.id
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {opt.label}
        </button>
      {/each}
    </div>
  </div>

  {#if items.length > 0}
    {#if groupingMode === 'day_show'}
      <div class="space-y-6">
        {#each dayShowGroups as group (group.day)}
          <div class="space-y-3">
            <h2 class="bento-label text-indigo-400 px-1">
              {group.day}
            </h2>
            <div class="space-y-3">
              {#each group.shows as show (show.mediaId)}
                <div class="glass-card p-4 flex flex-col md:flex-row gap-4">
                  {#if formatPoster(show.posterPath)}
                    <img
                      src={formatPoster(show.posterPath)}
                      alt={show.title}
                      class="w-14 h-20 rounded-[10px] object-cover border border-white/10 shrink-0 shadow-sm"
                      loading="lazy"
                    />
                  {:else}
                    <div class="w-14 h-20 rounded-[10px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
                      No Pic
                    </div>
                  {/if}

                  <div class="flex-1 min-w-0 space-y-2">
                    <div class="flex flex-wrap items-center gap-2">
                      <span class="meta-chip !py-0.5 !px-2 !text-[10px] uppercase font-bold">
                        {show.kind}
                      </span>
                      <a href={hrefForItem(show)} class="text-sm font-bold text-white hover:text-indigo-300 truncate">
                        {show.title}
                      </a>
                    </div>

                    <div class="divide-y divide-white/[0.06] border-t border-white/[0.07] pt-1">
                      {#each show.events as ev (ev.id)}
                        <div class="py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
                          <div class="flex items-center gap-2 flex-wrap">
                            {#if ev.season_number != null && ev.episode_number != null}
                              <span class="font-mono text-indigo-400 font-semibold">
                                S{ev.season_number}E{ev.episode_number}
                              </span>
                            {:else if ev.episode_number != null}
                              <span class="font-mono text-indigo-400 font-semibold">
                                Episode {ev.episode_number}
                              </span>
                            {:else}
                              <span class="text-slate-300 font-medium">Watched</span>
                            {/if}
                            {#if ev.play_index > 1}
                              <span class="px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-400/30 text-[10px] font-mono font-bold">
                                Play #{ev.play_index}
                              </span>
                            {/if}
                            <span class="text-slate-400 font-mono text-[11px]">
                              {ev.watched_at ? new Date(ev.watched_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : ''}
                            </span>
                          </div>

                          <div class="flex items-center gap-2">
                            {#if editingId === ev.id}
                              <input
                                type="datetime-local"
                                bind:value={editDateVal}
                                aria-label="Watched date and time"
                                class="glass-input !py-1 !px-2"
                              />
                              <button
                                type="button"
                                on:click={() => saveDate(ev.id)}
                                class="btn-primary-action !h-7 !px-2.5 !text-[11px]"
                              >
                                Save
                              </button>
                              <button
                                type="button"
                                on:click={() => (editingId = null)}
                                class="glass-control !h-7 !px-2.5 !text-[11px]"
                              >
                                Cancel
                              </button>
                            {:else}
                              <button
                                type="button"
                                on:click={() => startEdit(ev)}
                                class="glass-control !h-7 !px-2.5 !text-[11px]"
                              >
                                Edit Date
                              </button>
                              <button
                                type="button"
                                on:click={() => removeEvent(ev.id)}
                                class="glass-control !h-7 !px-2.5 !text-[11px] !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
                              >
                                Delete
                              </button>
                            {/if}
                          </div>
                        </div>
                      {/each}
                    </div>
                  </div>
                </div>
              {/each}
            </div>
          </div>
        {/each}
      </div>

    {:else if groupingMode === 'show'}
      <div class="space-y-4">
        {#each showGroups as show (show.mediaId)}
          <div class="glass-card p-4 flex flex-col md:flex-row gap-4">
            {#if formatPoster(show.posterPath)}
              <img
                src={formatPoster(show.posterPath)}
                alt={show.title}
                class="w-14 h-20 rounded-[10px] object-cover border border-white/10 shrink-0 shadow-sm"
                loading="lazy"
              />
            {:else}
              <div class="w-14 h-20 rounded-[10px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
                No Pic
              </div>
            {/if}

            <div class="flex-1 min-w-0 space-y-2">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="meta-chip !py-0.5 !px-2 !text-[10px] uppercase font-bold">
                    {show.kind}
                  </span>
                  <a href={hrefForItem(show)} class="text-sm font-bold text-white hover:text-indigo-300 truncate">
                    {show.title}
                  </a>
                </div>
                <span class="text-xs text-slate-400 font-mono">
                  {show.events.length} {show.events.length === 1 ? 'play' : 'plays'}
                </span>
              </div>

              <div class="divide-y divide-white/[0.06] border-t border-white/[0.07] pt-1">
                {#each show.events as ev (ev.id)}
                  <div class="py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
                    <div class="flex items-center gap-2 flex-wrap">
                      {#if ev.season_number != null && ev.episode_number != null}
                        <span class="font-mono text-indigo-400 font-semibold">
                          S{ev.season_number}E{ev.episode_number}
                        </span>
                      {:else if ev.episode_number != null}
                        <span class="font-mono text-indigo-400 font-semibold">
                          Episode {ev.episode_number}
                        </span>
                      {:else}
                        <span class="text-slate-300 font-medium">Watched</span>
                      {/if}
                      {#if ev.play_index > 1}
                        <span class="px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-400/30 text-[10px] font-mono font-bold">
                          Play #{ev.play_index}
                        </span>
                      {/if}
                      <span class="text-slate-400 font-mono text-[11px]">
                        {ev.watched_at ? new Date(ev.watched_at).toLocaleString() : 'Unknown date'}
                      </span>
                    </div>

                    <div class="flex items-center gap-2">
                      {#if editingId === ev.id}
                        <input
                          type="datetime-local"
                          bind:value={editDateVal}
                          aria-label="Watched date and time"
                          class="glass-input !py-1 !px-2"
                        />
                        <button
                          type="button"
                          on:click={() => saveDate(ev.id)}
                          class="btn-primary-action !h-7 !px-2.5 !text-[11px]"
                        >
                          Save
                        </button>
                        <button
                          type="button"
                          on:click={() => (editingId = null)}
                          class="glass-control !h-7 !px-2.5 !text-[11px]"
                        >
                          Cancel
                        </button>
                      {:else}
                        <button
                          type="button"
                          on:click={() => startEdit(ev)}
                          class="glass-control !h-7 !px-2.5 !text-[11px]"
                        >
                          Edit Date
                        </button>
                        <button
                          type="button"
                          on:click={() => removeEvent(ev.id)}
                          class="glass-control !h-7 !px-2.5 !text-[11px] !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
                        >
                          Delete
                        </button>
                      {/if}
                    </div>
                  </div>
                {/each}
              </div>
            </div>
          </div>
        {/each}
      </div>

    {:else}
      <!-- Chronological Flat List -->
      <div class="space-y-3">
        {#each items as ev (ev.id)}
          <div class="glass-card p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div class="flex items-center gap-3.5 min-w-0">
              {#if formatPoster(ev.poster_path)}
                <img
                  src={formatPoster(ev.poster_path)}
                  alt={ev.title}
                  class="w-12 h-16 sm:w-14 sm:h-20 rounded-[10px] object-cover border border-white/10 shrink-0 shadow-sm"
                  loading="lazy"
                />
              {:else}
                <div class="w-12 h-16 sm:w-14 sm:h-20 rounded-[10px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
                  No Pic
                </div>
              {/if}

              <div class="space-y-1 min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <span class="meta-chip !py-0.5 !px-2 !text-[10px] uppercase font-bold">
                    {ev.kind}
                  </span>
                  <a href={hrefForItem(ev)} class="text-sm font-semibold text-white hover:text-indigo-300 truncate">
                    {ev.title}
                  </a>
                  {#if ev.season_number != null && ev.episode_number != null}
                    <span class="text-xs text-indigo-400 font-mono font-semibold">
                      S{ev.season_number}E{ev.episode_number}
                    </span>
                  {:else if ev.episode_number != null}
                    <span class="text-xs text-indigo-400 font-mono font-semibold">
                      Episode {ev.episode_number}
                    </span>
                  {/if}
                  {#if ev.play_index > 1}
                    <span class="px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-400/30 text-[10px] font-mono font-bold">
                      Play #{ev.play_index}
                    </span>
                  {/if}
                </div>
                <p class="text-xs text-slate-400 font-mono">
                  {ev.watched_at ? new Date(ev.watched_at).toLocaleString() : 'Unknown date'}
                </p>
              </div>
            </div>

            <div class="flex items-center gap-2 shrink-0">
              {#if editingId === ev.id}
                <input
                  type="datetime-local"
                  bind:value={editDateVal}
                  aria-label="Watched date and time"
                  class="glass-input !py-1 !px-2"
                />
                <button
                  type="button"
                  on:click={() => saveDate(ev.id)}
                  class="btn-primary-action !h-7 !px-2.5 !text-[11px]"
                >
                  Save
                </button>
                <button
                  type="button"
                  on:click={() => (editingId = null)}
                  class="glass-control !h-7 !px-2.5 !text-[11px]"
                >
                  Cancel
                </button>
              {:else}
                <button
                  type="button"
                  on:click={() => startEdit(ev)}
                  class="glass-control !h-7 !px-2.5 !text-[11px]"
                >
                  Edit Date
                </button>
                <button
                  type="button"
                  on:click={() => removeEvent(ev.id)}
                  class="glass-control !h-7 !px-2.5 !text-[11px] !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
                >
                  Delete
                </button>
              {/if}
            </div>
          </div>
        {/each}
      </div>
    {/if}
  {:else if !loading}
    <div class="glass-card p-8 text-center">
      <p class="text-slate-400 text-sm">No watch events recorded yet.</p>
    </div>
  {/if}

  {#if nextCursor}
    <div class="flex justify-center pt-4">
      <button
        type="button"
        disabled={loading}
        on:click={() => loadHistory(false)}
        class="glass-control px-5 disabled:opacity-50"
      >
        {loading ? 'Loading...' : 'Load More'}
      </button>
    </div>
  {/if}
</section>
