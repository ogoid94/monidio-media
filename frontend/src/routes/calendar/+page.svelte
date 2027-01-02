<script lang="ts">
  import { toHeader } from '$lib/utils/toHeader';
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
  import CalendarCover from '$lib/components/tracking/CalendarCover.svelte';
  import Cover from '$lib/components/tracking/Cover.svelte';
  import CalendarReleaseItem from '$lib/components/tracking/CalendarReleaseItem.svelte';
  import {
    calendarLookaheadDays,
    setCalendarLookaheadDays,
    CALENDAR_LOOKAHEAD_OPTIONS,
    normalizeLookaheadDays,
    visibleKinds,
    type CalendarLookaheadDays
  } from '$lib/stores/preferences';
  import { todayIso } from '$lib/utils/dates';
  import { isPhone } from '$lib/utils/overlay';
  import { currentEntry, quickWatch } from '$lib/utils/quickWatch';
  import {
    WEEKDAYS,
    addMonthsIso,
    addDaysIso,
    calendarPeriod,
    formatFullDayLabel,
    formatCalendarPeriodHeading,
    formatShortDay
  } from '$lib/utils/calendarGrid';
  import { kindTabs, type MediaKind } from '$lib/utils/media';
  import PresetChips from '$lib/components/ui/PresetChips.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';

  let view: 'month' | 'week' | 'list' = 'month';
  let anchorDate: string = '';
  let sectionFilter: MediaKind | '' = '';
  let lookaheadDays: CalendarLookaheadDays = $calendarLookaheadDays;

  let calendarData: CalendarResponse | null = null;
  let loading = true;
  let error: string | null = null;
  let activeRequestId = 0;

  let expandedDayDate: string | null = null;
  let watchedItemIds: Record<string, boolean> = {};
  let busyItemIds: Record<string, boolean> = {};

  // Books and board games can't be followed, so they never appear here
  $: sectionTabs = kindTabs($visibleKinds.filter((k) => k !== 'book' && k !== 'boardgame'));
  $: today = calendarData?.today ?? todayIso();
  $: expandedDay = expandedDayDate
    ? filteredDays.find((d) => d.date === expandedDayDate) ?? null
    : null;

  async function handleQuickWatch(item: ReleaseItem) {
    if (busyItemIds[item.id] || watchedItemIds[item.id]) return;
    busyItemIds = { ...busyItemIds, [item.id]: true };
    await quickWatch({
      mediaId: item.media_id,
      title: item.title,
      entry: await currentEntry(item.media_id),
      // Anime watches never carry a season number
      seasonNumber: item.kind === 'tv' ? item.season_number : null,
      episodeNumber: item.episode_number,
      onChange: (watched) => (watchedItemIds = { ...watchedItemIds, [item.id]: watched })
    });
    busyItemIds = { ...busyItemIds, [item.id]: false };
  }

  function syncUrl() {
    const params = new URLSearchParams();
    if (view !== 'month') params.set('view', view);
    if (anchorDate && view !== 'list') params.set('date', anchorDate);
    if (view === 'list') params.set('days', String(lookaheadDays));
    const qs = params.toString();
    goto(qs ? `?${qs}` : '/calendar', { replaceState: true, noScroll: true, keepFocus: true });
  }

  async function loadCalendar() {
    const reqId = ++activeRequestId;
    loading = true;
    error = null;

    const listStart = view === 'list' ? todayIso() : undefined;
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

  // The saved look-ahead can arrive after the page opened; a value in the URL wins.
  function applySavedLookahead(days: CalendarLookaheadDays) {
    if (!$page.url.searchParams.has('days')) handleLookaheadChange(days);
  }
  $: applySavedLookahead($calendarLookaheadDays);

  function navigatePeriod(delta: number) {
    const base = anchorDate || calendarData?.reference_date || todayIso();
    anchorDate =
      view === 'week' ? addDaysIso(base, delta * 7) : addMonthsIso(base, delta);
    syncUrl();
    loadCalendar();
  }

  function goToToday() {
    anchorDate = calendarData?.today || '';
    syncUrl();
    loadCalendar();
  }

  $: filteredDays = (calendarData?.days ?? []).map((d: CalendarDayBucket) => ({
    ...d,
    items: (d.items ?? []).filter((i) => !sectionFilter || i.kind === sectionFilter)
  }));

  $: releaseOnlyDays = filteredDays.filter((d) => d.items.length > 0);

  let filterOpen = false;
  $: holdsToday =
    !period ||
    (view === 'month'
      ? period.reference_date.slice(0, 7) === today.slice(0, 7)
      : period.start_date <= today && today <= period.end_date);

  /** What the heading names: the period asked for, also while it loads and when that fails. */
  $: period = calendarPeriod(calendarData, view, anchorDate, today);

  const weekday = (iso: string) => WEEKDAYS[(new Date(`${iso}T12:00:00Z`).getUTCDay() + 6) % 7];

  $: releaseProps = (item: ReleaseItem) => ({
    item,
    canQuickWatch: item.can_mark_watched && item.release_date <= today,
    watched: item.is_watched || Boolean(watchedItemIds[item.id]),
    busy: Boolean(busyItemIds[item.id])
  });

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

<svelte:head>
  <title>Calendar - Monidio Media</title>
</svelte:head>

<section class="space-y-4 md:space-y-6">
  <div use:toHeader class="page-top">
    <div class="flex items-center justify-between gap-2 md:contents">
      <h1 class="page-title truncate {view === 'week' ? 'max-md:!text-lg' : ''}" aria-live="polite">
        {formatCalendarPeriodHeading(period, view)}
      </h1>
      <div class="flex items-center gap-1.5 shrink-0 md:order-last">
        {#if view !== 'list'}
          {#if !holdsToday}
            <button type="button" on:click={goToToday} class="glass-control">Today</button>
          {/if}
          <button
            type="button"
            on:click={() => navigatePeriod(-1)}
            aria-label="Previous {view}"
            class="period-arrow"
          >
            <Icon name="chevron-left" className="w-5 h-5" />
          </button>
          <button
            type="button"
            on:click={() => navigatePeriod(1)}
            aria-label="Next {view}"
            class="period-arrow"
          >
            <Icon name="chevron-right" className="w-5 h-5" />
          </button>
        {/if}
        <div class="relative">
          <button
            type="button"
            on:click={() => (filterOpen = !filterOpen)}
            aria-haspopup="dialog"
            aria-expanded={filterOpen}
            aria-label={sectionFilter ? 'Filter, 1 in use' : 'Filter'}
            title="Filter"
            class="glass-control icon-action {sectionFilter ? 'glass-control-active' : ''}"
          >
            <Icon name="filter" className="w-[18px] h-[18px]" />
          </button>
          {#if filterOpen}
            <Sheet
              title="Filter"
              width={320}
              align="right"
              className="md:!p-4"
              on:close={() => (filterOpen = false)}
            >
              <div class="space-y-4">
                <PresetChips
                  label="Section"
                  options={sectionTabs.filter((t) => t.id).map((t) => ({ value: t.id, label: t.label }))}
                  bind:value={sectionFilter}
                />
                {#if view === 'list'}
                  <div role="group" aria-label="Look ahead">
                    <span class="block text-xs font-semibold text-slate-300 mb-1.5">Look ahead</span>
                    <div class="flex flex-wrap gap-1.5">
                      {#each CALENDAR_LOOKAHEAD_OPTIONS as days (days)}
                        <button
                          type="button"
                          aria-pressed={lookaheadDays === days}
                          on:click={() => handleLookaheadChange(days)}
                          class="filter-chip {lookaheadDays === days ? 'glass-control-active font-bold' : ''}"
                        >
                          {days} days
                        </button>
                      {/each}
                    </div>
                  </div>
                {/if}
              </div>
            </Sheet>
          {/if}
        </div>
      </div>
    </div>

    <SegmentedTabs
      label="Calendar view"
      className="page-tabs"
      tabs={[
        { id: 'month', label: 'Month' },
        { id: 'week', label: 'Week' },
        { id: 'list', label: 'List' }
      ]}
      value={view}
      on:change={(e) => handleViewChange(e.detail)}
    />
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
    <div>
      <div class="calendar-month mb-1.5" aria-hidden="true">
        {#each WEEKDAYS as dayName}
          <div class="text-center text-xs font-semibold text-slate-400">{dayName}</div>
        {/each}
      </div>
      <div class="calendar-month">
        {#each filteredDays as day (day.date)}
          {@const count = day.items.length}
          <svelte:element
            this={count > 0 ? 'button' : 'div'}
            type={count > 0 ? 'button' : undefined}
            role={count > 0 ? 'button' : undefined}
            on:click={() => count > 0 && (expandedDayDate = day.date)}
            aria-label={count > 0
              ? `${formatFullDayLabel(day.date)}: ${day.items.map((i) => i.title).join(', ')}`
              : undefined}
            data-on-dark={count > 0 || undefined}
            class="calendar-day {day.is_current_month ? '' : 'calendar-day-other'} {day.is_today
              ? 'calendar-day-today'
              : ''}"
          >
            {#if count > 0}
              <span class="absolute inset-0 flex gap-0.5">
                {#each day.items.slice(0, 2) as item, i (item.id)}
                  <Cover
                    path={item.poster_path}
                    kind={item.kind}
                    name={$isPhone ? '' : item.title}
                    size="w300"
                    className="flex-1 min-w-0 h-full !border-0 {i > 0 ? 'max-md:hidden' : ''}"
                    imageClass="object-[50%_25%]"
                  />
                {/each}
              </span>
              <span class="calendar-shade"></span>
            {/if}
            <span class="calendar-number">{Number(day.date.slice(8, 10))}</span>
            {#if count > 1}
              <span class="calendar-more md:hidden">+{count - 1}</span>
            {/if}
            {#if count > 2}
              <span class="calendar-more max-md:hidden">+{count - 2}</span>
            {/if}
          </svelte:element>
        {/each}
      </div>
      {#if releaseOnlyDays.length === 0}
        <p class="pt-5 text-center text-sm text-slate-400">
          No releases this month. Follow shows, anime, movies or video games to see them here.
        </p>
      {/if}
    </div>
  {:else if view === 'week'}
    <div class="calendar-week">
      {#each filteredDays as day (day.date)}
        <div class="calendar-week-day">
          <h2 class="calendar-week-date" aria-label={formatFullDayLabel(day.date)}>
            <span class="text-slate-400 font-medium">{weekday(day.date)}</span>
            <span class="text-lg font-bold {day.is_today ? 'calendar-today' : 'text-white'}">
              {Number(day.date.slice(8, 10))}
            </span>
          </h2>
          <div class="calendar-week-covers">
            {#each day.items as item (item.id)}
              <CalendarCover {...releaseProps(item)} on:quickWatch={(e) => handleQuickWatch(e.detail)} />
            {/each}
          </div>
        </div>
      {/each}
    </div>
  {:else if releaseOnlyDays.length === 0}
    <div class="glass-card p-10 text-center space-y-2">
      <p class="text-sm font-semibold text-white">No releases in the next {lookaheadDays} days</p>
      <p class="text-xs text-slate-400">
        Follow airing TV shows, anime, or upcoming movies and video games to see them here.
      </p>
    </div>
  {:else}
    <div class="calendar-list">
      {#each releaseOnlyDays as day (day.date)}
        {#each day.items as item (item.id)}
          <CalendarCover
            {...releaseProps(item)}
            day={formatShortDay(day.date, today)}
            on:quickWatch={(e) => handleQuickWatch(e.detail)}
          />
        {/each}
      {/each}
    </div>
  {/if}
</section>

{#if expandedDay}
  <Sheet title={formatFullDayLabel(expandedDay.date)} modal on:close={() => (expandedDayDate = null)}>
    <div slot="header" class="min-w-0">
      <p class="text-base font-bold text-white truncate">{formatFullDayLabel(expandedDay.date)}</p>
      <p class="text-xs text-slate-400">{expandedDay.items.length} {expandedDay.items.length === 1 ? 'release' : 'releases'}</p>
    </div>
    <div class="space-y-2">
      {#each expandedDay.items as item (item.id)}
        <CalendarReleaseItem {...releaseProps(item)} on:quickWatch={(e) => handleQuickWatch(e.detail)} />
      {/each}
    </div>
  </Sheet>
{/if}
