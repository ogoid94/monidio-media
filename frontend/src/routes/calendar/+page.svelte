<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type CalendarResponse,
    type CalendarDayBucket,
    type CalendarReleaseItem
  } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';

  let view: 'month' | 'week' = 'month';
  let anchorDate: string = '';
  let sectionFilter: 'all' | 'anime' | 'tv' | 'movie' = 'all';

  let calendarData: CalendarResponse | null = null;
  let loading = true;
  let error: string | null = null;
  let activeRequestId = 0;

  const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  function addMonths(isoDate: string, delta: number): string {
    const [y, m] = isoDate.split('-').map(Number);
    const d = new Date(Date.UTC(y, m - 1 + delta, 1));
    return d.toISOString().slice(0, 10);
  }

  function addDays(isoDate: string, delta: number): string {
    const d = new Date(isoDate + 'T12:00:00Z');
    d.setUTCDate(d.getUTCDate() + delta);
    return d.toISOString().slice(0, 10);
  }

  function syncUrl() {
    const params = new URLSearchParams();
    if (view !== 'month') params.set('view', view);
    if (anchorDate) params.set('date', anchorDate);
    const qs = params.toString();
    goto(qs ? `?${qs}` : '/calendar', { replaceState: true, noScroll: true, keepFocus: true });
  }

  async function loadCalendar() {
    const reqId = ++activeRequestId;
    loading = true;
    error = null;

    try {
      const { data, error: apiErr } = await api.GET('/api/v1/calendar', {
        params: {
          query: {
            view,
            date: anchorDate || undefined
          }
        }
      });

      if (reqId !== activeRequestId) return;

      if (apiErr || !data) {
        error = 'Failed to load release calendar.';
      } else {
        calendarData = data;
        if (!anchorDate) {
          anchorDate = data.reference_date;
        }
      }
    } catch {
      if (reqId === activeRequestId) {
        error = 'Network error while loading release calendar.';
      }
    } finally {
      if (reqId === activeRequestId) {
        loading = false;
      }
    }
  }

  function handleViewChange(nextView: 'month' | 'week') {
    if (view === nextView) return;
    view = nextView;
    syncUrl();
    loadCalendar();
  }

  function navigatePeriod(delta: number) {
    const base = anchorDate || calendarData?.reference_date || new Date().toISOString().slice(0, 10);
    anchorDate = view === 'month' ? addMonths(base, delta) : addDays(base, delta * 7);
    syncUrl();
    loadCalendar();
  }

  function goToToday() {
    anchorDate = calendarData?.today || '';
    syncUrl();
    loadCalendar();
  }

  function hrefForItem(item: CalendarReleaseItem): string {
    if (item.kind === 'anime' && item.anilist_id) return `/anime/${item.anilist_id}`;
    if (item.kind === 'tv' && item.tmdb_id) {
      return item.season_number != null
        ? `/tv/${item.tmdb_id}/season/${item.season_number}`
        : `/tv/${item.tmdb_id}`;
    }
    if (item.kind === 'movie' && item.tmdb_id) return `/movies/${item.tmdb_id}`;
    return '/';
  }

  function formatPoster(poster: string | null | undefined): string | null {
    if (!poster) return null;
    return poster.startsWith('http') ? poster : `https://image.tmdb.org/t/p/w200${poster}`;
  }

  function formatEpisodeBadge(item: CalendarReleaseItem): string {
    if (item.kind === 'movie') return 'Movie Release';
    if (item.kind === 'tv') {
      if (item.season_number != null && item.episode_number != null) {
        return `S${item.season_number}E${item.episode_number}`;
      }
      return 'Next Airing';
    }
    return item.episode_number != null ? `Ep ${item.episode_number}` : 'Episode';
  }

  function formatPeriodHeading(data: CalendarResponse | null): string {
    if (!data) return 'Release Calendar';
    if (data.view === 'month') {
      const d = new Date(data.reference_date + 'T12:00:00Z');
      return d.toLocaleDateString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' });
    }
    const s = new Date(data.start_date + 'T12:00:00Z');
    const e = new Date(data.end_date + 'T12:00:00Z');
    const sLabel = s.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
    const eLabel = e.toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      timeZone: 'UTC'
    });
    return `${sLabel} – ${eLabel}`;
  }

  function filterItems(items: CalendarReleaseItem[], kindFilter: string): CalendarReleaseItem[] {
    if (kindFilter === 'all') return items;
    return items.filter((i) => i.kind === kindFilter);
  }

  $: filteredDays = (calendarData?.days ?? []).map((d: CalendarDayBucket) => ({
    ...d,
    items: filterItems(d.items ?? [], sectionFilter)
  }));

  $: totalVisibleReleases = filteredDays.reduce((acc, d) => acc + d.items.length, 0);

  onMount(() => {
    const urlView = $page.url.searchParams.get('view');
    if (urlView === 'month' || urlView === 'week') {
      view = urlView;
    }
    const urlDate = $page.url.searchParams.get('date');
    if (urlDate && /^\d{4}-\d{2}-\d{2}$/.test(urlDate)) {
      anchorDate = urlDate;
    }
    loadCalendar();
  });
