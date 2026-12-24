<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { StatsResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import { formatHours, formatPeriod } from '$lib/utils/dates';
  import ActivityHeatmap from './ActivityHeatmap.svelte';
  import CompletionRates from './CompletionRates.svelte';
  import PeopleRail from './PeopleRail.svelte';
  import ScreenTimeCard from './ScreenTimeCard.svelte';
  import StatsChart from './StatsChart.svelte';
  import TitleSections from './TitleSections.svelte';
  import { hoursByLabel, sectionBars, sectionDoughnut, watchTimeBars } from './charts';

  type BreakdownTab = 'genres' | 'studios' | 'networks' | 'decades' | 'countries';

  export let stats: StatsResponse;

  const dispatch = createEventDispatcher<{ openRecap: void }>();

  const ACTIVITY = [
    { key: 'episodes', label: 'Episodes', icon: 'tv', color: 'text-indigo-400' },
    { key: 'shows', label: 'TV Shows', icon: 'monitor', color: 'text-indigo-300' },
    { key: 'movies', label: 'Movies', icon: 'movies', color: 'text-emerald-400' },
    { key: 'anime', label: 'Anime', icon: 'anime', color: 'text-sky-400' },
    { key: 'plays', label: 'Plays', icon: 'play', color: 'text-slate-300' },
    { key: 'ratings', label: 'Ratings', icon: 'star', color: 'text-amber-400' }
  ] as const;

  let timeGrain: 'by_week' | 'by_month' | 'by_year' = 'by_month';
  let breakdownTab: BreakdownTab = 'genres';

  function breakdownHref(
    tab: BreakdownTab,
    label: string
  ): string | undefined {
    if (tab === 'genres') {
      return `/movies?genre=${encodeURIComponent(label)}`;
    }
    if (tab === 'decades') {
      const m = label.match(/^(\d{4})s$/);
      if (m) {
        const start = Number(m[1]);
        const end = start + 9;
        if (start >= 1990) {
          return `/movies?yfrom=${start}&yto=${end}`;
        }
      }
    }
    return undefined;
  }

  $: periods = stats.watch_time?.[timeGrain] ?? [];
  $: distribution = stats.ratings?.distribution ?? [];
  $: activeBreakdowns = stats.breakdowns?.[breakdownTab] ?? [];
</script>

<!-- Top KPI Summary Cards -->
<div class="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
  <div class="glass-card p-4 sm:p-6 space-y-1.5">
    <span class="bento-label text-indigo-400">Total Watch Time</span>
    <div class="text-xl sm:text-2xl font-extrabold text-white font-mono">
      {stats.watch_time.total_hours.toLocaleString()} h
    </div>
    <p class="text-xs text-slate-400 font-mono">
      {stats.watch_time.total_days} days · {stats.watch_time.total_events.toLocaleString()} {stats.watch_time.total_events === 1 ? 'play' : 'plays'}
    </p>
  </div>

  <div class="glass-card p-4 sm:p-6 space-y-1.5">
    <span class="bento-label text-emerald-400">Recent Activity</span>
    <div class="text-xl sm:text-2xl font-extrabold text-white font-mono">
      {(stats.watch_time.this_month_minutes / 60).toFixed(1)} h
      <span class="block sm:inline text-xs font-sans font-normal text-slate-400">this month</span>
    </div>
    <p class="text-xs text-slate-400 font-mono">
      {(stats.watch_time.this_week_minutes / 60).toFixed(1)} h week · {(stats.watch_time.this_year_minutes / 60).toFixed(1)} h year
    </p>
  </div>

  <div class="glass-card p-4 sm:p-6 space-y-1.5">
    <span class="bento-label text-amber-400">Average Rating</span>
    <div class="text-xl sm:text-2xl font-extrabold text-white font-mono">
      {stats.ratings.overall_average != null ? `★ ${stats.ratings.overall_average.toFixed(2)}` : '—'}
    </div>
    <p class="text-xs text-slate-400">
      {stats.ratings.total_ratings} total ({stats.ratings.title_ratings_count} titles, {stats.ratings.episode_ratings_count} eps)
    </p>
  </div>

  <div class="glass-card p-4 sm:p-6 space-y-1.5">
    <span class="bento-label text-sky-400">Watch Streaks</span>
    <div class="text-xl sm:text-2xl font-extrabold text-white font-mono">
      {stats.streaks.current_streak_days} {stats.streaks.current_streak_days === 1 ? 'day' : 'days'}
    </div>
    <p class="text-xs text-slate-400 font-mono">
      Longest: {stats.streaks.longest_streak_days}d · {stats.streaks.total_active_days} active days
    </p>
  </div>
</div>

<!-- This Month & All Time Activity Summary -->
<div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
  {#each [
    { key: 'this_month', title: 'This Month', accent: 'text-indigo-400', data: stats.activity_summary.this_month, showRecap: false },
    { key: 'all_time', title: 'All Time', accent: 'text-emerald-400', data: stats.activity_summary.all_time, showRecap: true }
  ] as panel (panel.key)}
    <div class="glass-card p-6 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2.5">
          <h2 class="text-base font-bold text-white">{panel.title}</h2>
          <span class="meta-chip font-mono !text-[11px] !py-0.5 {panel.accent}">
            {formatHours(panel.data.minutes)}
          </span>
        </div>
        {#if panel.showRecap}
          <button
            type="button"
            on:click={() => dispatch('openRecap')}
            class="glass-control !h-7 !px-3 !text-[11px]"
          >
            <span>Year in Review</span>
            <Icon name="chevron-right" className="w-3.5 h-3.5" />
          </button>
        {/if}
      </div>

      <div class="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
        {#each ACTIVITY as tile (tile.key)}
          <div class="glass-inset p-3 flex items-center gap-2.5">
            <Icon name={tile.icon} className="w-4 h-4 shrink-0 {tile.color}" />
            <div class="min-w-0">
              <div class="text-sm font-bold text-white font-mono leading-tight">
                {panel.data[tile.key].toLocaleString()}
              </div>
              <div class="text-[11px] text-slate-400">{tile.label}</div>
            </div>
          </div>
        {/each}
      </div>
    </div>
  {/each}
</div>

<ScreenTimeCard screenTime={stats.screen_time} />

<!-- Section Watch Time Cards & Doughnut Chart -->
<div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
  <div class="lg:col-span-2 glass-card p-6 space-y-4">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <h2 class="text-base font-bold text-white">Watch Time Timeline</h2>
      <SegmentedTabs
        label="Watch time grouping"
        tabs={[
          { id: 'by_week', label: 'By Week' },
          { id: 'by_month', label: 'By Month' },
          { id: 'by_year', label: 'By Year' }
        ]}
        bind:value={timeGrain}
      />
    </div>
    <div class="h-64 w-full">
      <StatsChart
        label="Hours watched over time"
        build={watchTimeBars(
          periods,
          periods.map((p) => formatPeriod(p.period))
        )}
      />
    </div>
  </div>

  <div class="glass-card p-6 flex flex-col justify-between space-y-4">
    <h2 class="text-base font-bold text-white">Watch Time by Section</h2>
    <div class="h-48 w-full">
      <StatsChart
        label="Hours watched by section"
        build={sectionDoughnut(
          (id) => stats.watch_time?.per_section?.find((s) => s.section === id)?.hours ?? 0
        )}
      />
    </div>
    <div class="grid grid-cols-3 gap-2 pt-2 border-t border-white/[0.07] text-center">
      {#each stats.watch_time?.per_section ?? [] as sec (sec.section)}
        <div class="glass-inset p-2">
          <div class="text-[10px] font-bold uppercase text-slate-400">{sec.section}</div>
          <div class="text-sm font-bold text-white font-mono mt-0.5">{sec.hours}h</div>
          <div class="text-[10px] text-slate-500">{sec.distinct_titles} {sec.distinct_titles === 1 ? 'title' : 'titles'}</div>
        </div>
      {/each}
    </div>
  </div>
</div>

<ActivityHeatmap days={stats.streaks?.heatmap ?? []} />

<!-- Rating Distribution & Provider Comparisons -->
<div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
  <div class="glass-card p-6 space-y-4">
    <h2 class="text-base font-bold text-white">Rating Distribution (1–10)</h2>
    <div class="h-64 w-full">
      <StatsChart
        label="Number of titles per rating"
        build={sectionBars(
          distribution.map((d) => String(d.rating)),
          (i, id) => distribution[i][`${id}_count`],
          { wholeSteps: true }
        )}
      />
    </div>
  </div>

  <div class="glass-card p-6 space-y-4">
    <h2 class="text-base font-bold text-white">Your Ratings vs. Community Averages</h2>
    <div class="space-y-3">
      {#each stats.ratings?.provider_comparisons ?? [] as comp (comp.provider)}
        <div class="glass-inset p-3.5 sm:p-4 flex flex-wrap sm:flex-nowrap items-center justify-between gap-x-4 gap-y-2.5">
          <div class="flex items-center gap-3 min-w-0">
            <Icon name={comp.provider} className="w-10 h-5 shrink-0" />
            <div class="min-w-0">
              <div class="text-xs font-bold text-white truncate">{comp.label}</div>
              <div class="text-[11px] text-slate-400">
                {comp.shared_count} {comp.shared_count === 1 ? 'shared item' : 'shared items'}
              </div>
            </div>
          </div>

          {#if comp.shared_count > 0 && comp.user_average != null && comp.provider_average != null}
            <div class="flex flex-1 sm:flex-none items-center justify-between gap-4 sm:text-right shrink-0">
              <div>
                <div class="text-[10px] uppercase text-slate-400">You vs Community</div>
                <div class="text-xs font-mono font-bold text-white">
                  ★ {comp.user_average.toFixed(2)} <span class="text-slate-500">vs</span> ★ {comp.provider_average.toFixed(2)}
                </div>
              </div>
              {#if comp.difference != null}
                <span
                  class="px-2.5 py-1 rounded-[8px] text-xs font-mono font-bold border {comp.difference > 0
                    ? 'bg-emerald-500/15 text-emerald-300 border-emerald-400/35'
                    : comp.difference < 0
                      ? 'bg-rose-500/15 text-rose-300 border-rose-400/35'
                      : 'bg-white/[0.04] text-slate-300 border-white/10'}"
                >
                  {comp.difference > 0 ? `+${comp.difference.toFixed(2)}` : comp.difference.toFixed(2)}
                </span>
              {/if}
            </div>
          {:else}
            <span class="text-xs text-slate-500 font-mono">No rated matches</span>
          {/if}
        </div>
      {/each}
    </div>
  </div>
</div>

<!-- Breakdowns -->
<div class="glass-card p-6 space-y-5">
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
    <h2 class="text-base font-bold text-white">Catalog Breakdowns</h2>
    <SegmentedTabs
      label="Breakdown"
      tabs={[
        { id: 'genres', label: 'Genres' },
        { id: 'studios', label: 'Anime Studios' },
        { id: 'networks', label: 'TV Networks' },
        { id: 'decades', label: 'Decades' },
        { id: 'countries', label: 'Countries' }
      ]}
      bind:value={breakdownTab}
    />
  </div>

  {#if activeBreakdowns.length === 0}
    <p class="text-xs text-slate-500 py-8 text-center">No watch data recorded for this breakdown yet.</p>
  {:else}
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
      <div class="h-72 w-full">
        <StatsChart
          label="Hours watched by {breakdownTab}"
          build={hoursByLabel(activeBreakdowns.slice(0, 10))}
        />
      </div>
      <div class="max-h-72 overflow-y-auto space-y-2 pr-1">
        {#each activeBreakdowns as item, idx (item.label)}
          {@const href = breakdownHref(breakdownTab, item.label)}
          <svelte:element
            this={href ? 'a' : 'div'}
            {href}
            class="glass-inset p-3 flex items-center justify-between gap-3 text-xs {href ? 'hover:border-indigo-400/40 transition-colors group' : ''}"
          >
            <div class="flex items-center gap-2.5 min-w-0">
              <span class="font-mono text-slate-500 w-5">#{idx + 1}</span>
              <span class="font-semibold text-white truncate {href ? 'group-hover:text-indigo-300 transition-colors' : ''}">{item.label}</span>
              <span class="text-slate-500">({item.title_count} {item.title_count === 1 ? 'title' : 'titles'})</span>
            </div>
            <div class="flex items-center gap-3 shrink-0 font-mono">
              {#if item.average_user_rating != null}
                <span class="text-amber-400">★ {item.average_user_rating.toFixed(1)}</span>
              {/if}
              <span class="text-indigo-300 font-semibold">{item.hours} h</span>
              {#if href}
                <span class="text-slate-500 group-hover:text-indigo-300 transition-colors">→</span>
              {/if}
            </div>
          </svelte:element>
        {/each}
      </div>
    </div>
  {/if}
</div>

<TitleSections sections={stats.title_sections ?? []} />

<CompletionRates items={stats.completion ?? []} />

<PeopleRail people={stats.people} />
