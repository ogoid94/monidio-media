<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type WatchEventResponse } from '$lib/api';
  import { getDayKey } from '$lib/utils/dates';
  import { tmdbImageUrl, mediaHref } from '$lib/utils/media';
  import HistoryEventRow from '$lib/components/tracking/HistoryEventRow.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { toast } from '$lib/stores/toast';

  let items: WatchEventResponse[] = [];
  let nextCursor: string | null = null;
  let loading = false;
  let editingId: string | null = null;
  let groupingMode: 'day_show' | 'show' | 'chrono' = 'day_show';
  let kindFilter: '' | 'anime' | 'tv' | 'movie' = '';
  let searchQuery = '';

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

  async function handleSaveDate(eventId: string, iso: string | null) {
    const { data, response } = await api.PATCH('/api/v1/watch-events/{event_id}', {
      params: { path: { event_id: eventId } },
      body: { watched_at: iso }
    });
    if (response.ok && data) {
      items = items.map((i) => (i.id === eventId ? data : i));
      editingId = null;
    }
  }

  async function handleRemoveEvent(eventId: string) {
    const removed = items.find((i) => i.id === eventId);
    const { response } = await api.DELETE('/api/v1/watch-events/{event_id}', {
      params: { path: { event_id: eventId } }
    });
    if (response.ok) {
      items = items.filter((i) => i.id !== eventId);
      if (removed) {
        toast.info(`Removed watch event for ${removed.title}`, {
          durationMs: 6000,
          action: {
            label: 'Undo',
            onClick: async () => {
              const res = await api.POST('/api/v1/watch-events', {
                body: {
                  media_id: removed.media_id,
                  season_number: removed.season_number ?? undefined,
                  episode_number: removed.episode_number ?? undefined,
                  watched_at: removed.watched_at ?? undefined
                }
              });
              if (res.response.ok) {
                await loadHistory(true);
                toast.success(`Restored watch event for ${removed.title}`);
              } else {
                toast.error(`Could not restore event (${res.response.status})`);
              }
            }
          }
        });
      }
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

  $: filteredItems = items.filter((ev) => {
    if (kindFilter && ev.kind !== kindFilter) return false;
    const q = searchQuery.trim().toLowerCase();
    if (q && !ev.title.toLowerCase().includes(q)) return false;
    return true;
  });

  $: dayShowGroups = ((): DayGroup[] => {
    if (groupingMode !== 'day_show') return [];
    const map = new Map<string, Map<string, ShowGroup>>();
    for (const ev of filteredItems) {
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
    for (const ev of filteredItems) {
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
    </div>

    <!-- Grouping Mode Switcher -->
    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start sm:self-auto overflow-x-auto no-scrollbar max-w-full">
      {#each [
        { id: 'day_show', label: 'By Day & Show' },
        { id: 'show', label: 'By Show' },
        { id: 'chrono', label: 'Chronological' }
      ] as opt}
        <button
          type="button"
          on:click={() => (groupingMode = opt.id as any)}
          class="shrink-0 whitespace-nowrap px-3 py-1.5 rounded-[8px] text-xs font-semibold transition-all {groupingMode === opt.id
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {opt.label}
        </button>
      {/each}
    </div>
  </div>

  <!-- Filter Bar -->
  {#if items.length > 0}
    <div class="glass-card p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div class="glass-inset p-1 inline-flex items-center gap-1 self-start overflow-x-auto no-scrollbar max-w-full">
        {#each [
          { id: '', label: 'All' },
          { id: 'anime', label: 'Anime' },
          { id: 'tv', label: 'TV Shows' },
          { id: 'movie', label: 'Movies' }
        ] as k (k.id)}
          <button
            type="button"
            on:click={() => (kindFilter = k.id as any)}
            class="shrink-0 whitespace-nowrap px-3 py-1 rounded-[8px] text-xs font-semibold transition-all {kindFilter === k.id
              ? 'glass-control-active'
              : 'text-slate-400 hover:text-white'}"
          >
            {k.label}
          </button>
        {/each}
      </div>

      <div class="relative flex-1 sm:max-w-xs">
        <input
          type="text"
          bind:value={searchQuery}
          placeholder="Filter history by title..."
          aria-label="Filter history by title"
          class="glass-input w-full pl-8"
        />
        <span class="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
          <Icon name="search" className="w-3.5 h-3.5" />
        </span>
      </div>
    </div>
  {/if}

  {#if filteredItems.length > 0}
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
                  {#if tmdbImageUrl(show.posterPath, 'w200')}
                    <img
                      src={tmdbImageUrl(show.posterPath, 'w200')}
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
                      <a href={mediaHref(show)} class="text-sm font-bold text-white hover:text-indigo-300 truncate">
                        {show.title}
                      </a>
                    </div>

                    <div class="divide-y divide-white/[0.06] border-t border-white/[0.07] pt-1">
                      {#each show.events as ev (ev.id)}
                        <HistoryEventRow
                          event={ev}
                          timeOnly={true}
                          bind:editingId
                          on:saveDate={(e) => handleSaveDate(e.detail.eventId, e.detail.iso)}
                          on:deleteEvent={(e) => handleRemoveEvent(e.detail)}
                        />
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
            {#if tmdbImageUrl(show.posterPath, 'w200')}
              <img
                src={tmdbImageUrl(show.posterPath, 'w200')}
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
                  <a href={mediaHref(show)} class="text-sm font-bold text-white hover:text-indigo-300 truncate">
                    {show.title}
                  </a>
                </div>
                <span class="text-xs text-slate-400 font-mono">
                  {show.events.length} {show.events.length === 1 ? 'play' : 'plays'}
                </span>
              </div>

              <div class="divide-y divide-white/[0.06] border-t border-white/[0.07] pt-1">
                {#each show.events as ev (ev.id)}
                  <HistoryEventRow
                    event={ev}
                    timeOnly={false}
                    bind:editingId
                    on:saveDate={(e) => handleSaveDate(e.detail.eventId, e.detail.iso)}
                    on:deleteEvent={(e) => handleRemoveEvent(e.detail)}
                  />
                {/each}
              </div>
            </div>
          </div>
        {/each}
      </div>

    {:else}
      <!-- Chronological Flat List -->
      <div class="space-y-3">
        {#each filteredItems as ev (ev.id)}
          <HistoryEventRow
            event={ev}
            showMediaInfo={true}
            bind:editingId
            on:saveDate={(e) => handleSaveDate(e.detail.eventId, e.detail.iso)}
            on:deleteEvent={(e) => handleRemoveEvent(e.detail)}
          />
        {/each}
      </div>
    {/if}
  {:else if items.length > 0}
    <div class="glass-card p-8 text-center">
      <p class="text-slate-400 text-sm">No loaded watch events match this filter.</p>
    </div>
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
