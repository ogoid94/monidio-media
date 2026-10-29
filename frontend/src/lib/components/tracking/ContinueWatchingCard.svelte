<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { LibraryEntryResponse } from '$lib/api';
  import ProgressBar from './ProgressBar.svelte';
  import { tmdbImageUrl, mediaHref, nextEpisodeHref, libraryKindLabel } from '$lib/utils/media';
  import { epCode } from '$lib/utils/episodes';

  export let item: LibraryEntryResponse;
  export let busy = false;
  export let showDetailsFallback = false;

  const dispatch = createEventDispatcher<{ markNext: LibraryEntryResponse }>();

  $: posterUrl = tmdbImageUrl(item.poster_path, 'w200');
  $: itemHref = mediaHref(item);
  $: nextHref = nextEpisodeHref(item);
  $: nextCode = item.next_episode
    ? epCode(item.next_episode.season_number, item.next_episode.episode_number)
    : '';
</script>

<div class="glass-card-interactive p-4 flex flex-col justify-between gap-3.5 group">
  <div class="flex items-start gap-3.5">
    {#if posterUrl}
      <a href={itemHref} class="shrink-0">
        <img
          src={posterUrl}
          alt={item.title ?? ''}
          class="w-16 h-24 rounded-[12px] object-cover border border-white/10 shadow-md"
          loading="lazy"
        />
      </a>
    {:else}
      <div class="w-16 h-24 rounded-[12px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
        No Pic
      </div>
    {/if}

    <div class="min-w-0 flex-1 space-y-1.5">
      <div class="flex items-center justify-between gap-2">
        <span class="text-[10px] uppercase font-bold tracking-wider text-indigo-400">
          {libraryKindLabel(item.kind)}
        </span>
        {#if item.release_year}
          <span class="text-[10px] font-mono text-slate-500">{item.release_year}</span>
        {/if}
      </div>

      <a
        href={itemHref}
        class="block text-sm font-bold text-white hover:text-indigo-300 truncate transition-colors"
        title={item.title}
      >
        {item.title}
      </a>

      {#if item.next_episode}
        <a
          href={nextHref}
          class="inline-flex items-center gap-1.5 text-xs text-slate-300 hover:text-indigo-300 font-medium transition-colors"
        >
          <span>Up next:</span>
          <span class="text-indigo-400 font-mono font-bold">{nextCode}</span>
        </a>
      {/if}

      {#if item.total_episodes}
        <div class="pt-1">
          <ProgressBar
            current={item.episodes_watched ?? 0}
            total={item.total_episodes}
            compact={true}
          />
        </div>
      {/if}
    </div>
  </div>

  {#if item.next_episode}
    <button
      type="button"
      disabled={busy}
      on:click={() => dispatch('markNext', item)}
      class="btn-primary-action w-full disabled:opacity-50"
    >
      {#if busy}
        <span class="animate-spin text-xs">⟳</span>
        <span>Saving...</span>
      {:else}
        <span>✓</span>
        <span>Mark {nextCode} Watched</span>
      {/if}
    </button>
  {:else if showDetailsFallback}
    <a href={itemHref} class="glass-control w-full">
      View Details
    </a>
  {/if}
</div>
