<script lang="ts">
  import { onMount, onDestroy, tick, createEventDispatcher } from 'svelte';
  import { Chart, registerables } from 'chart.js';
  import type {
    StatsResponse,
    BreakdownItem,
    HeatmapDayItem,
    ScreenTimePeriodStats
  } from '$lib/api';
  import { tmdbImageUrl } from '$lib/utils/media';
  import { resolvedTheme } from '$lib/stores/theme';
  import Icon from '$lib/components/navigation/Icons.svelte';

  Chart.register(...registerables);

  export let stats: StatsResponse;

  const dispatch = createEventDispatcher<{ openRecap: void }>();

  let timeGrain: 'week' | 'month' | 'year' = 'month';
  let breakdownTab: 'genres' | 'studios' | 'networks' | 'decades' | 'countries' = 'genres';
  let peopleTab: 'actors' | 'directors' = 'actors';
  let screenTimeRange: '7d' | '30d' = '7d';
  let peopleRailEl: HTMLDivElement | null = null;

  let timelineCanvas: HTMLCanvasElement;
  let sectionPieCanvas: HTMLCanvasElement;
  let ratingDistCanvas: HTMLCanvasElement;
  let breakdownCanvas: HTMLCanvasElement;

  let timelineChart: Chart | null = null;
  let sectionPieChart: Chart | null = null;
  let ratingDistChart: Chart | null = null;
  let breakdownChart: Chart | null = null;

  const COLOR_MOVIES = 'rgba(52, 211, 153, 0.85)';
  const COLOR_TV = 'rgba(129, 140, 248, 0.85)';
  const COLOR_ANIME = 'rgba(56, 189, 248, 0.85)';

  $: isLight = $resolvedTheme === 'light';
  $: colorGrid = isLight ? 'rgba(15, 23, 42, 0.08)' : 'rgba(255, 255, 255, 0.06)';
  $: colorTick = isLight ? '#475569' : '#94a3b8';
  $: colorLegend = isLight ? '#334155' : '#cbd5e1';
  $: colorYLabel = isLight ? '#1e293b' : '#e2e8f0';
  $: colorDoughnutBorder = isLight ? '#ffffff' : 'rgba(11, 14, 24, 0.9)';

  function destroyCharts() {
    timelineChart?.destroy();
    sectionPieChart?.destroy();
    ratingDistChart?.destroy();
    breakdownChart?.destroy();
    timelineChart = null;
    sectionPieChart = null;
    ratingDistChart = null;
    breakdownChart = null;
  }

  function renderTimelineChart() {
    if (!stats || !timelineCanvas) return;
    timelineChart?.destroy();
    const series =
      timeGrain === 'week'
        ? (stats.watch_time?.by_week ?? [])
        : timeGrain === 'month'
          ? (stats.watch_time?.by_month ?? [])
          : (stats.watch_time?.by_year ?? []);

    timelineChart = new Chart(timelineCanvas, {
      type: 'bar',
      data: {
        labels: series.map((b) => b.period),
        datasets: [
          {
            label: 'Movies (h)',
            data: series.map((b) => +(b.movie_minutes / 60).toFixed(1)),
            backgroundColor: COLOR_MOVIES,
            borderRadius: 4
          },
          {
            label: 'TV Shows (h)',
            data: series.map((b) => +(b.tv_minutes / 60).toFixed(1)),
            backgroundColor: COLOR_TV,
            borderRadius: 4
          },
          {
            label: 'Anime (h)',
            data: series.map((b) => +(b.anime_minutes / 60).toFixed(1)),
            backgroundColor: COLOR_ANIME,
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { stacked: true, ticks: { color: colorTick, font: { size: 11 } }, grid: { color: colorGrid } },
          y: { stacked: true, beginAtZero: true, ticks: { color: colorTick, font: { size: 11 } }, grid: { color: colorGrid } }
        },
        plugins: { legend: { labels: { color: colorLegend, font: { size: 11 } } } }
      }
    });
  }

  function renderSectionPieChart() {
    if (!stats || !sectionPieCanvas) return;
    sectionPieChart?.destroy();
    const perSec = stats.watch_time?.per_section ?? [];
    const movieH = perSec.find((s) => s.section === 'movie')?.hours ?? 0;
    const tvH = perSec.find((s) => s.section === 'tv')?.hours ?? 0;
    const animeH = perSec.find((s) => s.section === 'anime')?.hours ?? 0;

    sectionPieChart = new Chart(sectionPieCanvas, {
      type: 'doughnut',
      data: {
        labels: ['Movies', 'TV Shows', 'Anime'],
        datasets: [
          {
            data: [movieH, tvH, animeH],
            backgroundColor: [COLOR_MOVIES, COLOR_TV, COLOR_ANIME],
            borderColor: colorDoughnutBorder,
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom', labels: { color: colorLegend, font: { size: 11 }, padding: 14 } }
        }
      }
    });
  }

  function renderRatingDistChart() {
    if (!stats || !ratingDistCanvas) return;
    ratingDistChart?.destroy();
    const dist = stats.ratings?.distribution ?? [];

    ratingDistChart = new Chart(ratingDistCanvas, {
      type: 'bar',
      data: {
        labels: dist.map((d) => `${d.rating} ★`),
        datasets: [
          { label: 'Movies', data: dist.map((d) => d.movie_count), backgroundColor: COLOR_MOVIES, borderRadius: 4 },
          { label: 'TV Shows', data: dist.map((d) => d.tv_count), backgroundColor: COLOR_TV, borderRadius: 4 },
          { label: 'Anime', data: dist.map((d) => d.anime_count), backgroundColor: COLOR_ANIME, borderRadius: 4 }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { stacked: true, ticks: { color: colorTick, font: { size: 11 } }, grid: { display: false } },
          y: { stacked: true, beginAtZero: true, ticks: { color: colorTick, stepSize: 1, font: { size: 11 } }, grid: { color: colorGrid } }
        },
        plugins: { legend: { labels: { color: colorLegend, font: { size: 11 } } } }
      }
    });
  }

  function getActiveBreakdownItems(
    data: StatsResponse,
    tab: 'genres' | 'studios' | 'networks' | 'decades' | 'countries'
  ): BreakdownItem[] {
    return data.breakdowns?.[tab] ?? [];
  }

  function renderBreakdownChart() {
    if (!stats || !breakdownCanvas) return;
    breakdownChart?.destroy();
    const items = getActiveBreakdownItems(stats, breakdownTab).slice(0, 10);

    breakdownChart = new Chart(breakdownCanvas, {
      type: 'bar',
      data: {
        labels: items.map((i) => i.label),
        datasets: [
          {
            label: 'Hours Watched',
            data: items.map((i) => i.hours),
            backgroundColor: COLOR_TV,
            borderColor: 'rgba(129, 140, 248, 1)',
            borderWidth: 1,
            borderRadius: 6
          }
        ]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { beginAtZero: true, ticks: { color: colorTick, font: { size: 11 } }, grid: { color: colorGrid } },
          y: { ticks: { color: colorYLabel, font: { size: 11 } }, grid: { display: false } }
        },
        plugins: { legend: { display: false } }
      }
    });
  }

  let mounted = false;
  $: if (mounted && $resolvedTheme) {
    void tick().then(() => {
      renderTimelineChart();
      renderSectionPieChart();
      renderRatingDistChart();
      renderBreakdownChart();
    });
  }

  async function handleGrainChange(grain: 'week' | 'month' | 'year') {
    timeGrain = grain;
    await tick();
    renderTimelineChart();
  }

  async function handleBreakdownTabChange(
    tab: 'genres' | 'studios' | 'networks' | 'decades' | 'countries'
  ) {
    breakdownTab = tab;
    await tick();
    renderBreakdownChart();
  }

  function heatmapColorClass(day: HeatmapDayItem | null): string {
    if (!day) return 'opacity-0 pointer-events-none';
    if (day.event_count <= 0)
      return 'bg-slate-200/80 dark:bg-white/[0.04] border-slate-300/60 dark:border-white/[0.06]';
    if (day.minutes >= 180 || day.event_count >= 6)
      return 'bg-emerald-400 border-emerald-300/60';
    if (day.minutes >= 90 || day.event_count >= 3) return 'bg-emerald-500/85 border-emerald-400/50';
    if (day.minutes >= 40 || day.event_count >= 2) return 'bg-emerald-600/70 border-emerald-500/40';
    return 'bg-emerald-800/70 border-emerald-700/40';
  }

  function formatDurationHM(minutes: number): string {
    const rounded = Math.max(0, Math.round(minutes));
    const h = Math.floor(rounded / 60);
    const m = rounded % 60;
    if (h === 0) return `${m}m`;
    if (m === 0) return `${h.toLocaleString()}h`;
    return `${h.toLocaleString()}h ${m}m`;
  }

  function formatShortDateRange(startIso: string, endIso: string): string {
    const fmt = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' });
    const s = new Date(`${startIso}T00:00:00`);
    const e = new Date(`${endIso}T00:00:00`);
    if (isNaN(s.getTime()) || isNaN(e.getTime())) return `${startIso} – ${endIso}`;
    return `${fmt.format(s)} – ${fmt.format(e)}`;
  }

  function formatPeakWindow(
    startHour: number | null | undefined,
    endHour: number | null | undefined
  ): string {
    if (startHour == null || endHour == null) return '—';
    const pad = (h: number) => `${String(h).padStart(2, '0')}:00`;
    return `${pad(startHour)} – ${pad(endHour)}`;
  }

  function formatDelta(
    current: number,
    previous: number,
    changePct: number | null
  ): { text: string; toneClass: string } {
    if (changePct == null) {
      if (current > 0 && previous === 0) {
        return { text: 'Up from 0m', toneClass: 'text-emerald-400' };
      }
      return { text: 'No change', toneClass: 'text-slate-400' };
    }
    if (changePct > 0) {
      return { text: `+${changePct}% vs prev`, toneClass: 'text-emerald-400' };
    }
    if (changePct < 0) {
      return { text: `${changePct}% vs prev`, toneClass: 'text-rose-400' };
    }
    return { text: 'No change', toneClass: 'text-slate-400' };
  }

  function formatPointDelta(deltaPts: number): { text: string; toneClass: string } {
    if (deltaPts > 0) return { text: `+${deltaPts.toFixed(1)}% vs prev`, toneClass: 'text-emerald-400' };
    if (deltaPts < 0) return { text: `${deltaPts.toFixed(1)}% vs prev`, toneClass: 'text-rose-400' };
    return { text: 'No change', toneClass: 'text-slate-400' };
  }

  function isHourInPeakWindow(hour: number, start: number | null, end: number | null): boolean {
    if (start == null || end == null) return false;
    if (start < end) return hour >= start && hour < end;
    return hour >= start || hour < end;
  }

  function scrollPeopleRail(direction: -1 | 1) {
    if (!peopleRailEl) return;
    const distance = Math.max(240, Math.round(peopleRailEl.clientWidth * 0.72));
    peopleRailEl.scrollBy({ left: direction * distance, behavior: 'smooth' });
  }

  function scopeIconName(scope: string): string {
    if (scope === 'movie') return 'movies';
    if (scope === 'tv') return 'tv';
    if (scope === 'anime') return 'anime';
    return 'library';
  }

  $: activeScreenTime = (
    screenTimeRange === '7d'
      ? stats.screen_time.last_7_days
      : stats.screen_time.last_30_days
  ) as ScreenTimePeriodStats;
  $: maxScreenTimeDayMinutes = Math.max(
    1,
    ...(activeScreenTime?.daily_breakdown ?? []).map((d) => d.minutes)
  );
  $: maxScreenTimeHourMinutes = Math.max(
    1,
    ...(activeScreenTime?.hourly_breakdown ?? []).map((h) => h.minutes)
  );
  $: dailyAvgDelta = formatDelta(
    activeScreenTime.daily_average_minutes,
    activeScreenTime.previous_daily_average_minutes,
    activeScreenTime.daily_average_change_pct ?? null
  );
  $: totalDelta = formatDelta(
    activeScreenTime.total_minutes,
    activeScreenTime.previous_total_minutes,
    activeScreenTime.total_change_pct ?? null
  );
  $: wakingDelta = formatPointDelta(activeScreenTime.waking_hours_change_pct);

  const MONTH_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  $: heatmapWeeks = ((): Array<{ monthLabel: string; days: Array<HeatmapDayItem | null> }> => {
    const raw = stats.streaks?.heatmap ?? [];
    if (raw.length === 0) return [];
    const firstDate = new Date(`${raw[0].date}T00:00:00Z`);
    const leadingBlanks = isNaN(firstDate.getTime()) ? 0 : firstDate.getUTCDay();
    const padded: Array<HeatmapDayItem | null> = [
      ...Array<null>(leadingBlanks).fill(null),
      ...raw
    ];
    const cols: Array<{ monthLabel: string; days: Array<HeatmapDayItem | null> }> = [];
    let lastMonth = -1;
    for (let i = 0; i < padded.length; i += 7) {
      const slice = padded.slice(i, i + 7);
      while (slice.length < 7) slice.push(null);
      const firstReal = slice.find((d): d is HeatmapDayItem => d !== null);
      let monthLabel = '';
      if (firstReal) {
        const m = Number(firstReal.date.slice(5, 7)) - 1;
        if (m !== lastMonth && m >= 0 && m < 12) {
          monthLabel = MONTH_SHORT[m];
          lastMonth = m;
        }
      }
      cols.push({ monthLabel, days: slice });
    }
    return cols;
  })();

  function breakdownHref(
    tab: 'genres' | 'studios' | 'networks' | 'decades' | 'countries',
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

  function scopeLabel(scope: string): string {
    if (scope === 'all') return 'Entire Library';
    if (scope === 'movie') return 'Movies';
    if (scope === 'tv') return 'TV Shows';
    if (scope === 'anime') return 'Anime';
    return scope;
  }

  $: activeBreakdowns = getActiveBreakdownItems(stats, breakdownTab);
  $: activePeople = stats.people?.[peopleTab] ?? [];

  onMount(() => {
    mounted = true;
    renderTimelineChart();
    renderSectionPieChart();
    renderRatingDistChart();
    renderBreakdownChart();
  });

  onDestroy(destroyCharts);
</script>

<!-- Top KPI Summary Cards -->
<div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
  <div class="glass-card p-6 space-y-1.5">
    <span class="bento-label text-indigo-400">Total Watch Time</span>
    <div class="text-2xl font-extrabold text-white font-mono">
      {stats.watch_time.total_hours.toLocaleString()} h
    </div>
    <p class="text-xs text-slate-400 font-mono">
      {stats.watch_time.total_days} days · {stats.watch_time.total_events.toLocaleString()} plays
    </p>
  </div>

  <div class="glass-card p-6 space-y-1.5">
    <span class="bento-label text-emerald-400">Recent Activity</span>
    <div class="text-2xl font-extrabold text-white font-mono">
      {(stats.watch_time.this_month_minutes / 60).toFixed(1)} h
      <span class="text-xs font-sans font-normal text-slate-400">this month</span>
    </div>
    <p class="text-xs text-slate-400 font-mono">
      {(stats.watch_time.this_week_minutes / 60).toFixed(1)} h week · {(stats.watch_time.this_year_minutes / 60).toFixed(1)} h year
    </p>
  </div>

  <div class="glass-card p-6 space-y-1.5">
    <span class="bento-label text-amber-400">Average Rating</span>
    <div class="text-2xl font-extrabold text-white font-mono">
      {stats.ratings.overall_average != null ? `★ ${stats.ratings.overall_average.toFixed(2)}` : '—'}
    </div>
    <p class="text-xs text-slate-400">
      {stats.ratings.total_ratings} total ({stats.ratings.title_ratings_count} titles, {stats.ratings.episode_ratings_count} eps)
    </p>
  </div>

  <div class="glass-card p-6 space-y-1.5">
    <span class="bento-label text-sky-400">Watch Streaks</span>
    <div class="text-2xl font-extrabold text-white font-mono">
      {stats.streaks.current_streak_days} {stats.streaks.current_streak_days === 1 ? 'day' : 'days'}
    </div>
    <p class="text-xs text-slate-400 font-mono">
      Longest: {stats.streaks.longest_streak_days}d · {stats.streaks.total_active_days} active days
    </p>
  </div>
</div>

<!-- This Month & All Time Activity Summary (Screenshot 4 inspiration) -->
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
            {formatDurationHM(panel.data.minutes)}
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
        <div class="glass-inset p-3 flex items-center gap-2.5">
          <Icon name="tv" className="w-4 h-4 text-indigo-400 shrink-0" />
          <div class="min-w-0">
            <div class="text-sm font-bold text-white font-mono leading-tight">
              {panel.data.episodes.toLocaleString()}
            </div>
            <div class="text-[11px] text-slate-400">Episodes</div>
          </div>
        </div>

        <div class="glass-inset p-3 flex items-center gap-2.5">
          <Icon name="monitor" className="w-4 h-4 text-indigo-300 shrink-0" />
          <div class="min-w-0">
            <div class="text-sm font-bold text-white font-mono leading-tight">
              {panel.data.shows.toLocaleString()}
            </div>
            <div class="text-[11px] text-slate-400">TV Shows</div>
          </div>
        </div>

        <div class="glass-inset p-3 flex items-center gap-2.5">
          <Icon name="movies" className="w-4 h-4 text-emerald-400 shrink-0" />
          <div class="min-w-0">
            <div class="text-sm font-bold text-white font-mono leading-tight">
              {panel.data.movies.toLocaleString()}
            </div>
            <div class="text-[11px] text-slate-400">Movies</div>
          </div>
        </div>

        <div class="glass-inset p-3 flex items-center gap-2.5">
          <Icon name="anime" className="w-4 h-4 text-sky-400 shrink-0" />
          <div class="min-w-0">
            <div class="text-sm font-bold text-white font-mono leading-tight">
              {panel.data.anime.toLocaleString()}
            </div>
            <div class="text-[11px] text-slate-400">Anime</div>
          </div>
        </div>

        <div class="glass-inset p-3 flex items-center gap-2.5">
          <Icon name="play" className="w-4 h-4 text-slate-300 shrink-0" />
          <div class="min-w-0">
            <div class="text-sm font-bold text-white font-mono leading-tight">
              {panel.data.plays.toLocaleString()}
            </div>
            <div class="text-[11px] text-slate-400">Plays</div>
          </div>
        </div>

        <div class="glass-inset p-3 flex items-center gap-2.5">
          <Icon name="star" className="w-4 h-4 text-amber-400 shrink-0" />
          <div class="min-w-0">
            <div class="text-sm font-bold text-white font-mono leading-tight">
              {panel.data.ratings.toLocaleString()}
            </div>
            <div class="text-[11px] text-slate-400">Ratings</div>
          </div>
        </div>
      </div>
    </div>
  {/each}
</div>

<!-- Screen Time Section (Screenshot 4 inspiration) -->
<div class="glass-card p-6 space-y-4">
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
    <div class="flex flex-wrap items-center gap-2.5">
      <h2 class="text-base font-bold text-white">Screen Time</h2>
      <span class="meta-chip font-mono !text-[11px] !py-0.5 text-slate-400">
        {formatShortDateRange(activeScreenTime.start_date, activeScreenTime.end_date)}
      </span>
    </div>

    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start">
      {#each [
        { id: '7d', label: '7 Days' },
        { id: '30d', label: '30 Days' }
      ] as rng (rng.id)}
        <button
          type="button"
          on:click={() => (screenTimeRange = rng.id as '7d' | '30d')}
          class="px-3 py-1 rounded-[10px] text-xs font-semibold transition-all {screenTimeRange === rng.id
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {rng.label}
        </button>
      {/each}
    </div>
  </div>

  <div class="grid grid-cols-2 md:grid-cols-6 lg:grid-cols-12 gap-3">
    <!-- 1. Daily Breakdown -->
    <div class="glass-inset p-4 col-span-2 md:col-span-3 lg:col-span-3 flex flex-col justify-between gap-3 min-h-[132px]">
      <span class="text-xs font-semibold text-slate-300">Daily Breakdown</span>
      {#if activeScreenTime.total_minutes === 0}
        <div class="flex-1 flex items-center justify-center text-xs text-slate-500 text-center">
          No screen time this period
        </div>
      {:else}
        <div class="space-y-1.5">
          <div class="h-14 flex items-end gap-1">
            {#each activeScreenTime.daily_breakdown as day (day.date)}
              {@const pct = day.minutes > 0 ? Math.max(12, Math.round((day.minutes / maxScreenTimeDayMinutes) * 100)) : 4}
              <div
                title={`${day.date} (${day.weekday}): ${formatDurationHM(day.minutes)} (${day.event_count} ${day.event_count === 1 ? 'play' : 'plays'})`}
                class="flex-1 h-full flex items-end"
              >
                <div
                  style="height: {pct}%"
                  class="w-full rounded-t-[3px] transition-all {day.minutes > 0
                    ? 'bg-indigo-400/90'
                    : 'bg-slate-300/40 dark:bg-white/[0.06]'}"
                ></div>
              </div>
            {/each}
          </div>
          {#if screenTimeRange === '7d'}
            <div class="flex items-center gap-1 text-[9px] font-mono text-slate-500">
              {#each activeScreenTime.daily_breakdown as day (day.date)}
                <span class="flex-1 text-center truncate">{day.weekday.slice(0, 2)}</span>
              {/each}
            </div>
          {:else}
            <div class="flex items-center justify-between text-[9px] font-mono text-slate-500">
              <span>{activeScreenTime.start_date.slice(5)}</span>
              <span>{activeScreenTime.end_date.slice(5)}</span>
            </div>
          {/if}
        </div>
      {/if}
    </div>

    <!-- 2. Daily Average -->
    <div class="glass-inset p-4 col-span-1 md:col-span-3 lg:col-span-2 flex flex-col justify-between gap-2 min-h-[132px]">
      <span class="text-xs font-semibold text-slate-300">Daily Average</span>
      <div class="text-2xl font-extrabold text-white font-mono">
        {formatDurationHM(Math.round(activeScreenTime.daily_average_minutes))}
      </div>
      <span class="text-[11px] font-medium {dailyAvgDelta.toneClass}">
        {dailyAvgDelta.text}
      </span>
    </div>

    <!-- 3. Peak Hours -->
    <div class="glass-inset p-4 col-span-2 md:col-span-6 lg:col-span-3 flex flex-col justify-between gap-3 min-h-[132px]">
      <div class="flex items-center justify-between gap-2">
        <span class="text-xs font-semibold text-slate-300">Peak Hours</span>
        {#if activeScreenTime.peak_hour_start != null}
          <span class="text-xs font-mono font-bold text-indigo-300">
            {formatPeakWindow(activeScreenTime.peak_hour_start, activeScreenTime.peak_hour_end)}
          </span>
        {/if}
      </div>
      {#if activeScreenTime.total_minutes === 0}
        <div class="flex-1 flex items-center justify-center text-xs text-slate-500 text-center">
          No screen time this period
        </div>
      {:else}
        <div class="space-y-1.5">
          <div class="h-14 flex items-end gap-[2px]">
            {#each activeScreenTime.hourly_breakdown as hb (hb.hour)}
              {@const pct = hb.minutes > 0 ? Math.max(12, Math.round((hb.minutes / maxScreenTimeHourMinutes) * 100)) : 5}
              {@const isPeak = isHourInPeakWindow(
                hb.hour,
                activeScreenTime.peak_hour_start ?? null,
                activeScreenTime.peak_hour_end ?? null
              )}
              <div
                title={`${String(hb.hour).padStart(2, '0')}:00 — ${formatDurationHM(hb.minutes)} (${hb.event_count} ${hb.event_count === 1 ? 'play' : 'plays'})`}
                class="flex-1 h-full flex items-end"
              >
                <div
                  style="height: {pct}%"
                  class="w-full rounded-t-[2px] {hb.minutes > 0
                    ? isPeak
                      ? 'bg-emerald-400'
                      : 'bg-indigo-400/55'
                    : 'bg-slate-300/35 dark:bg-white/[0.05]'}"
                ></div>
              </div>
            {/each}
          </div>
          <div class="flex items-center justify-between text-[9px] font-mono text-slate-500">
            <span>00h</span>
            <span>06h</span>
            <span>12h</span>
            <span>18h</span>
            <span>23h</span>
          </div>
        </div>
      {/if}
    </div>

    <!-- 4. Total -->
    <div class="glass-inset p-4 col-span-1 md:col-span-3 lg:col-span-2 flex flex-col justify-between gap-2 min-h-[132px]">
      <span class="text-xs font-semibold text-slate-300">Total</span>
      <div class="text-2xl font-extrabold text-white font-mono">
        {formatDurationHM(activeScreenTime.total_minutes)}
      </div>
      <span class="text-[11px] font-medium {totalDelta.toneClass}">
        {totalDelta.text}
      </span>
    </div>

    <!-- 5. Waking Hours -->
    <div class="glass-inset p-4 col-span-2 md:col-span-3 lg:col-span-2 flex flex-col justify-between gap-2 min-h-[132px]">
      <span class="text-xs font-semibold text-slate-300">Waking Hours</span>
      <div class="text-2xl font-extrabold text-white font-mono">
        {activeScreenTime.waking_hours_pct}%
      </div>
      <span class="text-[11px] font-medium {wakingDelta.toneClass}">
        {wakingDelta.text}
      </span>
    </div>
  </div>
</div>

<!-- Section Watch Time Cards & Doughnut Chart -->
<div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
  <div class="lg:col-span-2 glass-card p-6 space-y-4">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <h2 class="text-base font-bold text-white">Watch Time Timeline</h2>
      <div class="glass-inset p-1 inline-flex items-center gap-1 self-start">
        {#each [
          { id: 'week', label: 'By Week' },
          { id: 'month', label: 'By Month' },
          { id: 'year', label: 'By Year' }
        ] as g (g.id)}
          <button
            type="button"
            on:click={() => handleGrainChange(g.id as 'week' | 'month' | 'year')}
            class="px-3 py-1 rounded-[10px] text-xs font-semibold transition-all {timeGrain === g.id
              ? 'glass-control-active'
              : 'text-slate-400 hover:text-white'}"
          >
            {g.label}
          </button>
        {/each}
      </div>
    </div>
    <div class="h-64 w-full">
      <canvas bind:this={timelineCanvas}></canvas>
    </div>
  </div>

  <div class="glass-card p-6 flex flex-col justify-between space-y-4">
    <h2 class="text-base font-bold text-white">Watch Time by Section</h2>
    <div class="h-48 w-full">
      <canvas bind:this={sectionPieCanvas}></canvas>
    </div>
    <div class="grid grid-cols-3 gap-2 pt-2 border-t border-white/[0.07] text-center">
      {#each stats.watch_time?.per_section ?? [] as sec (sec.section)}
        <div class="glass-inset p-2">
          <div class="text-[10px] font-bold uppercase text-slate-400">{sec.section}</div>
          <div class="text-sm font-bold text-white font-mono mt-0.5">{sec.hours}h</div>
          <div class="text-[10px] text-slate-500">{sec.distinct_titles} titles</div>
        </div>
      {/each}
    </div>
  </div>
</div>

<!-- Streaks & 365-Day Activity Heatmap -->
<div class="glass-card p-6 space-y-4">
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
    <h2 class="text-base font-bold text-white">Activity Heatmap (Last 365 Days)</h2>
    <div class="flex items-center gap-1.5 text-[11px] text-slate-400">
      <span>Less</span>
      <span class="w-3 h-3 rounded-[2px] bg-slate-200/80 dark:bg-white/[0.04] border border-slate-300/60 dark:border-white/[0.06] inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-800/70 inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-600/70 inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-500/85 inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-400 inline-block"></span>
      <span>More</span>
    </div>
  </div>
  <div class="overflow-x-auto pb-1 select-none">
    <div class="inline-flex gap-2 min-w-[680px]">
      <div class="flex flex-col justify-between pt-5 pb-0.5 text-[10px] font-mono text-slate-500 shrink-0 select-none">
        <span></span>
        <span>Mon</span>
        <span></span>
        <span>Wed</span>
        <span></span>
        <span>Fri</span>
        <span></span>
      </div>
      <div class="flex gap-1">
        {#each heatmapWeeks as col, cIdx (cIdx)}
          <div class="flex flex-col gap-1">
            <span class="h-4 text-[10px] font-mono text-slate-400 leading-none whitespace-nowrap">
              {col.monthLabel}
            </span>
            {#each col.days as day, rIdx (day?.date ?? `${cIdx}-${rIdx}`)}
              {#if day}
                <div
                  title={`${day.date}: ${day.event_count} ${day.event_count === 1 ? 'play' : 'plays'} (${day.minutes} min)`}
                  class="w-3 h-3 rounded-[3px] border {heatmapColorClass(day)}"
                ></div>
              {:else}
                <div class="w-3 h-3 {heatmapColorClass(null)}" aria-hidden="true"></div>
              {/if}
            {/each}
          </div>
        {/each}
      </div>
    </div>
  </div>
</div>

<!-- Rating Distribution & Provider Comparisons -->
<div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
  <div class="glass-card p-6 space-y-4">
    <h2 class="text-base font-bold text-white">Rating Distribution (1–10)</h2>
    <div class="h-64 w-full">
      <canvas bind:this={ratingDistCanvas}></canvas>
    </div>
  </div>

  <div class="glass-card p-6 space-y-4">
    <h2 class="text-base font-bold text-white">Your Ratings vs. Community Averages</h2>
    <div class="space-y-3">
      {#each stats.ratings?.provider_comparisons ?? [] as comp (comp.provider)}
        <div class="glass-inset p-4 flex items-center justify-between gap-4">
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
            <div class="flex items-center gap-4 text-right shrink-0">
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
    <div class="glass-inset p-1 inline-flex items-center gap-1 overflow-x-auto no-scrollbar max-w-full">
      {#each [
        { id: 'genres', label: 'Genres' },
        { id: 'studios', label: 'Anime Studios' },
        { id: 'networks', label: 'TV Networks' },
        { id: 'decades', label: 'Decades' },
        { id: 'countries', label: 'Countries' }
      ] as tab (tab.id)}
        <button
          type="button"
          on:click={() => handleBreakdownTabChange(tab.id as any)}
          class="shrink-0 whitespace-nowrap px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all {breakdownTab === tab.id
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {tab.label}
        </button>
      {/each}
    </div>
  </div>

  {#if activeBreakdowns.length === 0}
    <p class="text-xs text-slate-500 py-8 text-center">No watch data recorded for this breakdown yet.</p>
  {:else}
    <div class="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
      <div class="h-72 w-full">
        <canvas bind:this={breakdownCanvas}></canvas>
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

<!-- Completion & Drop Rates -->
<div class="glass-card p-6 space-y-4">
  <h2 class="text-base font-bold text-white">Completion & Drop Rates</h2>
  <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
    {#each stats.completion ?? [] as item (item.scope)}
      {@const totalCount = Math.max(1, item.total)}
      {@const completedPct = (item.completed / totalCount) * 100}
      {@const watchingPct = (item.watching / totalCount) * 100}
      {@const planPct = (item.plan_to_watch / totalCount) * 100}
      {@const droppedPct = (item.dropped / totalCount) * 100}
      <div class="glass-inset p-4 space-y-3.5">
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 min-w-0">
            <Icon name={scopeIconName(item.scope)} className="w-4 h-4 text-indigo-400 shrink-0" />
            <span class="text-xs font-bold uppercase tracking-wider text-white truncate">
              {scopeLabel(item.scope)}
            </span>
          </div>
          <span class="meta-chip !px-2 !py-0.5 !text-[10px] font-mono shrink-0">
            {item.total} {item.total === 1 ? 'title' : 'titles'}
          </span>
        </div>

        <!-- Multi-segment stacked status bar -->
        <div
          class="h-2.5 w-full rounded-full overflow-hidden flex bg-slate-200/80 dark:bg-white/[0.06]"
          aria-label={`${scopeLabel(item.scope)} status distribution`}
        >
          {#if item.total > 0}
            {#if item.completed > 0}
              <div
                style="width: {completedPct}%"
                title={`Completed: ${item.completed}`}
                class="h-full bg-emerald-400"
              ></div>
            {/if}
            {#if item.watching > 0}
              <div
                style="width: {watchingPct}%"
                title={`Watching: ${item.watching}`}
                class="h-full bg-amber-400"
              ></div>
            {/if}
            {#if item.plan_to_watch > 0}
              <div
                style="width: {planPct}%"
                title={`Plan to Watch: ${item.plan_to_watch}`}
                class="h-full bg-sky-400"
              ></div>
            {/if}
            {#if item.dropped > 0}
              <div
                style="width: {droppedPct}%"
                title={`Dropped: ${item.dropped}`}
                class="h-full bg-rose-400"
              ></div>
            {/if}
          {/if}
        </div>

        <div class="grid grid-cols-2 gap-3 pt-0.5">
          <div>
            <div class="text-[10px] uppercase tracking-wider text-slate-400">Completion</div>
            <div class="text-lg font-extrabold font-mono text-emerald-400 leading-tight mt-0.5">
              {item.completion_rate}%
            </div>
          </div>
          <div>
            <div class="text-[10px] uppercase tracking-wider text-slate-400">Drop</div>
            <div class="text-lg font-extrabold font-mono text-rose-400 leading-tight mt-0.5">
              {item.drop_rate}%
            </div>
          </div>
        </div>

        <div class="grid grid-cols-2 gap-x-3 gap-y-1.5 text-[11px] pt-2.5 border-t border-white/[0.07]">
          <div class="flex items-center justify-between gap-1.5">
            <span class="inline-flex items-center gap-1.5 text-slate-300">
              <span class="w-2 h-2 rounded-full bg-emerald-400 shrink-0"></span>
              <span>Completed</span>
            </span>
            <span class="font-mono font-bold text-white">{item.completed}</span>
          </div>
          <div class="flex items-center justify-between gap-1.5">
            <span class="inline-flex items-center gap-1.5 text-slate-300">
              <span class="w-2 h-2 rounded-full bg-amber-400 shrink-0"></span>
              <span>Watching</span>
            </span>
            <span class="font-mono font-bold text-white">{item.watching}</span>
          </div>
          <div class="flex items-center justify-between gap-1.5">
            <span class="inline-flex items-center gap-1.5 text-slate-300">
              <span class="w-2 h-2 rounded-full bg-sky-400 shrink-0"></span>
              <span>Plan</span>
            </span>
            <span class="font-mono font-bold text-white">{item.plan_to_watch}</span>
          </div>
          <div class="flex items-center justify-between gap-1.5">
            <span class="inline-flex items-center gap-1.5 text-slate-300">
              <span class="w-2 h-2 rounded-full bg-rose-400 shrink-0"></span>
              <span>Dropped</span>
            </span>
            <span class="font-mono font-bold text-white">{item.dropped}</span>
          </div>
        </div>
      </div>
    {/each}
  </div>
</div>

<!-- Most-Watched Cast & Crew (Horizontal Portrait Rail) -->
<div class="glass-card p-6 space-y-4">
  <div class="flex flex-wrap items-center justify-between gap-3">
    <h2 class="text-base font-bold text-white">Most-Watched Cast & Crew</h2>
    <div class="flex items-center gap-2">
      {#if activePeople.length > 0}
        <div class="hidden sm:inline-flex items-center gap-1">
          <button
            type="button"
            on:click={() => scrollPeopleRail(-1)}
            aria-label="Scroll cast and crew left"
            class="glass-control !h-8 !w-8 !px-0"
          >
            <Icon name="chevron-left" className="w-4 h-4" />
          </button>
          <button
            type="button"
            on:click={() => scrollPeopleRail(1)}
            aria-label="Scroll cast and crew right"
            class="glass-control !h-8 !w-8 !px-0"
          >
            <Icon name="chevron-right" className="w-4 h-4" />
          </button>
        </div>
      {/if}

      <div class="glass-inset p-1 inline-flex items-center gap-1">
        <button
          type="button"
          on:click={() => (peopleTab = 'actors')}
          class="px-3.5 py-1 rounded-[10px] text-xs font-semibold transition-all {peopleTab === 'actors'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          Actors ({stats.people?.actors?.length ?? 0})
        </button>
        <button
          type="button"
          on:click={() => (peopleTab = 'directors')}
          class="px-3.5 py-1 rounded-[10px] text-xs font-semibold transition-all {peopleTab === 'directors'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          Directors ({stats.people?.directors?.length ?? 0})
        </button>
      </div>
    </div>
  </div>

  {#if activePeople.length === 0}
    <p class="text-xs text-slate-500 py-6 text-center">No {peopleTab} recorded in your watch history yet.</p>
  {:else}
    <div
      bind:this={peopleRailEl}
      class="flex gap-3.5 overflow-x-auto pb-2 snap-x snap-mandatory scroll-smooth no-scrollbar"
    >
      {#each activePeople as person, idx (person.name)}
        <svelte:element
          this={person.person_id ? 'a' : 'div'}
          href={person.person_id ? `/actors/${person.person_id}` : undefined}
          class="w-[152px] sm:w-[168px] shrink-0 snap-start glass-card-interactive !rounded-[14px] overflow-hidden flex flex-col group hover:-translate-y-0.5"
        >
          <div class="aspect-[3/4] bg-[#080a12] relative overflow-hidden">
            {#if tmdbImageUrl(person.profile_path, 'w300')}
              <img
                src={tmdbImageUrl(person.profile_path, 'w300')}
                alt={person.name}
                loading="lazy"
                class="w-full h-full object-cover transform-gpu will-change-transform transition-transform duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] group-hover:scale-[1.05]"
              />
            {:else}
              <div class="w-full h-full flex flex-col items-center justify-center gap-1.5 text-slate-500 bg-gradient-to-br from-indigo-950/40 via-[#0d111e] to-[#080a12]">
                <Icon name="user" className="w-7 h-7 opacity-60" />
                <span class="text-[10px] font-mono">No Photo</span>
              </div>
            {/if}
            <div class="absolute inset-0 bg-gradient-to-t from-[#05060b]/85 via-transparent to-transparent pointer-events-none"></div>
            <span
              data-on-dark
              class="absolute bottom-2 left-2 h-6 px-2 rounded-full bg-[#06070b]/85 border border-white/15 inline-flex items-center text-[10px] font-mono font-bold text-slate-100 leading-none"
            >
              #{idx + 1}
            </span>
          </div>

          <div class="p-3 space-y-1 flex-1 flex flex-col justify-between">
            <p class="text-xs font-bold text-white group-hover:text-indigo-300 transition-colors truncate">
              {person.name}
            </p>
            <div class="space-y-0.5">
              <p class="text-xs text-indigo-400 font-mono font-bold">
                {person.hours} h
              </p>
              <p class="text-[10px] text-slate-400 font-mono truncate">
                {person.title_count} {person.title_count === 1 ? 'title' : 'titles'} · {person.event_count} {person.event_count === 1 ? 'play' : 'plays'}
              </p>
            </div>
          </div>
        </svelte:element>
      {/each}
    </div>
  {/if}
</div>