</script>

<svelte:head>
  <title>Calendar — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <!-- Header & View Controls -->
  <div class="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
    <div>
      <div class="flex items-center gap-2.5 flex-wrap">
        <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Release Calendar</h1>
        {#if calendarData?.timezone}
          <span class="px-2.5 py-0.5 rounded-full text-[11px] font-mono font-medium bg-neutral-900 border border-neutral-800 text-neutral-400">
            {calendarData.timezone}
          </span>
        {/if}
      </div>
      <p class="text-sm text-neutral-400 mt-1">
        Upcoming episodes and movie releases for your followed titles.
      </p>
    </div>

    <div class="flex flex-wrap items-center gap-3">
      <!-- Period Navigation -->
      <div class="inline-flex items-center rounded-xl bg-neutral-900 border border-neutral-800 p-1">
        <button
          type="button"
          on:click={() => navigatePeriod(-1)}
          aria-label="Previous period"
          class="p-1.5 rounded-lg text-neutral-400 hover:text-white hover:bg-neutral-800 transition-colors"
        >
          <Icon name="chevron-left" className="w-4 h-4" />
        </button>
        <button
          type="button"
          on:click={goToToday}
          class="px-3 py-1 text-xs font-semibold text-neutral-200 hover:text-indigo-400 transition-colors"
        >
          Today
        </button>
        <button
          type="button"
          on:click={() => navigatePeriod(1)}
          aria-label="Next period"
          class="p-1.5 rounded-lg text-neutral-400 hover:text-white hover:bg-neutral-800 transition-colors"
        >
          <Icon name="chevron-right" className="w-4 h-4" />
        </button>
      </div>

      <!-- Month / Week View Switcher -->
      <div class="inline-flex rounded-xl bg-neutral-900 p-1 border border-neutral-800">
        <button
          type="button"
          on:click={() => handleViewChange('month')}
          class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {view === 'month'
            ? 'bg-indigo-600 text-white shadow'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          Month
        </button>
        <button
          type="button"
          on:click={() => handleViewChange('week')}
          class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {view === 'week'
            ? 'bg-indigo-600 text-white shadow'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          Week
        </button>
      </div>
    </div>
  </div>

  <!-- Subheader: Current Period Label + Section Filter Pills -->
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-2xl bg-neutral-900/90 border border-neutral-800">
    <div class="flex items-center gap-3">
      <h2 class="text-base sm:text-lg font-bold text-neutral-100">
        {formatPeriodHeading(calendarData)}
      </h2>
      {#if !loading}
        <span class="px-2 py-0.5 rounded-full text-xs font-semibold bg-indigo-500/20 text-indigo-300 border border-indigo-500/30">
          {totalVisibleReleases} {totalVisibleReleases === 1 ? 'release' : 'releases'}
        </span>
      {/if}
    </div>

    <div class="flex items-center gap-1.5 flex-wrap">
      {#each [
        { id: 'all', label: 'All' },
        { id: 'anime', label: 'Anime' },
        { id: 'tv', label: 'TV Shows' },
        { id: 'movie', label: 'Movies' }
      ] as tab}
        <button
          type="button"
          on:click={() => (sectionFilter = tab.id as any)}
          class="px-3 py-1 rounded-lg text-xs font-medium transition-colors {sectionFilter === tab.id
            ? 'bg-neutral-800 text-white border border-neutral-700'
            : 'text-neutral-400 hover:text-neutral-200 bg-neutral-950/60 border border-neutral-800/80'}"
        >
          {tab.label}
        </button>
      {/each}
    </div>
  </div>

  {#if loading}
    <div class="grid grid-cols-1 md:grid-cols-7 gap-3 animate-pulse">
      {#each Array(view === 'month' ? 14 : 7) as _}
        <div class="h-36 rounded-2xl bg-neutral-900 border border-neutral-800"></div>
      {/each}
    </div>
  {:else if error}
    <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center space-y-3">
      <p class="text-sm text-rose-400">{error}</p>
      <button
        type="button"
        on:click={loadCalendar}
        class="px-4 py-2 rounded-xl text-xs font-semibold bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
      >
        Try Again
      </button>
    </div>
  {:else if view === 'month'}
    <!-- Desktop 7-Column Month Grid -->
    <div class="hidden md:block space-y-2">
      <div class="grid grid-cols-7 gap-2 px-1">
        {#each WEEKDAYS as dayName}
          <div class="text-center text-xs font-semibold uppercase tracking-wider text-neutral-400 py-1">
            {dayName}
          </div>
        {/each}
      </div>

      <div class="grid grid-cols-7 gap-2">
        {#each filteredDays as day (day.date)}
          {@const dayNum = Number(day.date.slice(8, 10))}
          <div
            class="min-h-[132px] p-2.5 rounded-2xl border flex flex-col gap-1.5 transition-colors {day.is_today
              ? 'bg-indigo-950/25 border-indigo-500/60 ring-1 ring-indigo-500/30'
              : day.is_current_month
                ? 'bg-neutral-900/90 border-neutral-800'
                : 'bg-neutral-950/50 border-neutral-900 opacity-50'}"
          >
            <div class="flex items-center justify-between">
              <span
                class="text-xs font-mono font-bold {day.is_today
                  ? 'px-2 py-0.5 rounded-full bg-indigo-600 text-white'
                  : day.is_current_month
                    ? 'text-neutral-200'
                    : 'text-neutral-600'}"
              >
                {dayNum}
              </span>
              {#if day.items.length > 0}
                <span class="text-[10px] font-mono text-neutral-500">{day.items.length}</span>
              {/if}
            </div>

            <div class="space-y-1.5 overflow-y-auto max-h-48 pr-0.5">
              {#each day.items as item (item.id)}
                <a
                  href={hrefForItem(item)}
                  class="block p-1.5 rounded-xl bg-neutral-950/90 border border-neutral-800/90 hover:border-indigo-500/50 transition-colors text-[11px] space-y-0.5 group"
                >
                  <div class="flex items-center justify-between gap-1">
                    <span
                      class="font-mono font-bold text-[10px] {item.kind === 'anime'
                        ? 'text-sky-400'
                        : item.kind === 'tv'
                          ? 'text-indigo-400'
                          : 'text-emerald-400'}"
                    >
                      {formatEpisodeBadge(item)}
                    </span>
                    {#if item.is_estimated}
                      <span
                        class="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-amber-300 text-[9px] font-semibold uppercase"
                        title="Estimated weekly broadcast date"
                      >
                        Estimated
                      </span>
                    {/if}
                  </div>
                  <p class="font-semibold text-neutral-200 group-hover:text-indigo-300 truncate">
                    {item.title}
                  </p>
                </a>
              {/each}
            </div>
          </div>
        {/each}
      </div>
    </div>

    <!-- Mobile Month Agenda View (< md) -->
    <div class="md:hidden space-y-3">
      {#if totalVisibleReleases === 0}
        <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center space-y-2">
          <p class="text-sm font-semibold text-neutral-200">No upcoming releases this month</p>
          <p class="text-xs text-neutral-400">
            Follow airing TV shows, anime entries, or upcoming movies to see them on your calendar.
          </p>
        </div>
      {:else}
        {#each filteredDays.filter((d) => d.items.length > 0 || d.is_today) as day (day.date)}
          <div
            class="p-4 rounded-2xl border space-y-2.5 {day.is_today
              ? 'bg-indigo-950/20 border-indigo-500/50'
              : 'bg-neutral-900 border-neutral-800'}"
          >
            <div class="flex items-center justify-between">
              <span class="text-xs font-bold text-neutral-200">{day.date}</span>
              {#if day.is_today}
                <span class="px-2 py-0.5 rounded-full bg-indigo-600 text-white text-[10px] font-bold">
                  Today
                </span>
              {/if}
            </div>
            {#if day.items.length === 0}
              <p class="text-xs text-neutral-500">No releases scheduled today.</p>
            {:else}
              <div class="space-y-2">
                {#each day.items as item (item.id)}
                  <a
                    href={hrefForItem(item)}
                    class="flex items-center gap-3 p-2.5 rounded-xl bg-neutral-950 border border-neutral-800"
                  >
                    {#if formatPoster(item.poster_path)}
                      <img
                        src={formatPoster(item.poster_path)}
                        alt={item.title}
                        class="w-10 h-14 rounded-lg object-cover shrink-0"
                        loading="lazy"
                      />
                    {/if}
                    <div class="min-w-0 flex-1">
                      <div class="flex items-center gap-1.5 flex-wrap">
                        <span class="text-[10px] font-mono font-bold text-indigo-400">
                          {formatEpisodeBadge(item)}
                        </span>
                        {#if item.is_estimated}
                          <span class="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-amber-300 text-[9px] font-semibold uppercase">
                            Estimated
                          </span>
                        {/if}
                      </div>
                      <p class="text-xs font-bold text-neutral-100 truncate mt-0.5">{item.title}</p>
                    </div>
                  </a>
                {/each}
              </div>
            {/if}
          </div>
        {/each}
      {/if}
    </div>

  {:else}
    <!-- Week View (7-Day Detailed Columns / Cards) -->
    <div class="grid grid-cols-1 md:grid-cols-7 gap-3">
      {#each filteredDays as day, idx (day.date)}
        <div
          class="p-3.5 rounded-2xl border flex flex-col gap-3 {day.is_today
            ? 'bg-indigo-950/25 border-indigo-500/60 ring-1 ring-indigo-500/30'
            : 'bg-neutral-900 border-neutral-800'}"
        >
          <div class="flex items-center justify-between border-b border-neutral-800 pb-2">
            <div>
              <span class="text-[11px] font-bold uppercase tracking-wider text-neutral-400 block">
                {WEEKDAYS[idx % 7]}
              </span>
              <span class="text-xs font-mono text-neutral-200">{day.date.slice(5)}</span>
            </div>
            {#if day.is_today}
              <span class="px-2 py-0.5 rounded-full bg-indigo-600 text-white text-[10px] font-bold">
                Today
              </span>
            {/if}
          </div>

          {#if day.items.length === 0}
            <div class="py-6 text-center text-[11px] text-neutral-500">
              No releases
            </div>
          {:else}
            <div class="space-y-2.5">
              {#each day.items as item (item.id)}
                <a
                  href={hrefForItem(item)}
                  class="p-2.5 rounded-xl bg-neutral-950 border border-neutral-800 hover:border-indigo-500/50 transition-all flex gap-2.5 group"
                >
                  {#if formatPoster(item.poster_path)}
                    <img
                      src={formatPoster(item.poster_path)}
                      alt={item.title}
                      class="w-11 h-16 rounded-lg object-cover shrink-0 border border-neutral-800"
                      loading="lazy"
                    />
                  {/if}
                  <div class="min-w-0 flex-1 space-y-1">
                    <div class="flex items-center gap-1 flex-wrap">
                      <span
                        class="text-[10px] font-mono font-bold {item.kind === 'anime'
                          ? 'text-sky-400'
                          : item.kind === 'tv'
                            ? 'text-indigo-400'
                            : 'text-emerald-400'}"
                      >
                        {formatEpisodeBadge(item)}
                      </span>
                      {#if item.is_estimated}
                        <span class="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-amber-300 text-[9px] font-semibold uppercase">
                          Estimated
                        </span>
                      {/if}
                    </div>
                    <p class="text-xs font-bold text-neutral-100 group-hover:text-indigo-300 line-clamp-2">
                      {item.title}
                    </p>
                    {#if item.episode_title && item.kind === 'tv'}
                      <p class="text-[10px] text-neutral-400 truncate">{item.episode_title}</p>
                    {/if}
                  </div>
                </a>
              {/each}
            </div>
          {/if}
        </div>
      {/each}
    </div>
  {/if}
</section>
