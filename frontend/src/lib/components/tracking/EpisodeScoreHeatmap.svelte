<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { EpisodeItem } from '$lib/api';

  export let episodes: EpisodeItem[] = [];
  export let defaultSource: 'tmdb' | 'imdb' | 'avg' = 'imdb';

  const dispatch = createEventDispatcher<{ select: number }>();

  let source: 'tmdb' | 'imdb' | 'avg' = defaultSource;

  const todayStr = new Date().toISOString().slice(0, 10);

  function isReleased(airDate: string | null | undefined): boolean {
    if (!airDate) return false;
    return airDate <= todayStr;
  }

  function getScore(ep: EpisodeItem, src: 'tmdb' | 'imdb' | 'avg'): number | null {
    if (src === 'tmdb') return ep.tmdb_vote_average ?? null;
    if (src === 'imdb') return ep.imdb_rating ?? null;
    // avg
    if (ep.imdb_rating != null && ep.tmdb_vote_average != null) {
      return (ep.imdb_rating + ep.tmdb_vote_average) / 2;
    }
    return ep.imdb_rating ?? ep.tmdb_vote_average ?? null;
  }

  function getScoreColorClass(score: number | null, released: boolean): string {
    if (!released) {
      return 'bg-neutral-950/80 text-neutral-600 border-dashed border-neutral-800 opacity-60';
    }
    if (score == null) return 'bg-neutral-800 text-neutral-500 border-neutral-700/50';
    if (score >= 9.0) return 'bg-emerald-500 text-white border-emerald-400/60 shadow-sm shadow-emerald-950/40';
    if (score >= 8.3) return 'bg-emerald-600/90 text-white border-emerald-500/50';
    if (score >= 7.8) return 'bg-teal-600/90 text-white border-teal-500/50';
    if (score >= 7.2) return 'bg-sky-600/90 text-white border-sky-500/50';
    if (score >= 6.5) return 'bg-amber-600/90 text-white border-amber-500/50';
    if (score >= 5.5) return 'bg-orange-600/90 text-white border-orange-500/50';
    return 'bg-rose-700/90 text-white border-rose-600/50';
  }

  $: validScores = episodes
    .filter((ep) => isReleased(ep.air_date))
    .map((ep) => getScore(ep, source))
    .filter((s): s is number => s != null);

  $: seasonAvg = validScores.length > 0
    ? (validScores.reduce((sum, s) => sum + s, 0) / validScores.length).toFixed(1)
    : null;

  $: maxScore = validScores.length > 0 ? Math.max(...validScores).toFixed(1) : null;
  $: minScore = validScores.length > 0 ? Math.min(...validScores).toFixed(1) : null;
</script>

<div class="p-5 rounded-2xl bg-neutral-900 border border-neutral-800 space-y-4">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pb-2 border-b border-neutral-800/60">
    <div class="flex items-center gap-3">
      <h2 class="text-sm font-semibold text-neutral-100 flex items-center gap-2">
        <span>Episode Score Heatmap</span>
      </h2>
      {#if seasonAvg}
        <span class="px-2 py-0.5 rounded-full bg-neutral-950 border border-neutral-800 text-xs font-semibold text-amber-400">
          ★ {seasonAvg} <span class="text-[10px] text-neutral-500">avg</span>
        </span>
      {/if}
    </div>

    <!-- Source Selector -->
    <div class="flex items-center gap-1.5 self-start sm:self-auto">
      <span class="text-[11px] font-medium text-neutral-400 mr-1">Source:</span>
      <div class="inline-flex rounded-xl bg-neutral-950 p-1 border border-neutral-800">
        {#each [
          { id: 'imdb', label: 'IMDb' },
          { id: 'tmdb', label: 'TMDB' },
          { id: 'avg', label: 'Average' }
        ] as opt}
          <button
            type="button"
            on:click={() => (source = opt.id as any)}
            class="px-2.5 py-1 rounded-lg text-xs font-medium transition-all {source === opt.id
              ? 'bg-neutral-800 text-white shadow-sm'
              : 'text-neutral-400 hover:text-neutral-200'}"
          >
            {opt.label}
          </button>
        {/each}
      </div>
    </div>
  </div>

  <!-- Heatmap Grid -->
  {#if episodes.length === 0}
    <p class="text-xs text-neutral-500 text-center py-4">No episodes available.</p>
  {:else}
    <div class="grid grid-cols-4 sm:grid-cols-6 md:grid-cols-8 lg:grid-cols-12 gap-2">
      {#each episodes as ep}
        {@const released = isReleased(ep.air_date)}
        {@const score = getScore(ep, source)}
        <button
          type="button"
          on:click={() => dispatch('select', ep.episode_number)}
          title={`E${ep.episode_number}: ${ep.name} — ${!released ? `Unreleased (Airs ${ep.air_date ?? 'TBA'})` : score != null ? `${score.toFixed(1)}/10` : 'No score'}`}
          class="p-2 rounded-xl border flex flex-col items-center justify-center gap-1 transition-all duration-150 hover:scale-105 hover:z-10 focus:outline-none focus:ring-2 focus:ring-indigo-500/50 {getScoreColorClass(score, released)}"
        >
          <span class="text-[10px] font-mono opacity-80">E{ep.episode_number}</span>
          <span class="text-xs font-bold font-mono tracking-tight">
            {!released ? '—' : score != null ? score.toFixed(1) : '—'}
          </span>
        </button>
      {/each}
    </div>

    <!-- Heatmap Legend & Range -->
    <div class="pt-2 flex flex-wrap items-center justify-between text-[11px] text-neutral-400 gap-2">
      <div class="flex items-center gap-2 flex-wrap">
        <span class="text-neutral-500">Legend:</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-emerald-500 inline-block"></span> 9+</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-teal-600 inline-block"></span> 8.0</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-sky-600 inline-block"></span> 7.5</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-amber-600 inline-block"></span> 6.5</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-rose-700 inline-block"></span> &lt;6.0</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-neutral-950 border border-neutral-700 border-dashed inline-block"></span> Unreleased</span>
      </div>

      {#if maxScore && minScore}
        <div class="text-neutral-500 text-[11px]">
          High: <span class="text-emerald-400 font-semibold">{maxScore}</span> · 
          Low: <span class="text-rose-400 font-semibold">{minScore}</span>
        </div>
      {/if}
    </div>
  {/if}
</div>
