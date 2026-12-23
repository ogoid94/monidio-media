<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type WatchEventResponse } from '$lib/api';
  import { tmdbImageUrl, mediaHref } from '$lib/utils/media';
  import HistoryCard from '$lib/components/tracking/HistoryCard.svelte';
  import HistoryEventRow from '$lib/components/tracking/HistoryEventRow.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { toast } from '$lib/stores/toast';

  let items: WatchEventResponse[] = [];
  let nextCursor: string | null = null;
  let loading = false;
  let editingId: string | null = null;
  let kindFilter: '' | 'anime' | 'tv' | 'movie' = '';
  let searchQuery = '';
  let activeRequestId = 0;
  let searchTimer: ReturnType<typeof setTimeout> | undefined;

  async function loadHistory(reset = false) {
    const reqId = ++activeRequestId;
    loading = true;
    const { data } = await api.GET('/api/v1/watch-events', {
      params: {
        query: {
          limit: 50,
          kind: kindFilter || undefined,
          q: searchQuery.trim() || undefined,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });
    if (reqId !== activeRequestId) return;
    if (data) {
      items = reset ? data.items : [...items, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
    loading = false;
  }

  function handleSearchInput() {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => loadHistory(true), 250);
  }

  async function handleSaveDate(eventId: string, iso: string | null) {
    const { data, response } = await api.PATCH('/api/v1/watch-events/{event_id}', {
      params: { path: { event_id: eventId } },
      body: { watched_at: iso }
    });
    if (response.ok && data) {
      items = items.map((i) => (i.id === eventId ? data : i));
      editingId = null;
    } else {
      toast.error(
        response.status === 409
          ? 'This watch is already logged at that date and time.'
          : `Could not change the date (${response.status})`
      );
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
                  watched_at: removed.watched_at ?? undefined,
                  unknown_date: removed.watched_at == null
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
    } else {
      toast.error(`Could not remove the watch (${response.status})`);
    }
  }

  // ---- Trakt-style day grid + week strip ----
  function localIso(d: Date): string {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }
  function parseIso(iso: string): Date {
    const [y, m, d] = iso.split('-').map(Number);
    return new Date(y, m - 1, d);
  }

  interface DayBucket {
    key: string; // YYYY-MM-DD or 'unknown'
    date: Date | null;
    events: WatchEventResponse[];
  }

  $: dayBuckets = ((): DayBucket[] => {
    const map = new Map<string, DayBucket>();
    for (const ev of items) {
      const key = ev.watched_at ? localIso(new Date(ev.watched_at)) : 'unknown';
      if (!map.has(key)) map.set(key, { key, date: key === 'unknown' ? null : parseIso(key), events: [] });
      map.get(key)!.events.push(ev);
    }
    return Array.from(map.values()).sort((a, b) =>
      a.key === 'unknown' ? 1 : b.key === 'unknown' ? -1 : b.key.localeCompare(a.key)
    );
  })();

  $: countsByDay = Object.fromEntries(dayBuckets.map((b) => [b.key, b.events.length])) as Record<string, number>;

  // Week strip anchor & scroll sync
  let weekOffset = 0;
  let activeDayKey: string | null = null;
  let suppressScrollSyncUntil = 0;
  let scrollRaf = 0;

  function sundayOf(d: Date): Date {
    const s = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    s.setDate(s.getDate() - s.getDay());
    return s;
  }

  $: anchorDate = dayBuckets.find((b) => b.date)?.date ?? new Date();
  $: {
    const firstDated = dayBuckets.find((b) => b.date);
    if (firstDated && (!activeDayKey || !countsByDay[activeDayKey])) {
      activeDayKey = firstDated.key;
      weekOffset = 0;
    }
  }
  $: weekStart = (() => {
    const d = new Date(anchorDate);
    d.setDate(d.getDate() - d.getDay() + weekOffset * 7);
    return d;
  })();
  $: weekDays = Array.from({ length: 7 }, (_, i) => {
    const d = new Date(weekStart);
    d.setDate(d.getDate() + i);
    return d;
  });
  $: weekRangeLabel = `${weekDays[0].toLocaleDateString([], { month: 'short', day: 'numeric' })} – ${weekDays[6].toLocaleDateString([], { month: 'short', day: 'numeric', year: 'numeric' })}`;

  const todayKey = localIso(new Date());

  function jumpToDay(key: string) {
    if (!countsByDay[key]) return;
    activeDayKey = key;
    suppressScrollSyncUntil = Date.now() + 700;
    document.getElementById(`day-${key}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function shiftWeek(delta: -1 | 1) {
    suppressScrollSyncUntil = Date.now() + 500;
    weekOffset += delta;
  }

  function syncDayFromScroll() {
    if (Date.now() < suppressScrollSyncUntil) return;
    const sections = Array.from(document.querySelectorAll<HTMLElement>('section[id^="day-"]'));
    if (sections.length === 0) return;
    let chosen = sections[0];
    for (const el of sections) {
      if (el.getBoundingClientRect().top <= 210) {
        chosen = el;
      } else {
        break;
      }
    }
    const key = chosen.id.slice(4);
    if (!key || key === 'unknown') return;
    if (key !== activeDayKey) {
      activeDayKey = key;
      const diff = Math.round(
        (sundayOf(parseIso(key)).getTime() - sundayOf(anchorDate).getTime()) / (7 * 86400000)
      );
      if (!isNaN(diff)) weekOffset = diff;
    }
  }

  let viewMode: 'grid' | 'list' = 'grid';
  let expandedHistoryGroups: Record<string, boolean> = {};

  interface HistoryMediaGroup {
    mediaId: string;
    title: string;
    kind: WatchEventResponse['kind'];
    posterPath: string | null;
    tmdbId: number | null;
    anilistId: number | null;
    events: WatchEventResponse[];
  }

  function groupBucketEvents(events: WatchEventResponse[]): HistoryMediaGroup[] {
    const map = new Map<string, HistoryMediaGroup>();
    for (const ev of events) {
      let grp = map.get(ev.media_id);
      if (!grp) {
        grp = {
          mediaId: ev.media_id,
          title: ev.title,
          kind: ev.kind,
          posterPath: ev.poster_path ?? null,
          tmdbId: ev.tmdb_id ?? null,
          anilistId: ev.anilist_id ?? null,
          events: []
        };
        map.set(ev.media_id, grp);
      }
      grp.events.push(ev);
    }
    return Array.from(map.values());
  }

  function toggleHistoryGroup(groupKey: string) {
    expandedHistoryGroups = {
      ...expandedHistoryGroups,
      [groupKey]: !expandedHistoryGroups[groupKey]
    };
  }

  onMount(() => {
    loadHistory(true);
    const onScroll = () => {
      if (scrollRaf) return;
      scrollRaf = requestAnimationFrame(() => {
        scrollRaf = 0;
        syncDayFromScroll();
      });
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => {
      window.removeEventListener('scroll', onScroll);
      if (scrollRaf) cancelAnimationFrame(scrollRaf);
    };
  });
</script>

<svelte:head>
  <title>History — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <h1 class="text-2xl font-bold tracking-tight text-white">History</h1>

    <div class="flex items-center gap-2 flex-wrap">
      <div class="glass-inset p-1 inline-flex items-center gap-1 overflow-x-auto no-scrollbar max-w-full">
        {#each [
          { id: '', label: 'All' },
          { id: 'anime', label: 'Anime' },
          { id: 'tv', label: 'Shows' },
          { id: 'movie', label: 'Movies' }
        ] as k (k.id)}
          <button
            type="button"
            on:click={() => {
              kindFilter = k.id as typeof kindFilter;
              loadHistory(true);
            }}
            class="shrink-0 whitespace-nowrap px-3 py-1 rounded-[8px] text-xs font-semibold transition-all {kindFilter === k.id
              ? 'glass-control-active'
              : 'text-slate-400 hover:text-white'}"
          >
            {k.label}
          </button>
        {/each}
      </div>

      <div class="relative">
        <input
          type="text"
          bind:value={searchQuery}
          on:input={handleSearchInput}
          placeholder="Filter by title..."
          aria-label="Filter history by title"
          class="glass-input w-44 pl-8"
        />
        <span class="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
          <Icon name="search" className="w-3.5 h-3.5" />
        </span>
      </div>

      <div class="glass-inset p-1 inline-flex items-center gap-1">
        <button
          type="button"
          aria-label="Grid view"
          title="Grid view"
          on:click={() => (viewMode = 'grid')}
          class="w-7 h-7 rounded-[8px] inline-flex items-center justify-center {viewMode === 'grid'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          <Icon name="grid" className="w-4 h-4" />
        </button>
        <button
          type="button"
          aria-label="List view"
          title="List view"
          on:click={() => (viewMode = 'list')}
          class="w-7 h-7 rounded-[8px] inline-flex items-center justify-center {viewMode === 'list'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          <Icon name="list" className="w-4 h-4" />
        </button>
      </div>
    </div>
  </div>

  {#if items.length > 0}
    <!-- Sticky week strip -->
    <div class="sticky top-16 z-20 glass-card !rounded-[16px] p-2 backdrop-blur-xl">
      <div class="flex items-center gap-2">
        <button
          type="button"
          aria-label="Previous week"
          on:click={() => shiftWeek(-1)}
          class="w-8 h-8 shrink-0 rounded-full text-slate-400 hover:text-white hover:bg-white/[0.06] inline-flex items-center justify-center"
        >
          <Icon name="chevron-left" className="w-4 h-4" />
        </button>
        <div class="grid grid-cols-7 gap-1 flex-1">
          {#each weekDays as d (d.getTime())}
            {@const key = localIso(d)}
            {@const count = countsByDay[key] ?? 0}
            {@const isActive = key === activeDayKey}
            <button
              type="button"
              disabled={count === 0}
              on:click={() => jumpToDay(key)}
              class="rounded-[10px] py-1.5 flex flex-col items-center gap-0.5 transition-colors border {isActive
                ? 'bg-indigo-500/20 border-indigo-400/40 text-indigo-300'
                : count > 0
                  ? 'border-transparent hover:bg-white/[0.06] text-slate-100'
                  : 'border-transparent text-slate-600 cursor-default'} {!isActive && key === todayKey ? 'bg-white/[0.05]' : ''}"
            >
              <span class="text-[10px] uppercase font-semibold tracking-wider {isActive ? 'text-indigo-300' : 'text-slate-500'}">
                {d.toLocaleDateString([], { weekday: 'short' })}
              </span>
              <span class="text-base font-bold leading-none">{d.getDate()}</span>
              <span class="h-2 flex items-center gap-0.5">
                {#each Array(Math.min(count, 3)) as _}
                  <span class="w-1 h-1 rounded-full bg-indigo-400"></span>
                {/each}
                {#if count > 3}
                  <span class="hidden sm:inline text-[9px] text-slate-400 ml-0.5">+{count - 3}</span>
                {/if}
              </span>
            </button>
          {/each}
        </div>
        <button
          type="button"
          aria-label="Next week"
          on:click={() => shiftWeek(1)}
          class="w-8 h-8 shrink-0 rounded-full text-slate-400 hover:text-white hover:bg-white/[0.06] inline-flex items-center justify-center"
        >
          <Icon name="chevron-right" className="w-4 h-4" />
        </button>
      </div>
      <p class="text-center text-[10px] text-slate-500 mt-1">{weekRangeLabel}</p>
    </div>
  {/if}

  {#if items.length > 0}
    <div class="space-y-8">
      {#each dayBuckets as bucket (bucket.key)}
        <section id="day-{bucket.key}" class="space-y-4 scroll-mt-44">
          <div class="flex items-center gap-3">
            <div
              class="w-11 h-11 rounded-[12px] bg-white/[0.05] border border-white/10 flex items-center justify-center text-lg font-bold text-white"
            >
              {bucket.date ? bucket.date.getDate() : '?'}
            </div>
            <div class="flex-1 min-w-0">
              <p class="text-sm font-semibold text-white leading-tight">
                {bucket.date
                  ? bucket.key === todayKey
                    ? 'Today'
                    : bucket.date.toLocaleDateString([], { weekday: 'long' })
                  : 'Unknown date'}
              </p>
              {#if bucket.date}
                <p class="text-[11px] text-slate-500">
                  {bucket.date.toLocaleDateString([], { month: 'long', year: 'numeric' })}
                </p>
              {/if}
            </div>
            <span class="text-[11px] text-slate-500">
              {bucket.events.length} {bucket.events.length === 1 ? 'item' : 'items'}
            </span>
          </div>

          {#if viewMode === 'grid'}
            <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-x-4 gap-y-5">
              {#each bucket.events as ev (ev.id)}
                <HistoryCard
                  event={ev}
                  on:saveDate={(e) => handleSaveDate(e.detail.eventId, e.detail.iso)}
                  on:deleteEvent={(e) => handleRemoveEvent(e.detail)}
                />
              {/each}
            </div>
          {:else}
            <div class="space-y-2.5">
              {#each groupBucketEvents(bucket.events) as group (group.mediaId)}
                {#if group.events.length === 1}
                  <HistoryEventRow
                    event={group.events[0]}
                    showMediaInfo={true}
                    bind:editingId
                    on:saveDate={(e) => handleSaveDate(e.detail.eventId, e.detail.iso)}
                    on:deleteEvent={(e) => handleRemoveEvent(e.detail)}
                  />
                {:else}
                  {@const groupKey = `${bucket.key}:${group.mediaId}`}
                  {@const isExpanded = Boolean(expandedHistoryGroups[groupKey])}
                  {@const posterUrl = tmdbImageUrl(group.posterPath, 'w200')}
                  <div class="glass-card overflow-hidden">
                    <button
                      type="button"
                      aria-expanded={isExpanded}
                      on:click={() => toggleHistoryGroup(groupKey)}
                      class="w-full p-3.5 flex items-center justify-between gap-3 text-left hover:bg-white/[0.03] transition-colors"
                    >
                      <div class="flex items-center gap-3.5 min-w-0">
                        {#if posterUrl}
                          <img
                            src={posterUrl}
                            alt={group.title}
                            class="w-11 h-16 rounded-[8px] object-cover border border-white/10 shrink-0 shadow-sm"
                            loading="lazy"
                          />
                        {:else}
                          <div class="w-11 h-16 rounded-[8px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
                            No Pic
                          </div>
                        {/if}

                        <div class="min-w-0 space-y-1">
                          <div class="flex flex-wrap items-center gap-2">
                            <span class="meta-chip !py-0.5 !px-2 !text-[10px] uppercase font-bold">
                              {group.kind}
                            </span>
                            <a
                              href={mediaHref(group)}
                              on:click|stopPropagation
                              class="text-sm font-semibold text-white hover:text-indigo-300 truncate"
                            >
                              {group.title}
                            </a>
                          </div>
                          <p class="text-xs text-slate-400">
                            {group.events.length} episodes watched
                          </p>
                        </div>
                      </div>

                      <span class="w-8 h-8 rounded-full border border-white/10 bg-white/[0.04] inline-flex items-center justify-center text-slate-300 shrink-0 transition-transform duration-200 {isExpanded ? 'rotate-180' : ''}">
                        <Icon name="chevron-down" className="w-4 h-4" />
                      </span>
                    </button>

                    {#if isExpanded}
                      <div class="px-4 pb-3 pt-1 border-t border-white/[0.07] divide-y divide-white/[0.06]">
                        {#each group.events as ev (ev.id)}
                          <HistoryEventRow
                            event={ev}
                            timeOnly={true}
                            bind:editingId
                            on:saveDate={(e) => handleSaveDate(e.detail.eventId, e.detail.iso)}
                            on:deleteEvent={(e) => handleRemoveEvent(e.detail)}
                          />
                        {/each}
                      </div>
                    {/if}
                  </div>
                {/if}
              {/each}
            </div>
          {/if}
        </section>
      {/each}
    </div>
  {:else if !loading}
    <div class="glass-card p-8 text-center">
      <p class="text-slate-400 text-sm">{kindFilter || searchQuery.trim()
          ? 'No watches match this filter.'
          : 'No watch events recorded yet.'}</p>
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
