<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { LibraryEntryResponse } from '$lib/api';
  import MediaCard from './MediaCard.svelte';

  export let items: LibraryEntryResponse[] = [];
  export let status: '' | 'watching' | 'completed' | 'plan_to_watch' | 'dropped' = '';
  export let loading = false;
  export let loadingMore = false;
  export let error: string | null = null;
  export let nextCursor: string | null = null;
  export let allStatusesLabel = 'All';
  export let emptyMessage = 'No matching titles in your library.';
  export let emptySubMessage: string | null = null;
  export let emptyActionLabel: string | null = null;

  const dispatch = createEventDispatcher<{
    statusChange: '' | 'watching' | 'completed' | 'plan_to_watch' | 'dropped';
    retry: void;
    loadMore: void;
    emptyAction: void;
  }>();

  $: statusTabs = [
    { id: '' as const, label: allStatusesLabel },
    { id: 'watching' as const, label: 'Watching' },
    { id: 'completed' as const, label: 'Completed' },
    { id: 'plan_to_watch' as const, label: 'Plan to Watch' },
    { id: 'dropped' as const, label: 'Dropped' }
  ];
</script>

{#if $$slots.toolbar}
  <div class="glass-card p-3.5 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
    <div class="glass-inset p-1 inline-flex items-center gap-1 overflow-x-auto no-scrollbar max-w-full">
      {#each statusTabs as tab (tab.id)}
        <button
          type="button"
          on:click={() => dispatch('statusChange', tab.id)}
          class="shrink-0 px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all whitespace-nowrap {status === tab.id
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {tab.label}
        </button>
      {/each}
    </div>
    <slot name="toolbar" />
  </div>
{:else}
  <div class="glass-inset p-1 inline-flex items-center gap-1 overflow-x-auto no-scrollbar max-w-full">
    {#each statusTabs as tab (tab.id)}
      <button
        type="button"
        on:click={() => dispatch('statusChange', tab.id)}
        class="shrink-0 px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all whitespace-nowrap {status === tab.id
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        {tab.label}
      </button>
    {/each}
  </div>
{/if}

{#if loading && items.length === 0}
  <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5 animate-pulse">
    {#each Array(10) as _}
      <div class="aspect-[2/3] glass-card"></div>
    {/each}
  </div>
{:else if error}
  <div class="glass-card p-6 text-center">
    <p class="text-sm text-rose-400">{error}</p>
    <button type="button" on:click={() => dispatch('retry')} class="mt-3 glass-control">
      Try Again
    </button>
  </div>
{:else if items.length === 0}
  <div class="glass-card p-12 text-center text-slate-400 space-y-2">
    <p class="text-sm font-medium text-white">{emptyMessage}</p>
    {#if emptySubMessage}
      <p class="text-xs text-slate-400">{emptySubMessage}</p>
    {/if}
    {#if emptyActionLabel}
      <button
        type="button"
        on:click={() => dispatch('emptyAction')}
        class="mt-4 btn-primary-action"
      >
        {emptyActionLabel}
      </button>
    {/if}
  </div>
{:else}
  <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5">
    {#each items as item (item.media_id)}
      <MediaCard
        mediaId={item.media_id}
        kind={item.kind}
        title={item.title ?? 'Untitled'}
        releaseYear={item.release_year ?? null}
        posterPath={item.poster_path ?? null}
        tmdbId={item.tmdb_id ?? null}
        anilistId={item.anilist_id ?? null}
        status={item.status}
        rating={item.title_rating ?? null}
        tmdbRating={(item as any).tmdb_vote_average ?? null}
        imdbRating={(item as any).imdb_rating ?? null}
        isAdult={item.is_adult ?? false}
        episodesWatched={item.episodes_watched}
        totalEpisodes={item.total_episodes ?? null}
        nextEpisode={item.next_episode ?? null}
      />
    {/each}
  </div>

  {#if nextCursor}
    <div class="flex justify-center pt-4">
      <button
        type="button"
        on:click={() => dispatch('loadMore')}
        disabled={loadingMore}
        class="glass-control px-5 disabled:opacity-50"
      >
        {loadingMore ? 'Loading...' : 'Load More'}
      </button>
    </div>
  {/if}
{/if}
