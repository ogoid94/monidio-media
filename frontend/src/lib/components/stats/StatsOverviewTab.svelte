<script lang="ts">
  import { onMount, onDestroy, tick } from 'svelte';
  import { Chart, registerables } from 'chart.js';
  import type { StatsResponse, BreakdownItem, HeatmapDayItem } from '$lib/api';
  import { tmdbImageUrl } from '$lib/utils/media';
  import { resolvedTheme } from '$lib/stores/theme';
  import Icon from '$lib/components/navigation/Icons.svelte';

  Chart.register(...registerables);

  export let stats: StatsResponse;

  let timeGrain: 'week' | 'month' | 'year' = 'month';
  let breakdownTab: 'genres' | 'studios' | 'networks' | 'decades' | 'countries' = 'genres';
  let peopleTab: 'actors' | 'directors' = 'actors';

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
    if (day.event_count <= 0) return 'bg-white/[0.04] border-white/[0.06]';
    if (day.minutes >= 180 || day.event_count >= 6)
      return 'bg-emerald-400 border-emerald-300/60';
    if (day.minutes >= 90 || day.event_count >= 3) return 'bg-emerald-500/85 border-emerald-400/50';
    if (day.minutes >= 40 || day.event_count >= 2) return 'bg-emerald-600/70 border-emerald-500/40';
    return 'bg-emerald-800/70 border-emerald-700/40';
  }

  let selectedHeatmapDay: HeatmapDayItem | null = null;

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

