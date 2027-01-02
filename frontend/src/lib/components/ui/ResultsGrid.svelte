<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { nearEnd } from '$lib/utils/overlay';

  /** Loading, error, empty and "load more" states around a list of titles. */
  export let loading = false;
  export let loadingMore = false;
  export let error: string | null = null;
  export let empty = false;
  export let emptyMessage: string;
  export let emptySubMessage: string | null = null;
  export let emptyActionLabel: string | null = null;
  export let hasMore = false;
  /** Number of titles shown; more are loaded while scrolling down. */
  export let count: number;
  /** Set when the content brings its own layout instead of poster cards. */
  export let plain = false;
  /** The cards have square pictures. */
  export let square = false;

  /** Whether the error came from loading more titles, so below the list, or from a new filter. */
  let moreFailed = false;
  $: if (loading || loadingMore) moreFailed = loadingMore;

  const dispatch = createEventDispatcher<{ retry: void; loadMore: void; emptyAction: void }>();
</script>

{#if loading && empty}
  <div class="media-grid animate-pulse" aria-busy="true" aria-label="Loading">
    {#each Array(10) as _}
      <div>
        <div class="{square ? 'aspect-square' : 'aspect-[2/3]'} rounded-[6px] bg-white/[0.06]"></div>
        <div class="pt-3 space-y-2">
          <div class="h-3 w-4/5 rounded bg-white/[0.07]"></div>
          <div class="h-2.5 w-1/3 rounded bg-white/[0.05]"></div>
        </div>
      </div>
    {/each}
  </div>
{:else if error && empty}
  <div class="glass-card p-8 text-center" role="alert">
    <p class="text-sm text-rose-400">{error}</p>
    <button type="button" on:click={() => dispatch('retry')} class="mt-4 glass-control">
      Try Again
    </button>
  </div>
{:else if empty}
  <div class="glass-card p-12 text-center space-y-2">
    <p class="text-sm font-medium text-slate-200">{emptyMessage}</p>
    {#if emptySubMessage}
      <p class="text-xs text-slate-400">{emptySubMessage}</p>
    {/if}
    {#if emptyActionLabel}
      <div class="pt-3">
        <button type="button" on:click={() => dispatch('emptyAction')} class="glass-control">
          {emptyActionLabel}
        </button>
      </div>
    {/if}
  </div>
{:else}
  {#if error && !moreFailed}
    <div class="glass-card px-4 py-3 flex items-center justify-between gap-3" role="alert">
      <p class="text-sm text-rose-400">{error} The titles below are the ones from before.</p>
      <button type="button" on:click={() => dispatch('retry')} class="glass-control shrink-0">
        Try Again
      </button>
    </div>
  {/if}
  <div
    class="transition-opacity duration-150 {plain ? '' : 'media-grid'} {loading || (error && !moreFailed) ? 'opacity-50' : ''}"
    aria-busy={loading}
  >
    <slot />
  </div>

  {#if error ? moreFailed : hasMore}
    <div
      use:nearEnd={{
        key: hasMore && !error ? count : null,
        busy: loading || loadingMore,
        load: () => dispatch('loadMore')
      }}
      class="flex flex-col items-center gap-2 pt-4"
    >
      {#if error}
        <p class="text-xs text-rose-400" role="alert">{error}</p>
      {/if}
      <button
        type="button"
        on:click={() => dispatch('loadMore')}
        disabled={loadingMore}
        class="glass-control px-6"
      >
        {loadingMore ? 'Loading...' : error ? 'Try Again' : 'Load More'}
      </button>
    </div>
  {/if}
{/if}
