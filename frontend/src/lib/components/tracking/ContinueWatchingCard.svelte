<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { LibraryEntryResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ProgressBar from './ProgressBar.svelte';
  import { tmdbImageUrl, mediaHref, nextEpisodeHref, libraryKindLabel } from '$lib/utils/media';
  import { epCode } from '$lib/utils/episodes';

  export let item: LibraryEntryResponse;
  export let busy = false;
  export let showDetailsFallback = false;
  export let compact = false;

  const dispatch = createEventDispatcher<{ markNext: LibraryEntryResponse }>();

  $: posterUrl = tmdbImageUrl(item.poster_path, 'w200');
  $: itemHref = mediaHref(item);
  $: nextHref = nextEpisodeHref(item);
  $: nextCode = item.next_episode
    ? epCode(item.next_episode.season_number, item.next_episode.episode_number)
    : '';
</script>

{#if compact}
  <div class="glass-card-interactive p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3 group">
    <div class="flex items-center gap-3 min-w-0 flex-1">
      {#if posterUrl}
        <a href={itemHref} class="shrink-0">
          <img
            src={posterUrl}
            alt={item.title ?? ''}
            class="w-10 h-14 rounded-[8px] object-cover border border-white/10"
            loading="lazy"
          />
        </a>
      {:else}
        <div class="w-10 h-14 rounded-[8px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[9px] text-slate-600 shrink-0">
          No Pic
        </div>
      {/if}

      <div class="min-w-0 flex-1 space-y-1">
        <div class="flex items-center gap-2 min-w-0">
          <span class="text-[10px] uppercase font-bold tracking-wider text-indigo-400 shrink-0">
            {libraryKindLabel(item.kind)}
          </span>
          <a
            href={itemHref}
            class="text-sm font-semibold text-white hover:text-indigo-300 truncate transition-colors"
            title={item.title}
          >
            {item.title}
          </a>
          {#if item.release_year}
            <span class="text-[11px] font-mono text-slate-500 shrink-0">{item.release_year}</span>
          {/if}
        </div>

        <div class="flex flex-wrap items-center gap-3 text-xs">
          {#if item.next_episode}
            <a
              href={nextHref}
              class="inline-flex items-center gap-1 text-slate-300 hover:text-indigo-300 font-medium transition-colors"
            >
              <span>Up next:</span>
              <span class="text-indigo-400 font-mono font-bold">{nextCode}</span>
            </a>
          {/if}
          {#if item.total_episodes}
            <div class="w-36 max-w-full">
              <ProgressBar
                current={item.episodes_watched ?? 0}
                total={item.total_episodes}
                compact={true}
              />
            </div>
          {/if}
        </div>
      </div>
    </div>

    <div class="shrink-0 sm:ml-2">
      {#if item.next_episode}
        <button
          type="button"
          disabled={busy}
          on:click={() => dispatch('markNext', item)}
          class="glass-control w-full sm:w-auto !h-8 hover:!border-indigo-400/45 hover:!bg-indigo-500/15 hover:!text-white disabled:opacity-50"
        >
          {#if busy}
            <Icon name="loader" className="w-3.5 h-3.5 animate-spin" />
            <span>Saving...</span>
          {:else}
            <Icon name="check" className="w-3.5 h-3.5 text-indigo-300" />
            <span>Mark {nextCode}</span>
          {/if}
        </button>
      {:else if showDetailsFallback}
        <a href={itemHref} class="glass-control w-full sm:w-auto !h-8">
          Details
        </a>
      {/if}
    </div>
  </div>
{:else}
  <div class="glass-card-interactive p-4 flex flex-col justify-between gap-3.5 group">
    <div class="flex items-start gap-3.5">
      {#if posterUrl}
        <a href={itemHref} class="shrink-0">
          <img
            src={posterUrl}
            alt={item.title ?? ''}
            class="w-16 h-24 rounded-[10px] object-cover border border-white/10"
            loading="lazy"
          />
        </a>
      {:else}
        <div class="w-16 h-24 rounded-[10px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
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
        class="glass-control w-full hover:!border-indigo-400/45 hover:!bg-indigo-500/15 hover:!text-white disabled:opacity-50"
      >
        {#if busy}
          <Icon name="loader" className="w-3.5 h-3.5 animate-spin" />
          <span>Saving...</span>
        {:else}
          <Icon name="check" className="w-3.5 h-3.5 text-indigo-300" />
          <span>Mark {nextCode} Watched</span>
        {/if}
      </button>
    {:else if showDetailsFallback}
      <a href={itemHref} class="glass-control w-full">
        View Details
      </a>
    {/if}
  </div>
{/if}