<!-- Section Watch Time Cards & Doughnut Chart -->
<div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
  <div class="lg:col-span-2 glass-card p-6 space-y-4">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
      <div>
        <h2 class="text-base font-bold text-white">Watch Time Timeline</h2>
        <p class="text-xs text-slate-400">Hours watched across Movies, TV Shows, and Anime</p>
      </div>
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
    <div>
      <h2 class="text-base font-bold text-white">Watch Time by Section</h2>
      <p class="text-xs text-slate-400">Every play event counted (incl. rewatches)</p>
    </div>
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
    <div>
      <h2 class="text-base font-bold text-white">Activity Heatmap (Last 365 Days)</h2>
      <p class="text-xs text-slate-400">
        Daily watch activity in {stats.timezone}
        {#if stats.streaks.longest_streak_start && stats.streaks.longest_streak_end}
          · Best streak: {stats.streaks.longest_streak_days} days ({stats.streaks.longest_streak_start} to {stats.streaks.longest_streak_end})
        {/if}
      </p>
    </div>
    <div class="flex items-center gap-1.5 text-[11px] text-slate-400">
      <span>Less</span>
      <span class="w-3 h-3 rounded-[2px] bg-white/[0.04] border border-white/[0.06] inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-800/70 inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-600/70 inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-500/85 inline-block"></span>
      <span class="w-3 h-3 rounded-[2px] bg-emerald-400 inline-block"></span>
      <span>More</span>
    </div>
  </div>
  <div class="overflow-x-auto pb-2">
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
                <button
                  type="button"
                  on:mouseenter={() => (selectedHeatmapDay = day)}
                  on:focus={() => (selectedHeatmapDay = day)}
                  on:click={() => (selectedHeatmapDay = day)}
                  aria-label={`${day.date}: ${day.event_count} plays (${day.minutes} min)`}
                  class="w-3 h-3 rounded-[3px] border transition-transform hover:scale-125 focus:outline-none focus:ring-1 focus:ring-emerald-400 {heatmapColorClass(day)} {selectedHeatmapDay?.date === day.date ? 'ring-1 ring-white' : ''}"
                ></button>
              {:else}
                <div class="w-3 h-3 {heatmapColorClass(null)}" aria-hidden="true"></div>
              {/if}
            {/each}
          </div>
        {/each}
      </div>
    </div>
  </div>
  <div class="text-[11px] font-mono text-slate-400 pt-1 border-t border-white/[0.06] flex items-center justify-between">
    {#if selectedHeatmapDay}
      <span>
        <strong class="text-slate-200">{selectedHeatmapDay.date}</strong> · {selectedHeatmapDay.event_count} {selectedHeatmapDay.event_count === 1 ? 'play' : 'plays'} ({selectedHeatmapDay.minutes} min)
      </span>
    {:else}
      <span class="text-slate-500">Hover or tap any square to inspect daily activity.</span>
    {/if}
  </div>
</div>

<!-- Rating Distribution & Provider Comparisons -->
<div class="grid grid-cols-1 lg:grid-cols-2 gap-6">
  <div class="glass-card p-6 space-y-4">
    <div>
      <h2 class="text-base font-bold text-white">Rating Distribution (1–10)</h2>
      <p class="text-xs text-slate-400">
        Breakdown of your {stats.ratings.total_ratings} ratings across Movies, TV, and Anime
      </p>
    </div>
    <div class="h-64 w-full">
      <canvas bind:this={ratingDistCanvas}></canvas>
    </div>
  </div>

  <div class="glass-card p-6 space-y-4">
    <div>
      <h2 class="text-base font-bold text-white">Your Ratings vs. Community Averages</h2>
      <p class="text-xs text-slate-400">
        Comparison across shared titles and episodes on a 10-point scale
      </p>
    </div>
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
    <div>
      <h2 class="text-base font-bold text-white">Catalog Breakdowns</h2>
      <p class="text-xs text-slate-400">Ranked by watch time across your watched history</p>
    </div>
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
  <div>
    <h2 class="text-base font-bold text-white">Completion & Drop Rates</h2>
    <p class="text-xs text-slate-400">Library status distribution across sections</p>
  </div>
  <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
    {#each stats.completion ?? [] as item (item.scope)}
      <div class="glass-inset p-4 space-y-3">
        <div class="flex items-center justify-between">
          <span class="text-xs font-bold uppercase tracking-wider text-white">{scopeLabel(item.scope)}</span>
          <span class="text-xs font-mono text-slate-400">{item.total} titles</span>
        </div>
        <div class="flex items-center justify-between text-xs">
          <div>
            <span class="text-slate-400">Completion:</span>
            <span class="font-mono font-bold text-emerald-400 ml-1">{item.completion_rate}%</span>
          </div>
          <div>
            <span class="text-slate-400">Drop:</span>
            <span class="font-mono font-bold text-rose-400 ml-1">{item.drop_rate}%</span>
          </div>
        </div>
        <div class="grid grid-cols-2 gap-1.5 text-[11px] pt-1 border-t border-white/[0.07]">
          <div class="text-amber-300">Watching: <span class="font-mono font-bold">{item.watching}</span></div>
          <div class="text-emerald-300">Completed: <span class="font-mono font-bold">{item.completed}</span></div>
          <div class="text-cyan-300">Plan: <span class="font-mono font-bold">{item.plan_to_watch}</span></div>
          <div class="text-rose-300">Dropped: <span class="font-mono font-bold">{item.dropped}</span></div>
        </div>
      </div>
    {/each}
  </div>
</div>

<!-- Most-Watched Actors & Directors -->
<div class="glass-card p-6 space-y-4">
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
    <div>
      <h2 class="text-base font-bold text-white">Most-Watched Cast & Crew</h2>
      <p class="text-xs text-slate-400">Top actors and directors across your watched Movies and TV Shows</p>
    </div>
    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start">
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

  {#if activePeople.length === 0}
    <p class="text-xs text-slate-500 py-6 text-center">No {peopleTab} recorded in your watch history yet.</p>
  {:else}
    <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
      {#each activePeople as person, idx (person.name)}
        <svelte:element
          this={person.person_id ? 'a' : 'div'}
          href={person.person_id ? `/actors/${person.person_id}` : undefined}
          class="group glass-inset p-3 hover:border-indigo-400/40 transition-colors flex items-center gap-3"
        >
          {#if tmdbImageUrl(person.profile_path, 'w200')}
            <img
              src={tmdbImageUrl(person.profile_path, 'w200')}
              alt={person.name}
              class="w-11 h-14 rounded-[8px] object-cover border border-white/10 shrink-0"
              loading="lazy"
            />
          {:else}
            <div class="w-11 h-14 rounded-[8px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] font-mono text-slate-500 shrink-0">
              #{idx + 1}
            </div>
          {/if}
          <div class="min-w-0 flex-1">
            <p class="text-xs font-bold text-white group-hover:text-indigo-300 transition-colors truncate">{person.name}</p>
            <p class="text-[11px] text-indigo-400 font-mono font-semibold mt-0.5">
              {person.hours} h · {person.title_count} {person.title_count === 1 ? 'title' : 'titles'}
            </p>
            <p class="text-[10px] text-slate-500">
              {person.event_count} {person.event_count === 1 ? 'play' : 'plays'}
            </p>
          </div>
        </svelte:element>
      {/each}
    </div>
  {/if}
</div>
