<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { StatsResponse } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import { MONTH_NAMES } from '$lib/utils/dates';
  import StatsChart from './StatsChart.svelte';
  import { watchTimeBars } from './charts';

  export let stats: StatsResponse;
  export let selectedRecapYear: number | null = null;
  export let loadingRecap = false;

  const dispatch = createEventDispatcher<{ yearChange: number }>();

  $: months = stats.recap?.by_month ?? [];

  function handleYearChange(e: Event) {
    const val = Number((e.currentTarget as HTMLSelectElement).value);
    if (!isNaN(val) && val > 1970) {
      dispatch('yearChange', val);
    }
  }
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
      <StatsChart
        label="Hours watched per month"
        build={watchTimeBars(
          months,
          months.map((m, i) => MONTH_NAMES[i] ?? m.period)
        )}
      />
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
          {#each [...(stats.recap.top_studios ?? []).slice(0, 3), ...(stats.recap.top_networks ?? []).slice(0, 3)] as st, i (i)}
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
          {#each [...(stats.recap.top_actors ?? []).slice(0, 3), ...(stats.recap.top_directors ?? []).slice(0, 3)] as p, i (i)}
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
          <div class="flex flex-col gap-1.5">
            <MediaCard
              mediaId={item.media_id}
              kind={item.kind}
              title={item.title}
              posterPath={item.poster_path ?? null}
              tmdbId={item.tmdb_id ?? null}
              anilistId={item.anilist_id ?? null}
              rating={item.user_rating ?? null}
              enableQuickAdd={false}
            />
            <p class="px-1 text-[10px] text-slate-400 font-mono">
              {(item.minutes_watched / 60).toFixed(1)} h · {item.event_count} {item.event_count === 1 ? 'play' : 'plays'}
            </p>
          </div>
        {/each}
      </div>
    {/if}
  </div>
</div>
