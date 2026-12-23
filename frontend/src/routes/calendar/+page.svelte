<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type CalendarResponse,
    type CalendarDayBucket,
    type CalendarReleaseItem as ReleaseItem
  } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import CalendarReleaseItem from '$lib/components/tracking/CalendarReleaseItem.svelte';
  import { toast } from '$lib/stores/toast';
  import {
    calendarLookaheadDays,
    setCalendarLookaheadDays,
    CALENDAR_LOOKAHEAD_OPTIONS,
    normalizeLookaheadDays,
    type CalendarLookaheadDays
  } from '$lib/stores/preferences';
  import { epCode } from '$lib/utils/episodes';
  import {
    WEEKDAYS,
    addMonthsIso,
    addDaysIso,
    formatFullDayLabel,
    formatCalendarPeriodHeading
  } from '$lib/utils/calendarGrid';

  let view: 'month' | 'week' | 'list' = 'month';
  let anchorDate: string = '';
  let sectionFilter: 'all' | 'anime' | 'tv' | 'movie' = 'all';
  let lookaheadDays: CalendarLookaheadDays = $calendarLookaheadDays;

  let calendarData: CalendarResponse | null = null;
  let loading = true;
  let error: string | null = null;
  let activeRequestId = 0;

  let expandedDayDate: string | null = null;
  let watchedEventByItemId: Record<string, string> = {};
  let busyItemIds: Record<string, boolean> = {};

  $: todayIso = calendarData?.today ?? new Date().toISOString().slice(0, 10);
  $: expandedDay = expandedDayDate
    ? filteredDays.find((d) => d.date === expandedDayDate) ?? null
    : null;

  async function handleQuickWatch(item: ReleaseItem) {
    if (busyItemIds[item.id] || watchedEventByItemId[item.id]) return;
    busyItemIds = { ...busyItemIds, [item.id]: true };
    try {
      const { data, response } = await api.POST('/api/v1/watch-events', {
        body: {
          media_id: item.media_id,
          // Anime watches never carry a season number
          season_number: item.kind === 'tv' ? (item.season_number ?? undefined) : undefined,
          episode_number: item.episode_number ?? undefined
        }
      });
      if (!response.ok || !data) {
        toast.error(`Could not mark ${item.title} watched (${response.status})`);
        return;
      }
      watchedEventByItemId = { ...watchedEventByItemId, [item.id]: data.id };
      const code =
        item.episode_number != null
          ? ` ${epCode(item.season_number, item.episode_number)}`
          : '';
      toast.success(`Marked ${item.title}${code} watched`, {
        durationMs: 5000,
        action: {
          label: 'Undo',
          onClick: async () => {
            const eventId = watchedEventByItemId[item.id];
            if (!eventId) return;
            const undoRes = await api.DELETE('/api/v1/watch-events/{event_id}', {
              params: { path: { event_id: eventId } }
            });
            if (undoRes.response.ok) {
              const next = { ...watchedEventByItemId };
              delete next[item.id];
              watchedEventByItemId = next;
              toast.info(`Undid watch for ${item.title}${code}`);
            } else {
              toast.error(`Could not undo watch (${undoRes.response.status})`);
            }
          }
        }
      });
    } catch {
      toast.error(`Failed to mark ${item.title} watched`);
    } finally {
      busyItemIds = { ...busyItemIds, [item.id]: false };
    }
  }

  function syncUrl() {
    const params = new URLSearchParams();
    if (view !== 'month') params.set('view', view);
    if (anchorDate) params.set('date', anchorDate);
    if (view === 'list') params.set('days', String(lookaheadDays));
    const qs = params.toString();
    goto(qs ? `?${qs}` : '/calendar', { replaceState: true, noScroll: true, keepFocus: true });
  }

  async function loadCalendar() {
    const reqId = ++activeRequestId;
    loading = true;
    error = null;

    const listStart = view === 'list' ? (anchorDate || new Date().toISOString().slice(0, 10)) : undefined;
    const listEnd = listStart ? addDaysIso(listStart, lookaheadDays) : undefined;

    try {
      const { data, error: apiErr } = await api.GET('/api/v1/calendar', {
        params: {
          query: {
            view,
            date: anchorDate || undefined,
            start_date: listStart,
            end_date: listEnd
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

  function handleViewChange(nextView: 'month' | 'week' | 'list') {
    if (view === nextView) return;
    view = nextView;
    syncUrl();
    loadCalendar();
  }

  function handleLookaheadChange(days: CalendarLookaheadDays) {
    if (lookaheadDays === days) return;
    lookaheadDays = days;
    setCalendarLookaheadDays(days);
    syncUrl();
    if (view === 'list') {
      loadCalendar();
    }
  }

  function navigatePeriod(delta: number) {
    const base = anchorDate || calendarData?.reference_date || new Date().toISOString().slice(0, 10);
    anchorDate =
      view === 'week'
        ? addDaysIso(base, delta * 7)
        : view === 'list'
          ? addDaysIso(base, delta * lookaheadDays)
          : addMonthsIso(base, delta);
    syncUrl();
    loadCalendar();
  }

  function goToToday() {
    anchorDate = calendarData?.today || '';
    syncUrl();
    loadCalendar();
  }

  function filterItems(items: ReleaseItem[], kindFilter: string): ReleaseItem[] {
    const matched = kindFilter === 'all' ? items : items.filter((i) => i.kind === kindFilter);
    const seen = new Set<string>();
    const unique: ReleaseItem[] = [];
    for (const it of matched) {
      if (it && it.id && !seen.has(it.id)) {
        seen.add(it.id);
        unique.push(it);
      }
    }
    return unique;
  }

  $: filteredDays = (calendarData?.days ?? []).map((d: CalendarDayBucket) => ({
    ...d,
    items: filterItems(d.items ?? [], sectionFilter)
  }));

  $: releaseOnlyDays = filteredDays.filter((d) => d.items.length > 0);

  // On phones the month list starts at today; earlier days are one tap away
  let showEarlier = false;
  $: earlierDays = releaseOnlyDays.filter((d) => d.date < todayIso);
  $: hidesEarlier =
    !showEarlier && earlierDays.length > 0 && earlierDays.length < releaseOnlyDays.length;
  $: agendaDays = hidesEarlier
    ? releaseOnlyDays.filter((d) => d.date >= todayIso)
    : releaseOnlyDays;

  $: totalVisibleReleases = filteredDays.reduce((acc, d) => acc + d.items.length, 0);

  onMount(() => {
    const urlView = $page.url.searchParams.get('view');
    if (urlView === 'month' || urlView === 'week' || urlView === 'list') {
      view = urlView;
    }
    const urlDate = $page.url.searchParams.get('date');
    if (urlDate && /^\d{4}-\d{2}-\d{2}$/.test(urlDate)) {
      anchorDate = urlDate;
    }
    const urlDays = $page.url.searchParams.get('days');
    if (urlDays) {
      lookaheadDays = normalizeLookaheadDays(urlDays);
    }
    loadCalendar();
  });
</script>

<svelte:window on:keydown={(e) => e.key === 'Escape' && (expandedDayDate = null)} />

<svelte:head>
  <title>Calendar — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <!-- Header & View Controls -->
  <div class="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">Release Calendar</h1>
    </div>

    <div class="flex flex-wrap items-center gap-3">
      <!-- Period Navigation -->
      <div class="glass-inset p-1 inline-flex items-center gap-1">
        <button
          type="button"
          on:click={() => navigatePeriod(-1)}
          aria-label="Previous period"
          class="p-1.5 rounded-[8px] text-slate-400 hover:text-white hover:bg-white/[0.06] transition-colors"
        >
          <Icon name="chevron-left" className="w-4 h-4" />
        </button>
        <button
          type="button"
          on:click={goToToday}
          class="px-3 py-1 rounded-[8px] text-xs font-semibold text-slate-200 hover:text-indigo-300 hover:bg-white/[0.06] transition-colors"
        >
          Today
        </button>
        <button
          type="button"
          on:click={() => navigatePeriod(1)}
          aria-label="Next period"
          class="p-1.5 rounded-[8px] text-slate-400 hover:text-white hover:bg-white/[0.06] transition-colors"
        >
          <Icon name="chevron-right" className="w-4 h-4" />
        </button>
      </div>

      <!-- Month / Week / List View Switcher -->
      <div class="glass-inset p-1 inline-flex items-center gap-1">
        <button
          type="button"
          on:click={() => handleViewChange('month')}
          class="px-3.5 py-1.5 rounded-[10px] text-xs font-semibold transition-all {view === 'month'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          Month
        </button>
        <button
          type="button"
          on:click={() => handleViewChange('week')}
          class="px-3.5 py-1.5 rounded-[10px] text-xs font-semibold transition-all {view === 'week'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          Week
        </button>
        <button
          type="button"
          on:click={() => handleViewChange('list')}
          class="px-3.5 py-1.5 rounded-[10px] text-xs font-semibold transition-all {view === 'list'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          List
        </button>
      </div>
    </div>
  </div>

  <!-- Subheader: Current Period Label + Section Filter Pills -->
  <div class="glass-card p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
    <div class="flex items-center gap-3">
      <h2 class="text-base sm:text-lg font-bold text-white">
        {formatCalendarPeriodHeading(calendarData, view)}
      </h2>
      {#if !loading}
        <span class="px-2.5 py-0.5 rounded-full text-xs font-mono font-semibold bg-indigo-500/20 text-indigo-300 border border-indigo-400/30">
          {totalVisibleReleases} {totalVisibleReleases === 1 ? 'release' : 'releases'}
        </span>
      {/if}
    </div>

    <div class="flex flex-wrap items-center gap-2.5">
      {#if view === 'list'}
        <div class="glass-inset p-1 inline-flex items-center gap-1 overflow-x-auto no-scrollbar max-w-full" role="group" aria-label="Look-ahead window">
          {#each CALENDAR_LOOKAHEAD_OPTIONS as days (days)}
            <button
              type="button"
              on:click={() => handleLookaheadChange(days)}
              class="shrink-0 whitespace-nowrap px-2.5 py-1 rounded-[10px] text-xs font-semibold transition-all {lookaheadDays === days
                ? 'glass-control-active'
                : 'text-slate-400 hover:text-white'}"
            >
              {days}d
            </button>
          {/each}
        </div>
      {/if}

      <div class="glass-inset p-1 inline-flex items-center gap-1 overflow-x-auto no-scrollbar max-w-full">
        {#each [
          { id: 'all', label: 'All' },
          { id: 'anime', label: 'Anime' },
          { id: 'tv', label: 'TV Shows' },
          { id: 'movie', label: 'Movies' }
        ] as tab}
          <button
            type="button"
            on:click={() => (sectionFilter = tab.id as any)}
            class="shrink-0 whitespace-nowrap px-3 py-1 rounded-[10px] text-xs font-semibold transition-all {sectionFilter === tab.id
              ? 'glass-control-active'
              : 'text-slate-400 hover:text-white'}"
          >
            {tab.label}
          </button>
        {/each}
      </div>
    </div>
  </div>

  {#if loading}
    <div class="space-y-3 animate-pulse">
      {#each Array(6) as _}
        <div class="h-28 glass-card"></div>
      {/each}
    </div>
  {:else if error}
    <div class="glass-card p-8 text-center space-y-3">
      <p class="text-sm text-rose-400">{error}</p>
      <button
        type="button"
        on:click={loadCalendar}
        class="glass-control"
      >
        Try Again
      </button>
    </div>
  {:else if view === 'month'}
    <!-- Desktop 7-Column Month Grid -->
    <div class="hidden md:block space-y-2">
      <div class="grid grid-cols-7 gap-2 px-1">
        {#each WEEKDAYS as dayName}
          <div class="text-center bento-label py-1">
            {dayName}
          </div>
        {/each}
      </div>

      <div class="grid grid-cols-7 gap-2">
        {#each filteredDays as day (day.date)}
          {@const dayNum = Number(day.date.slice(8, 10))}
          <div
            class="glass-card p-2.5 rounded-[16px] min-h-[132px] flex flex-col gap-1.5 transition-all {day.is_today
              ? 'border-indigo-400/50 bg-indigo-500/10 ring-1 ring-indigo-400/30'
              : day.is_current_month
                ? ''
                : 'opacity-45'}"
          >
            <div class="flex items-center justify-between">
              <span
                class="text-xs font-mono font-bold {day.is_today
                  ? 'px-2 py-0.5 rounded-full bg-indigo-500 text-white shadow-[0_0_10px_rgba(99,102,241,0.5)]'
                  : day.is_current_month
                    ? 'text-slate-200'
                    : 'text-slate-600'}"
              >
                {dayNum}
              </span>
              {#if day.items.length > 0}
                <span class="text-[10px] font-mono text-slate-400">{day.items.length}</span>
              {/if}
            </div>

            <div class="space-y-1.5">
              {#each day.items.slice(0, 3) as item (item.id)}
                <CalendarReleaseItem {item} variant="cell" />
              {/each}
              {#if day.items.length > 3}
                <button
                  type="button"
                  on:click={() => (expandedDayDate = day.date)}
                  class="w-full text-left px-1.5 py-1 rounded-[8px] text-[10px] font-mono font-semibold text-indigo-300 hover:bg-indigo-500/15 transition-colors"
                >
                  +{day.items.length - 3} more
                </button>
              {/if}
            </div>
          </div>
        {/each}
      </div>
    </div>

    <!-- Mobile Month Agenda View (< md) -->
    <div class="md:hidden space-y-3">
      {#if releaseOnlyDays.length === 0}
        <div class="glass-card p-8 text-center space-y-2">
          <p class="text-sm font-semibold text-white">No upcoming releases this month</p>
          <p class="text-xs text-slate-400">
            Follow airing TV shows, anime entries, or upcoming movies to see them on your calendar.
          </p>
        </div>
      {:else}
        {#if hidesEarlier}
          <button
            type="button"
            on:click={() => (showEarlier = true)}
            class="glass-control w-full justify-center"
          >
            Show {earlierDays.length} earlier {earlierDays.length === 1 ? 'day' : 'days'}
          </button>
        {/if}
        {#each agendaDays as day (day.date)}
          <div
            class="glass-card p-4 space-y-2.5 {day.is_today
              ? 'border-indigo-400/50 bg-indigo-500/10'
              : ''}"
          >
            <div class="flex items-center justify-between">
              <span class="text-xs font-bold text-white">{formatFullDayLabel(day.date)}</span>
              {#if day.is_today}
                <span class="px-2 py-0.5 rounded-full bg-indigo-500 text-white text-[10px] font-bold">
                  Today
                </span>
              {/if}
            </div>
            <div class="space-y-2">
              {#each day.items as item (item.id)}
                <CalendarReleaseItem
                  {item}
                  variant="agenda"
                  canQuickWatch={item.can_mark_watched && item.release_date <= todayIso}
                  watched={item.is_watched || Boolean(watchedEventByItemId[item.id])}
                  busy={Boolean(busyItemIds[item.id])}
                  on:quickWatch={(e) => handleQuickWatch(e.detail)}
                />
              {/each}
            </div>
          </div>
        {/each}
      {/if}
    </div>

  {:else if view === 'week'}
    <!-- Week View: Vertical List Layout Across All Screen Sizes -->
    <div class="space-y-3">
      {#each filteredDays as day (day.date)}
        <div
          class="glass-card p-4 space-y-3 {day.is_today
            ? 'border-indigo-400/50 bg-indigo-500/10 ring-1 ring-indigo-400/30'
            : ''}"
        >
          <div class="flex items-center justify-between border-b border-white/[0.07] pb-2.5">
            <div class="flex items-center gap-2.5">
              <span class="text-sm font-bold text-white">
                {formatFullDayLabel(day.date)}
              </span>
              <span class="text-xs font-mono text-slate-400">{day.date}</span>
            </div>
            <div class="flex items-center gap-2">
              {#if day.items.length > 0}
                <span class="text-xs font-mono text-slate-400">
                  {day.items.length} {day.items.length === 1 ? 'release' : 'releases'}
                </span>
              {/if}
              {#if day.is_today}
                <span class="px-2 py-0.5 rounded-full bg-indigo-500 text-white text-[10px] font-bold">
                  Today
                </span>
              {/if}
            </div>
          </div>

          {#if day.items.length === 0}
            <p class="text-xs text-slate-500 py-1">No releases scheduled.</p>
          {:else}
            <div class="space-y-2">
              {#each day.items as item (item.id)}
                <CalendarReleaseItem
                  {item}
                  variant="row"
                  canQuickWatch={item.can_mark_watched && item.release_date <= todayIso}
                  watched={item.is_watched || Boolean(watchedEventByItemId[item.id])}
                  busy={Boolean(busyItemIds[item.id])}
                  on:quickWatch={(e) => handleQuickWatch(e.detail)}
                />
              {/each}
            </div>
          {/if}
        </div>
      {/each}
    </div>

  {:else}
    <!-- List View: Only Days With Releases + Posters -->
    {#if releaseOnlyDays.length === 0}
      <div class="glass-card p-10 text-center space-y-2">
        <p class="text-sm font-semibold text-white">No releases scheduled for this month</p>
        <p class="text-xs text-slate-400">
          Follow airing TV shows, anime entries, or upcoming movies to see them here.
        </p>
      </div>
    {:else}
      <div class="space-y-4">
        {#each releaseOnlyDays as day (day.date)}
          <div
            class="glass-card p-4 space-y-3 {day.is_today
              ? 'border-indigo-400/50 bg-indigo-500/10 ring-1 ring-indigo-400/30'
              : ''}"
          >
            <div class="flex items-center justify-between border-b border-white/[0.07] pb-2.5">
              <div class="flex items-center gap-2.5">
                <span class="text-sm font-bold text-white">
                  {formatFullDayLabel(day.date)}
                </span>
                <span class="text-xs font-mono text-slate-400">{day.date}</span>
              </div>
              <div class="flex items-center gap-2">
                <span class="text-xs font-mono text-slate-400">
                  {day.items.length} {day.items.length === 1 ? 'release' : 'releases'}
                </span>
                {#if day.is_today}
                  <span class="px-2 py-0.5 rounded-full bg-indigo-500 text-white text-[10px] font-bold">
                    Today
                  </span>
                {/if}
              </div>
            </div>

            <div class="space-y-2">
              {#each day.items as item (item.id)}
                <CalendarReleaseItem
                  {item}
                  variant="row"
                  canQuickWatch={item.can_mark_watched && item.release_date <= todayIso}
                  watched={item.is_watched || Boolean(watchedEventByItemId[item.id])}
                  busy={Boolean(busyItemIds[item.id])}
                  on:quickWatch={(e) => handleQuickWatch(e.detail)}
                />
              {/each}
            </div>
          </div>
        {/each}
      </div>
    {/if}
  {/if}
</section>

{#if expandedDay}
  <div
    class="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/70 backdrop-blur-sm"
    role="dialog"
    aria-modal="true"
    aria-label={formatFullDayLabel(expandedDay.date)}
  >
    <div
      class="absolute inset-0"
      role="button"
      tabindex="-1"
      aria-label="Close day modal"
      on:click={() => (expandedDayDate = null)}
      on:keydown={(e) => e.key === 'Escape' && (expandedDayDate = null)}
    ></div>
    <div class="relative z-10 glass-popover max-w-lg w-full p-5 space-y-4 max-h-[80vh] overflow-y-auto">
      <div class="flex items-center justify-between pb-3 border-b border-white/[0.08]">
        <div>
          <h3 class="text-base font-bold text-white">{formatFullDayLabel(expandedDay.date)}</h3>
          <p class="text-xs font-mono text-slate-400">{expandedDay.items.length} releases</p>
        </div>
        <button
          type="button"
          on:click={() => (expandedDayDate = null)}
          class="glass-control !h-8 !w-8 !px-0"
          aria-label="Close"
        >
          <Icon name="x" className="w-4 h-4" />
        </button>
      </div>
      <div class="space-y-2">
        {#each expandedDay.items as item (item.id)}
          <CalendarReleaseItem
            {item}
            variant="row"
            canQuickWatch={item.can_mark_watched && item.release_date <= todayIso}
            watched={item.is_watched || Boolean(watchedEventByItemId[item.id])}
            busy={Boolean(busyItemIds[item.id])}
            on:quickWatch={(e) => handleQuickWatch(e.detail)}
          />
        {/each}
      </div>
    </div>
  </div>
{/if}
