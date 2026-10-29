<script lang="ts">
  import { onMount, onDestroy, tick, createEventDispatcher } from 'svelte';
  import { Chart, registerables } from 'chart.js';
  import type { StatsResponse } from '$lib/api';
  import { tmdbImageUrl, mediaHref } from '$lib/utils/media';

  Chart.register(...registerables);

  export let stats: StatsResponse;
  export let selectedRecapYear: number | null = null;
  export let loadingRecap = false;

  const dispatch = createEventDispatcher<{ yearChange: number }>();

  let recapMonthlyCanvas: HTMLCanvasElement;
  let recapMonthlyChart: Chart | null = null;

  const COLOR_MOVIES = 'rgba(52, 211, 153, 0.85)';
  const COLOR_TV = 'rgba(129, 140, 248, 0.85)';
  const COLOR_ANIME = 'rgba(56, 189, 248, 0.85)';
  const COLOR_GRID = 'rgba(255, 255, 255, 0.06)';
  const COLOR_TICK = '#94a3b8';
  const COLOR_LEGEND = '#cbd5e1';

  function renderRecapMonthlyChart() {
    if (!stats || !recapMonthlyCanvas) return;
    recapMonthlyChart?.destroy();

    const months = stats.recap?.by_month ?? [];
    const monthNames = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

    recapMonthlyChart = new Chart(recapMonthlyCanvas, {
      type: 'bar',
      data: {
        labels: months.map((m, idx) => monthNames[idx] ?? m.period),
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
          x: { stacked: true, ticks: { color: COLOR_TICK, font: { size: 11 } }, grid: { display: false } },
          y: { stacked: true, beginAtZero: true, ticks: { color: COLOR_TICK, font: { size: 11 } }, grid: { color: COLOR_GRID } }
        },
        plugins: { legend: { labels: { color: COLOR_LEGEND, font: { size: 11 } } } }
      }
    });
  }

  $: if (stats?.recap && recapMonthlyCanvas) {
    tick().then(renderRecapMonthlyChart);
  }

  function handleYearChange(e: Event) {
    const val = Number((e.currentTarget as HTMLSelectElement).value);
    if (!isNaN(val) && val > 1970) {
      dispatch('yearChange', val);
    }
  }

  onMount(renderRecapMonthlyChart);
  onDestroy(() => recapMonthlyChart?.destroy());
</script>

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
      <label for="recap-year-select" class="bento-label">Year</label>
      <select
        id="recap-year-select"
        value={selectedRecapYear}
        disabled={loadingRecap}
        on:change={handleYearChange}
        class="glass-input font-semibold"
      >
        {#each stats.recap?.available_years ?? [] as yr (yr)}
          <option value={yr}>{yr}</option>
        {/each}
      </select>
    </div>
  </div>

  <div class="grid grid-cols-2 lg:grid-cols-5 gap-4">
    <div class="glass-card p-6">
      <div class="bento-label text-indigo-400">Total Hours</div>
      <div class="text-xl font-extrabold text-white font-mono mt-1">{stats.recap.total_hours} h</div>
      <div class="text-[11px] text-slate-400">{stats.recap.total_events} total plays</div>
    </div>

    <div class="glass-card p-6">
      <div class="bento-label text-emerald-400">Movies Plays</div>
      <div class="text-xl font-extrabold text-white font-mono mt-1">{stats.recap.movies_watched}</div>
      <div class="text-[11px] text-slate-400">
        {(stats.recap.per_section ?? []).find((s) => s.section === 'movie')?.hours ?? 0} h watched
      </div>
    </div>

    <div class="glass-card p-6">
      <div class="bento-label text-indigo-400">TV Episodes</div>
      <div class="text-xl font-extrabold text-white font-mono mt-1">{stats.recap.tv_episodes_watched}</div>
      <div class="text-[11px] text-slate-400">
        {(stats.recap.per_section ?? []).find((s) => s.section === 'tv')?.hours ?? 0} h watched
      </div>
    </div>

    <div class="glass-card p-6">
      <div class="bento-label text-sky-400">Anime Episodes</div>
      <div class="text-xl font-extrabold text-white font-mono mt-1">{stats.recap.anime_episodes_watched}</div>
      <div class="text-[11px] text-slate-400">
        {(stats.recap.per_section ?? []).find((s) => s.section === 'anime')?.hours ?? 0} h watched
      </div>
    </div>

    <div class="glass-card p-6 col-span-2 lg:col-span-1">
      <div class="bento-label text-amber-400">Avg Score</div>
      <div class="text-xl font-extrabold text-white font-mono mt-1">
        {stats.recap.average_rating != null ? `★ ${stats.recap.average_rating.toFixed(2)}` : '—'}
      </div>
      <div class="text-[11px] text-slate-400">{stats.recap.longest_streak_days}d longest streak</div>
    </div>
  </div>

  <div class="glass-card p-6 space-y-4">
    <div>
      <h3 class="text-base font-bold text-white">Monthly Watch Time ({stats.recap.year})</h3>
      <p class="text-xs text-slate-400">Hours watched per month across sections</p>
    </div>
    <div class="h-64 w-full">
      <canvas bind:this={recapMonthlyCanvas}></canvas>
    </div>
  </div>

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
            href={mediaHref(item)}
            class="glass-card-interactive p-2.5 rounded-[16px] flex flex-col gap-2 group"
          >
            <div class="aspect-[2/3] rounded-[12px] bg-[#080a12] overflow-hidden relative">
              {#if tmdbImageUrl(item.poster_path, 'w200')}
                <img
                  src={tmdbImageUrl(item.poster_path, 'w200')}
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
              <p class="text-xs font-bold text-white group-hover:text-indigo-300 truncate">{item.title}</p>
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
