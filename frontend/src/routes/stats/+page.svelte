<script lang="ts">
  import { onMount, onDestroy, tick } from 'svelte';
  import { Chart, registerables } from 'chart.js';
  import {
    api,
    type StatsResponse,
    type BreakdownItem,
    type HeatmapDayItem,
    type RecapTopTitleItem
  } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';

  Chart.register(...registerables);

  let stats: StatsResponse | null = null;
  let loading = true;
  let loadingRecap = false;
  let error: string | null = null;

  let activeTab: 'overview' | 'recap' = 'overview';
  let timeGrain: 'week' | 'month' | 'year' = 'month';
  let breakdownTab: 'genres' | 'studios' | 'networks' | 'decades' | 'countries' = 'genres';
  let peopleTab: 'actors' | 'directors' = 'actors';
  let selectedRecapYear: number | null = null;

  // Chart.js canvas bindings and instances
  let timelineCanvas: HTMLCanvasElement;
  let sectionPieCanvas: HTMLCanvasElement;
  let ratingDistCanvas: HTMLCanvasElement;
  let breakdownCanvas: HTMLCanvasElement;
  let recapMonthlyCanvas: HTMLCanvasElement;

  let timelineChart: Chart | null = null;
  let sectionPieChart: Chart | null = null;
  let ratingDistChart: Chart | null = null;
  let breakdownChart: Chart | null = null;
  let recapMonthlyChart: Chart | null = null;

  const COLOR_MOVIES = 'rgba(52, 211, 153, 0.85)'; // #34d399
  const COLOR_TV = 'rgba(129, 140, 248, 0.85)'; // #818cf8
  const COLOR_ANIME = 'rgba(56, 189, 248, 0.85)'; // #38bdf8
  const COLOR_GRID = 'rgba(255, 255, 255, 0.06)';
  const COLOR_TICK = '#94a3b8';
  const COLOR_LEGEND = '#cbd5e1';

  function destroyCharts() {
    timelineChart?.destroy();
    sectionPieChart?.destroy();
    ratingDistChart?.destroy();
    breakdownChart?.destroy();
    recapMonthlyChart?.destroy();
    timelineChart = null;
    sectionPieChart = null;
    ratingDistChart = null;
    breakdownChart = null;
    recapMonthlyChart = null;
  }

  async function loadStats(year?: number | null) {
    if (year != null && stats != null) {
      loadingRecap = true;
    } else {
      loading = true;
    }
    error = null;

    try {
      const { data, error: apiErr } = await api.GET('/api/v1/stats', {
        params: {
          query: year != null ? { year } : undefined
        }
      });

      if (apiErr || !data) {
        error = 'Failed to load statistics.';
        return;
      }

      stats = data;
      selectedRecapYear = data.recap?.year ?? null;
      // Leave the skeleton state before awaiting tick() so the canvases exist in the DOM.
      loading = false;
      loadingRecap = false;
      await tick();
      renderActiveCharts();
    } catch {
      error = 'Network error while loading statistics.';
    } finally {
      loading = false;
      loadingRecap = false;
    }
  }

  function renderActiveCharts() {
    if (!stats) return;
    if (activeTab === 'overview') {
      renderTimelineChart();
      renderSectionPieChart();
      renderRatingDistChart();
      renderBreakdownChart();
    } else {
      renderRecapMonthlyChart();
    }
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

    const labels = series.map((b) => b.period);
    const movieHours = series.map((b) => +(b.movie_minutes / 60).toFixed(1));
    const tvHours = series.map((b) => +(b.tv_minutes / 60).toFixed(1));
    const animeHours = series.map((b) => +(b.anime_minutes / 60).toFixed(1));

    timelineChart = new Chart(timelineCanvas, {
      type: 'bar',
      data: {
        labels,
        datasets: [
          {
            label: 'Movies (h)',
            data: movieHours,
            backgroundColor: COLOR_MOVIES,
            borderRadius: 4
          },
          {
            label: 'TV Shows (h)',
            data: tvHours,
            backgroundColor: COLOR_TV,
            borderRadius: 4
          },
          {
            label: 'Anime (h)',
            data: animeHours,
            backgroundColor: COLOR_ANIME,
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: {
            stacked: true,
            ticks: { color: COLOR_TICK, font: { size: 11 } },
            grid: { color: COLOR_GRID }
          },
          y: {
            stacked: true,
            beginAtZero: true,
            ticks: { color: COLOR_TICK, font: { size: 11 } },
            grid: { color: COLOR_GRID }
          }
        },
        plugins: {
          legend: {
            labels: { color: COLOR_LEGEND, font: { size: 11 } }
          }
        }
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
            borderColor: 'rgba(11, 14, 24, 0.9)',
            borderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: 'bottom',
            labels: { color: COLOR_LEGEND, font: { size: 11 }, padding: 14 }
          }
        }
      }
    });
  }

  function renderRatingDistChart() {
    if (!stats || !ratingDistCanvas) return;
    ratingDistChart?.destroy();

    const dist = stats.ratings?.distribution ?? [];
    const labels = dist.map((d) => `${d.rating} ★`);

    ratingDistChart = new Chart(ratingDistCanvas, {
      type: 'bar',
      data: {
        labels,
        datasets: [
          {
            label: 'Movies',
            data: dist.map((d) => d.movie_count),
            backgroundColor: COLOR_MOVIES,
            borderRadius: 4
          },
          {
            label: 'TV Shows',
            data: dist.map((d) => d.tv_count),
            backgroundColor: COLOR_TV,
            borderRadius: 4
          },
          {
            label: 'Anime',
            data: dist.map((d) => d.anime_count),
            backgroundColor: COLOR_ANIME,
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: {
            stacked: true,
            ticks: { color: COLOR_TICK, font: { size: 11 } },
            grid: { display: false }
          },
          y: {
            stacked: true,
            beginAtZero: true,
            ticks: { color: COLOR_TICK, stepSize: 1, font: { size: 11 } },
            grid: { color: COLOR_GRID }
          }
        },
        plugins: {
          legend: {
            labels: { color: COLOR_LEGEND, font: { size: 11 } }
          }
        }
      }
    });
  }

  function getActiveBreakdownItems(
    data: StatsResponse | null,
    tab: 'genres' | 'studios' | 'networks' | 'decades' | 'countries'
  ): BreakdownItem[] {
    if (!data || !data.breakdowns) return [];
    return data.breakdowns[tab] ?? [];
  }

  function renderBreakdownChart() {
    if (!stats || !breakdownCanvas) return;
    breakdownChart?.destroy();

    const items = getActiveBreakdownItems(stats, breakdownTab).slice(0, 10);
    const labels = items.map((i) => i.label);
    const hours = items.map((i) => i.hours);

    breakdownChart = new Chart(breakdownCanvas, {
      type: 'bar',
      data: {
        labels,
        datasets: [
          {
            label: 'Hours Watched',
            data: hours,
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
          x: {
            beginAtZero: true,
            ticks: { color: COLOR_TICK, font: { size: 11 } },
            grid: { color: COLOR_GRID }
          },
          y: {
            ticks: { color: '#e2e8f0', font: { size: 11 } },
            grid: { display: false }
          }
        },
        plugins: {
          legend: { display: false }
        }
      }
    });
  }

  function renderRecapMonthlyChart() {
    if (!stats || !recapMonthlyCanvas) return;
    recapMonthlyChart?.destroy();

    const months = stats.recap?.by_month ?? [];
    const monthNames = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const labels = months.map((m, idx) => monthNames[idx] ?? m.period);

    recapMonthlyChart = new Chart(recapMonthlyCanvas, {
      type: 'bar',
      data: {
        labels,
        datasets: [
          {
            label: 'Movies (h)',
            data: months.map((m) => +(m.movie_minutes / 60).toFixed(1)),
            backgroundColor: COLOR_MOVIES,
            borderRadius: 4
          },
          {
            label: 'TV Shows (h)',
            data: months.map((m) => +(m.tv_minutes / 60).toFixed(1)),
            backgroundColor: COLOR_TV,
            borderRadius: 4
          },
          {
            label: 'Anime (h)',
            data: months.map((m) => +(m.anime_minutes / 60).toFixed(1)),
            backgroundColor: COLOR_ANIME,
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: {
            stacked: true,
            ticks: { color: COLOR_TICK, font: { size: 11 } },
            grid: { display: false }
          },
          y: {
            stacked: true,
            beginAtZero: true,
            ticks: { color: COLOR_TICK, font: { size: 11 } },
            grid: { color: COLOR_GRID }
          }
        },
        plugins: {
          legend: {
            labels: { color: COLOR_LEGEND, font: { size: 11 } }
          }
        }
      }
    });
  }

  async function handleTabSwitch(tab: 'overview' | 'recap') {
    if (activeTab === tab) return;
    activeTab = tab;
    await tick();
    renderActiveCharts();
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

  function handleRecapYearChange(e: Event) {
    const val = Number((e.currentTarget as HTMLSelectElement).value);
    if (!isNaN(val) && val > 1970) {
      selectedRecapYear = val;
      loadStats(val);
    }
  }

  function heatmapColorClass(day: HeatmapDayItem): string {
    if (day.event_count <= 0) return 'bg-white/[0.04] border-white/[0.06]';
    if (day.minutes >= 180 || day.event_count >= 6) return 'bg-emerald-400 border-emerald-300/60 shadow-[0_0_6px_rgba(52,211,153,0.4)]';
    if (day.minutes >= 90 || day.event_count >= 3) return 'bg-emerald-500/85 border-emerald-400/50';
    if (day.minutes >= 40 || day.event_count >= 2) return 'bg-emerald-600/70 border-emerald-500/40';
    return 'bg-emerald-800/70 border-emerald-700/40';
  }

  function formatPoster(path: string | null | undefined): string | null {
    if (!path) return null;
    return path.startsWith('http') ? path : `https://image.tmdb.org/t/p/w200${path}`;
  }

  function formatProfile(path: string | null | undefined): string | null {
    if (!path) return null;
    return path.startsWith('http') ? path : `https://image.tmdb.org/t/p/w200${path}`;
  }

  function hrefForRecapTitle(item: RecapTopTitleItem): string {
    if (item.kind === 'anime' && item.anilist_id) return `/anime/${item.anilist_id}`;
    if (item.kind === 'movie' && item.tmdb_id) return `/movies/${item.tmdb_id}`;
    if (item.kind === 'tv' && item.tmdb_id) return `/tv/${item.tmdb_id}`;
    return '/';
  }

  function scopeLabel(scope: string): string {
    if (scope === 'all') return 'Entire Library';
    if (scope === 'movie') return 'Movies';
    if (scope === 'tv') return 'TV Shows';
    if (scope === 'anime') return 'Anime';
    return scope;
  }

  $: activeBreakdowns = getActiveBreakdownItems(stats, breakdownTab);
  $: activePeople = stats && stats.people ? (stats.people[peopleTab] ?? []) : [];

  onMount(() => {
    loadStats();
  });

  onDestroy(() => {
    destroyCharts();
  });
</script>

<svelte:head>
  <title>Statistics — Monidio Media</title>
</svelte:head>

<section class="space-y-8">
  <!-- Header & Mode Switcher -->
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">Statistics & Insights</h1>
      <p class="text-sm text-slate-400 mt-1">
        Personal watch time, rating comparisons, streaks, and yearly recap.
      </p>
    </div>

    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start sm:self-auto">
      <button
        type="button"
        on:click={() => handleTabSwitch('overview')}
        class="px-4 py-1.5 rounded-[10px] text-xs font-semibold transition-all {activeTab === 'overview'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        All-Time Overview
      </button>
      <button
        type="button"
        on:click={() => handleTabSwitch('recap')}
        class="px-4 py-1.5 rounded-[10px] text-xs font-semibold transition-all {activeTab === 'recap'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        Yearly Recap
      </button>
    </div>
  </div>

  {#if loading}
    <div class="grid grid-cols-2 lg:grid-cols-4 gap-4 animate-pulse">
      {#each Array(4) as _}
        <div class="h-28 glass-card"></div>
      {/each}
    </div>
    <div class="h-80 glass-card animate-pulse"></div>
  {:else if error || !stats}
    <div class="glass-card p-8 text-center space-y-3">
      <p class="text-sm text-rose-400">{error ?? 'Unable to load statistics.'}</p>
      <button
        type="button"
        on:click={() => loadStats()}
        class="glass-control"
      >
        Try Again
      </button>
    </div>
  {:else if activeTab === 'overview'}
    <!-- Top KPI Summary Cards -->
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      <div class="glass-card p-6 space-y-1.5">
        <span class="bento-label text-indigo-400">
          Total Watch Time
        </span>
        <div class="text-2xl font-extrabold text-white font-mono">
          {stats.watch_time.total_hours.toLocaleString()} h
        </div>
        <p class="text-xs text-slate-400 font-mono">
          {stats.watch_time.total_days} days · {stats.watch_time.total_events.toLocaleString()} plays
        </p>
      </div>

      <div class="glass-card p-6 space-y-1.5">
        <span class="bento-label text-emerald-400">
          Recent Activity
        </span>
        <div class="text-2xl font-extrabold text-white font-mono">
          {(stats.watch_time.this_month_minutes / 60).toFixed(1)} h
          <span class="text-xs font-sans font-normal text-slate-400">this month</span>
        </div>
        <p class="text-xs text-slate-400 font-mono">
          {(stats.watch_time.this_week_minutes / 60).toFixed(1)} h week · {(stats.watch_time.this_year_minutes / 60).toFixed(1)} h year
        </p>
      </div>

      <div class="glass-card p-6 space-y-1.5">
        <span class="bento-label text-amber-400">
          Average Rating
        </span>
        <div class="text-2xl font-extrabold text-white font-mono">
          {stats.ratings.overall_average != null ? `★ ${stats.ratings.overall_average.toFixed(2)}` : '—'}
        </div>
        <p class="text-xs text-slate-400">
          {stats.ratings.total_ratings} total ({stats.ratings.title_ratings_count} titles, {stats.ratings.episode_ratings_count} eps)
        </p>
      </div>

      <div class="glass-card p-6 space-y-1.5">
        <span class="bento-label text-sky-400">
          Watch Streaks
        </span>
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
            ] as g}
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
        <div class="grid grid-rows-7 grid-flow-col gap-1 min-w-[680px]">
          {#each stats.streaks?.heatmap ?? [] as day (day.date)}
            <div
              title={`${day.date}: ${day.event_count} plays (${day.minutes} min)`}
              class="w-3 h-3 rounded-[3px] border transition-transform hover:scale-125 {heatmapColorClass(day)}"
            ></div>
          {/each}
        </div>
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

    <!-- Breakdowns by Genre, Studio, Network, Decade, Country -->
    <div class="glass-card p-6 space-y-5">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 class="text-base font-bold text-white">Catalog Breakdowns</h2>
          <p class="text-xs text-slate-400">
            Ranked by watch time across your watched history
          </p>
        </div>

        <div class="glass-inset p-1 inline-flex flex-wrap gap-1">
          {#each [
            { id: 'genres', label: 'Genres' },
            { id: 'studios', label: 'Anime Studios' },
            { id: 'networks', label: 'TV Networks' },
            { id: 'decades', label: 'Decades' },
            { id: 'countries', label: 'Countries' }
          ] as tab}
            <button
              type="button"
              on:click={() => handleBreakdownTabChange(tab.id as 'genres' | 'studios' | 'networks' | 'decades' | 'countries')}
              class="px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all {breakdownTab === tab.id
                ? 'glass-control-active'
                : 'text-slate-400 hover:text-white'}"
            >
              {tab.label}
            </button>
          {/each}
        </div>
      </div>

      {#if activeBreakdowns.length === 0}
        <p class="text-xs text-slate-500 py-8 text-center">
          No watch data recorded for this breakdown yet.
        </p>
      {:else}
        <div class="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
          <div class="h-72 w-full">
            <canvas bind:this={breakdownCanvas}></canvas>
          </div>

          <div class="max-h-72 overflow-y-auto space-y-2 pr-1">
            {#each activeBreakdowns as item, idx (item.label)}
              <div class="glass-inset p-3 flex items-center justify-between gap-3 text-xs">
                <div class="flex items-center gap-2.5 min-w-0">
                  <span class="font-mono text-slate-500 w-5">#{idx + 1}</span>
                  <span class="font-semibold text-white truncate">{item.label}</span>
                  <span class="text-slate-500">({item.title_count} {item.title_count === 1 ? 'title' : 'titles'})</span>
                </div>
                <div class="flex items-center gap-3 shrink-0 font-mono">
                  {#if item.average_user_rating != null}
                    <span class="text-amber-400">★ {item.average_user_rating.toFixed(1)}</span>
                  {/if}
                  <span class="text-indigo-300 font-semibold">{item.hours} h</span>
                </div>
              </div>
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
              <span class="text-xs font-bold uppercase tracking-wider text-white">
                {scopeLabel(item.scope)}
              </span>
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

    <!-- Most-Watched Actors & Directors (Movies / TV) -->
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
        <p class="text-xs text-slate-500 py-6 text-center">
          No {peopleTab} recorded in your watch history yet.
        </p>
      {:else}
        <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
          {#each activePeople as person, idx (person.name)}
            <svelte:element
              this={person.person_id ? 'a' : 'div'}
              href={person.person_id ? `/actors/${person.person_id}` : undefined}
              class="group glass-inset p-3 hover:border-indigo-400/40 transition-colors flex items-center gap-3"
            >
              {#if formatProfile(person.profile_path)}
                <img
                  src={formatProfile(person.profile_path)}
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

  {:else}
    <!-- Yearly Recap View -->
    <div class="space-y-6">
      <div class="glass-card p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <span class="bento-label text-indigo-400">Annual Summary</span>
          <h2 class="text-2xl sm:text-3xl font-extrabold text-white mt-0.5">
            {stats.recap.year} Year in Review
          </h2>
          <p class="text-xs text-slate-400 mt-1 font-mono">
            {stats.recap.distinct_titles} distinct titles · {stats.recap.active_days} active days · {stats.recap.longest_streak_days}-day best streak
          </p>
        </div>

        <div class="flex items-center gap-2.5 self-start sm:self-auto">
          <label for="recap-year-select" class="bento-label">
            Year
          </label>
          <select
            id="recap-year-select"
            value={selectedRecapYear}
            disabled={loadingRecap}
            on:change={handleRecapYearChange}
            class="glass-input font-semibold"
          >
            {#each stats.recap?.available_years ?? [] as yr (yr)}
              <option value={yr}>{yr}</option>
            {/each}
          </select>
        </div>
      </div>

      <!-- Yearly KPI Cards -->
      <div class="grid grid-cols-2 lg:grid-cols-5 gap-4">
        <div class="glass-card p-6">
          <div class="bento-label text-indigo-400">Total Hours</div>
          <div class="text-xl font-extrabold text-white font-mono mt-1">
            {stats.recap.total_hours} h
          </div>
          <div class="text-[11px] text-slate-400">{stats.recap.total_events} total plays</div>
        </div>

        <div class="glass-card p-6">
          <div class="bento-label text-emerald-400">Movies Plays</div>
          <div class="text-xl font-extrabold text-white font-mono mt-1">
            {stats.recap.movies_watched}
          </div>
          <div class="text-[11px] text-slate-400">
            {(stats.recap.per_section ?? []).find((s) => s.section === 'movie')?.hours ?? 0} h watched
          </div>
        </div>

        <div class="glass-card p-6">
          <div class="bento-label text-indigo-400">TV Episodes</div>
          <div class="text-xl font-extrabold text-white font-mono mt-1">
            {stats.recap.tv_episodes_watched}
          </div>
          <div class="text-[11px] text-slate-400">
            {(stats.recap.per_section ?? []).find((s) => s.section === 'tv')?.hours ?? 0} h watched
          </div>
        </div>

        <div class="glass-card p-6">
          <div class="bento-label text-sky-400">Anime Episodes</div>
          <div class="text-xl font-extrabold text-white font-mono mt-1">
            {stats.recap.anime_episodes_watched}
          </div>
          <div class="text-[11px] text-slate-400">
            {(stats.recap.per_section ?? []).find((s) => s.section === 'anime')?.hours ?? 0} h watched
          </div>
        </div>

        <div class="glass-card p-6 col-span-2 lg:col-span-1">
          <div class="bento-label text-amber-400">Avg Score</div>
          <div class="text-xl font-extrabold text-white font-mono mt-1">
            {stats.recap.average_rating != null ? `★ ${stats.recap.average_rating.toFixed(2)}` : '—'}
          </div>
          <div class="text-[11px] text-slate-400">
            {stats.recap.longest_streak_days}d longest streak
          </div>
        </div>
      </div>

      <!-- Monthly Activity Chart for Recap Year -->
      <div class="glass-card p-6 space-y-4">
        <div>
          <h3 class="text-base font-bold text-white">Monthly Watch Time ({stats.recap.year})</h3>
          <p class="text-xs text-slate-400">Hours watched per month across sections</p>
        </div>
        <div class="h-64 w-full">
          <canvas bind:this={recapMonthlyCanvas}></canvas>
        </div>
      </div>

      <!-- Recap Top Genres / Studios / People -->
      <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div class="glass-card p-6 space-y-3">
          <h3 class="bento-label">Top Genres in {stats.recap.year}</h3>
          {#if (stats.recap.top_genres ?? []).length === 0}
            <p class="text-xs text-slate-500">No genres logged in {stats.recap.year}.</p>
          {:else}
            <div class="space-y-2">
              {#each (stats.recap.top_genres ?? []).slice(0, 6) as g, idx (g.label)}
                <div class="flex items-center justify-between text-xs p-2.5 glass-inset">
                  <span class="font-medium text-slate-200">#{idx + 1} {g.label}</span>
                  <span class="font-mono text-indigo-300">{g.hours} h</span>
                </div>
              {/each}
            </div>
          {/if}
        </div>

        <div class="glass-card p-6 space-y-3">
          <h3 class="bento-label">Top Studios & Networks</h3>
          {#if (stats.recap.top_studios ?? []).length === 0 && (stats.recap.top_networks ?? []).length === 0}
            <p class="text-xs text-slate-500">No studios or networks logged in {stats.recap.year}.</p>
          {:else}
            <div class="space-y-2">
              {#each [...(stats.recap.top_studios ?? []).slice(0, 3), ...(stats.recap.top_networks ?? []).slice(0, 3)] as st (st.label)}
                <div class="flex items-center justify-between text-xs p-2.5 glass-inset">
                  <span class="font-medium text-slate-200 truncate">{st.label}</span>
                  <span class="font-mono text-sky-300 shrink-0">{st.hours} h</span>
                </div>
              {/each}
            </div>
          {/if}
        </div>

        <div class="glass-card p-6 space-y-3">
          <h3 class="bento-label">Top Actors & Directors</h3>
          {#if (stats.recap.top_actors ?? []).length === 0 && (stats.recap.top_directors ?? []).length === 0}
            <p class="text-xs text-slate-500">No cast or crew logged in {stats.recap.year}.</p>
          {:else}
            <div class="space-y-2">
              {#each [...(stats.recap.top_actors ?? []).slice(0, 3), ...(stats.recap.top_directors ?? []).slice(0, 3)] as p (p.name)}
                <svelte:element
                  this={p.person_id ? 'a' : 'div'}
                  href={p.person_id ? `/actors/${p.person_id}` : undefined}
                  class="flex items-center justify-between text-xs p-2.5 glass-inset hover:border-indigo-400/40 transition-colors"
                >
                  <span class="font-medium text-slate-200 hover:text-indigo-300 truncate">{p.name}</span>
                  <span class="font-mono text-emerald-300 shrink-0">{p.hours} h</span>
                </svelte:element>
              {/each}
            </div>
          {/if}
        </div>
      </div>

      <!-- Top Titles of the Year -->
      <div class="glass-card p-6 space-y-4">
        <div>
          <h3 class="text-base font-bold text-white">Top Titles Watched in {stats.recap.year}</h3>
          <p class="text-xs text-slate-400">Ranked by your rating and total watch time</p>
        </div>

        {#if (stats.recap.top_titles ?? []).length === 0}
          <p class="text-xs text-slate-500 py-6 text-center">
            No dated watch events recorded for {stats.recap.year}.
          </p>
        {:else}
          <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
            {#each stats.recap.top_titles ?? [] as item (item.media_id)}
              <a
                href={hrefForRecapTitle(item)}
                class="glass-card-interactive p-2.5 rounded-[16px] flex flex-col gap-2 group"
              >
                <div class="aspect-[2/3] rounded-[12px] bg-[#080a12] overflow-hidden relative">
                  {#if formatPoster(item.poster_path)}
                    <img
                      src={formatPoster(item.poster_path)}
                      alt={item.title}
                      class="w-full h-full object-cover group-hover:scale-[1.04] transition-transform duration-500"
                      loading="lazy"
                    />
                  {:else}
                    <div class="w-full h-full flex items-center justify-center text-[10px] text-slate-600">
                      No Poster
                    </div>
                  {/if}
                  <span class="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded bg-black/65 backdrop-blur-md border border-white/15 text-[9px] font-bold uppercase text-white">
                    {item.kind}
                  </span>
                  {#if item.user_rating != null}
                    <span class="absolute top-1.5 right-1.5 px-1.5 py-0.5 rounded bg-black/65 backdrop-blur-md border border-amber-400/40 text-amber-300 text-[10px] font-mono font-bold">
                      ★ {item.user_rating}
                    </span>
                  {/if}
                </div>

                <div class="space-y-0.5 px-0.5">
                  <p class="text-xs font-bold text-white group-hover:text-indigo-300 truncate">
                    {item.title}
                  </p>
                  <p class="text-[10px] text-slate-400 font-mono">
                    {(item.minutes_watched / 60).toFixed(1)} h · {item.event_count} {item.event_count === 1 ? 'play' : 'plays'}
                  </p>
                </div>
              </a>
            {/each}
          </div>
        {/if}
      </div>
    </div>
  {/if}
</section>
