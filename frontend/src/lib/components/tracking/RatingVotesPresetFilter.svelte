<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let ratingSource: 'imdb' | 'tmdb' = 'imdb';
  export let minImdbRating = '';
  export let minImdbVotes = '';
  export let minTmdbRating = '';
  export let minTmdbVotes = '';

  const dispatch = createEventDispatcher<{ sourceChange: 'imdb' | 'tmdb' }>();

  const RATING_PRESETS = [
    { val: '', label: 'Any' },
    { val: '5', label: '5+' },
    { val: '6', label: '6+' },
    { val: '6.5', label: '6.5+' },
    { val: '7', label: '7+' },
    { val: '7.5', label: '7.5+' },
    { val: '8', label: '8+' },
    { val: '8.5', label: '8.5+' }
  ];

  const IMDB_VOTE_PRESETS = [
    { val: '', label: 'Any' },
    { val: '1000', label: '1k+' },
    { val: '25000', label: '25k+' },
    { val: '50000', label: '50k+' },
    { val: '100000', label: '100k+' },
    { val: '250000', label: '250k+' },
    { val: '500000', label: '500k+' }
  ];

  const TMDB_VOTE_PRESETS = [
    { val: '', label: 'Any' },
    { val: '100', label: '100+' },
    { val: '500', label: '500+' },
    { val: '1000', label: '1k+' },
    { val: '5000', label: '5k+' },
    { val: '10000', label: '10k+' },
    { val: '25000', label: '25k+' }
  ];
</script>

<div class="pt-2">
  <div class="flex items-center justify-between mb-2">
    <span class="bento-label">Rating Source</span>
    <div class="flex items-center rounded-lg bg-black/40 p-0.5 border border-white/10">
      <button
        type="button"
        on:click={() => dispatch('sourceChange', 'imdb')}
        class="flex items-center gap-1.5 px-3 py-1 rounded-[6px] text-xs font-semibold transition-all {ratingSource === 'imdb'
          ? 'bg-amber-400/20 text-amber-300 border border-amber-400/40 shadow-sm'
          : 'text-slate-400 hover:text-slate-200 border border-transparent'}"
      >
        <Icon name="imdb" className="w-5 h-3 object-left" />
        <span>IMDb</span>
      </button>
      <button
        type="button"
        on:click={() => dispatch('sourceChange', 'tmdb')}
        class="flex items-center gap-1.5 px-3 py-1 rounded-[6px] text-xs font-semibold transition-all {ratingSource === 'tmdb'
          ? 'bg-cyan-400/20 text-cyan-300 border border-cyan-400/40 shadow-sm'
          : 'text-slate-400 hover:text-slate-200 border border-transparent'}"
      >
        <Icon name="tmdb" className="w-5 h-3 object-left" />
        <span>TMDB</span>
      </button>
    </div>
  </div>

  {#if ratingSource === 'imdb'}
    <div class="space-y-3 p-3.5 rounded-[14px] bg-amber-500/[0.03] border border-amber-500/15">
      <div>
        <div class="flex items-center justify-between mb-1.5">
          <span class="text-xs font-semibold text-amber-300 flex items-center gap-1.5">
            <Icon name="imdb" className="w-6 h-3 object-left" />
            <span>IMDb Minimum Rating</span>
          </span>
          {#if minImdbRating}
            <span class="text-[11px] font-mono text-amber-400 font-bold">{minImdbRating}★+</span>
          {/if}
        </div>
        <div class="flex flex-wrap gap-1">
          {#each RATING_PRESETS as r (r.label)}
            {@const active = minImdbRating === r.val}
            <button
              type="button"
              on:click={() => {
                minImdbRating = active && r.val ? '' : r.val;
              }}
              class="px-2.5 py-1 rounded-[8px] text-xs font-mono font-medium transition-all {active
                ? 'bg-amber-400/25 text-amber-200 border border-amber-400/50 font-bold shadow-sm'
                : 'bg-white/[0.04] text-slate-300 border border-white/10 hover:bg-white/[0.08]'}"
            >
              {r.label}
            </button>
          {/each}
        </div>
      </div>

      <div>
        <div class="flex items-center justify-between mb-1.5">
          <span class="text-xs font-semibold text-amber-300/90">IMDb Minimum Votes</span>
          {#if minImdbVotes}
            <span class="text-[11px] font-mono text-amber-400 font-bold">{Number(minImdbVotes).toLocaleString()}+</span>
          {/if}
        </div>
        <div class="flex flex-wrap gap-1">
          {#each IMDB_VOTE_PRESETS as v (v.label)}
            {@const active = minImdbVotes === v.val}
            <button
              type="button"
              on:click={() => {
                minImdbVotes = active && v.val ? '' : v.val;
              }}
              class="px-2.5 py-1 rounded-[8px] text-xs font-mono font-medium transition-all {active
                ? 'bg-amber-400/25 text-amber-200 border border-amber-400/50 font-bold shadow-sm'
                : 'bg-white/[0.04] text-slate-300 border border-white/10 hover:bg-white/[0.08]'}"
            >
              {v.label}
            </button>
          {/each}
        </div>
      </div>
    </div>
  {:else}
    <div class="space-y-3 p-3.5 rounded-[14px] bg-cyan-500/[0.03] border border-cyan-500/15">
      <div>
        <div class="flex items-center justify-between mb-1.5">
          <span class="text-xs font-semibold text-cyan-300 flex items-center gap-1.5">
            <Icon name="tmdb" className="w-6 h-3 object-left" />
            <span>TMDB Minimum Rating</span>
          </span>
          {#if minTmdbRating}
            <span class="text-[11px] font-mono text-cyan-400 font-bold">{minTmdbRating}★+</span>
          {/if}
        </div>
        <div class="flex flex-wrap gap-1">
          {#each RATING_PRESETS as r (r.label)}
            {@const active = minTmdbRating === r.val}
            <button
              type="button"
              on:click={() => {
                minTmdbRating = active && r.val ? '' : r.val;
              }}
              class="px-2.5 py-1 rounded-[8px] text-xs font-mono font-medium transition-all {active
                ? 'bg-cyan-400/25 text-cyan-200 border border-cyan-400/50 font-bold shadow-sm'
                : 'bg-white/[0.04] text-slate-300 border border-white/10 hover:bg-white/[0.08]'}"
            >
              {r.label}
            </button>
          {/each}
        </div>
      </div>

      <div>
        <div class="flex items-center justify-between mb-1.5">
          <span class="text-xs font-semibold text-cyan-300/90">TMDB Minimum Votes</span>
          {#if minTmdbVotes}
            <span class="text-[11px] font-mono text-cyan-400 font-bold">{Number(minTmdbVotes).toLocaleString()}+</span>
          {/if}
        </div>
        <div class="flex flex-wrap gap-1">
          {#each TMDB_VOTE_PRESETS as v (v.label)}
            {@const active = minTmdbVotes === v.val}
            <button
              type="button"
              on:click={() => {
                minTmdbVotes = active && v.val ? '' : v.val;
              }}
              class="px-2.5 py-1 rounded-[8px] text-xs font-mono font-medium transition-all {active
                ? 'bg-cyan-400/25 text-cyan-200 border border-cyan-400/50 font-bold shadow-sm'
                : 'bg-white/[0.04] text-slate-300 border border-white/10 hover:bg-white/[0.08]'}"
            >
              {v.label}
            </button>
          {/each}
        </div>
      </div>
    </div>
  {/if}
</div>
