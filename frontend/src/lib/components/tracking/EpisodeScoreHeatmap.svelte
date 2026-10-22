<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { EpisodeItem } from '$lib/api';

  export let episodes: EpisodeItem[] = [];
  export let defaultSource: 'tmdb' | 'imdb' | 'avg' = 'avg';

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
    if (ep.imdb_rating != null && ep.tmdb_vote_average != null) {
      return (ep.imdb_rating + ep.tmdb_vote_average) / 2;
    }
    return ep.imdb_rating ?? ep.tmdb_vote_average ?? null;
  }

  function getScoreColorClass(score: number | null, released: boolean): string {
    if (!released) {
      return 'bg-black/30 text-slate-600 border-dashed border-white/10 opacity-60';
    }
    if (score == null) return 'bg-white/[0.04] text-slate-500 border-white/10';
    if (score >= 9.0) return 'bg-emerald-500/20 text-emerald-200 border-emerald-400/45 shadow-[0_0_12px_rgba(16,185,129,0.2)]';
    if (score >= 8.3) return 'bg-emerald-500/14 text-emerald-300 border-emerald-400/30';
    if (score >= 7.8) return 'bg-teal-500/14 text-teal-200 border-teal-400/30';
    if (score >= 7.2) return 'bg-sky-500/14 text-sky-200 border-sky-400/30';
    if (score >= 6.5) return 'bg-amber-500/14 text-amber-200 border-amber-400/30';
    if (score >= 5.5) return 'bg-orange-500/14 text-orange-200 border-orange-400/30';
    return 'bg-rose-500/15 text-rose-200 border-rose-400/35';
  }

  $: validScores = episodes
    .filter((ep) => isReleased(ep.air_date))
    .map((ep) => getScore(ep, source))
    .filter((s): s is number => s != null);

  $: seasonAvg =
    validScores.length > 0
      ? (validScores.reduce((sum, s) => sum + s, 0) / validScores.length).toFixed(1)
      : null;

  $: maxScore = validScores.length > 0 ? Math.max(...validScores).toFixed(1) : null;
  $: minScore = validScores.length > 0 ? Math.min(...validScores).toFixed(1) : null;

  const SOURCE_OPTIONS: Array<{ id: 'avg' | 'imdb' | 'tmdb'; label: string }> = [
    { id: 'avg', label: 'Average' },
    { id: 'imdb', label: 'IMDb' },
    { id: 'tmdb', label: 'TMDB' }
  ];
</script>

<div class="glass-card p-5 space-y-4">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pb-3 border-b border-white/[0.08]">
    <div class="flex items-center gap-3">
      <h2 class="text-sm font-semibold text-white">
        Episode Score Heatmap
      </h2>
      {#if seasonAvg}
        <span class="meta-chip !font-mono !font-semibold !text-amber-400">
          ★ {seasonAvg} <span class="text-[10px] text-slate-400 font-sans">avg</span>
        </span>
      {/if}
    </div>

    <!-- Source Selector -->
    <div class="flex items-center gap-2 self-start sm:self-auto">
      <span class="bento-label !text-[10px]">Source</span>
      <div class="glass-inset p-1 inline-flex items-center gap-1">
        {#each SOURCE_OPTIONS as opt (opt.id)}
          <button
            type="button"
            on:click={() => (source = opt.id)}
            class="h-7 px-2.5 rounded-[8px] text-xs font-semibold transition-all {source === opt.id
              ? 'glass-control-active'
              : 'text-slate-400 hover:text-slate-200'}"
          >
            {opt.label}
          </button>
        {/each}
      </div>
    </div>
  </div>

  <!-- Heatmap Grid -->
  {#if episodes.length === 0}
    <p class="text-xs text-slate-500 text-center py-4">No episodes available.</p>
  {:else}
    <div class="grid grid-cols-4 sm:grid-cols-6 md:grid-cols-8 lg:grid-cols-12 gap-2">
      {#each episodes as ep (ep.episode_number)}
        {@const released = isReleased(ep.air_date)}
        {@const score = getScore(ep, source)}
        <button
          type="button"
          on:click={() => dispatch('select', ep.episode_number)}
          title={`E${ep.episode_number}: ${ep.name} — ${!released ? `Unreleased (Airs ${ep.air_date ?? 'TBA'})` : score != null ? `${score.toFixed(1)}/10` : 'No score'}`}
          class="p-2 rounded-[12px] border backdrop-blur-sm flex flex-col items-center justify-center gap-1 transition-all duration-150 hover:scale-105 hover:z-10 focus:outline-none focus:ring-2 focus:ring-indigo-400/50 {getScoreColorClass(score, released)}"
        >
          <span class="text-[10px] font-mono opacity-80">E{ep.episode_number}</span>
          <span class="text-xs font-bold font-mono tracking-tight">
            {!released ? '—' : score != null ? score.toFixed(1) : '—'}
          </span>
        </button>
      {/each}
    </div>

    <!-- Heatmap Legend & Range -->
    <div class="pt-2 flex flex-wrap items-center justify-between text-[11px] text-slate-400 gap-2">
      <div class="flex items-center gap-2.5 flex-wrap">
        <span class="text-slate-500">Legend:</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-emerald-500 inline-block"></span> 9+</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-teal-600 inline-block"></span> 8.0</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-sky-600 inline-block"></span> 7.5</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-amber-600 inline-block"></span> 6.5</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-rose-700 inline-block"></span> &lt;6.0</span>
        <span class="flex items-center gap-1"><span class="w-2.5 h-2.5 rounded bg-black/40 border border-white/20 border-dashed inline-block"></span> Unreleased</span>
      </div>

      {#if maxScore && minScore}
        <div class="text-slate-400 text-[11px] font-mono">
          High: <span class="text-emerald-400 font-semibold">{maxScore}</span> ·
          Low: <span class="text-rose-400 font-semibold">{minScore}</span>
        </div>
      {/if}
    </div>
  {/if}
</div>
