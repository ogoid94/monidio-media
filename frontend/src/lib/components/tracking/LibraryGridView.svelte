<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api, type LibraryEntryResponse, type ListSummaryResponse } from '$lib/api';
  import { toast } from '$lib/stores/toast';
  import { mediaHref } from '$lib/utils/media';
  import MediaCard from './MediaCard.svelte';
  import RandomPickModal, { type RandomPickTarget } from './RandomPickModal.svelte';

  export let items: LibraryEntryResponse[] = [];
  export let status: '' | 'watching' | 'completed' | 'plan_to_watch' | 'dropped' = '';
  export let sortBy: 'updated_at' | 'rating' | 'title' | 'release_year' = 'updated_at';
  export let sortDir: 'asc' | 'desc' = 'desc';
  export let loading = false;
  export let loadingMore = false;
  export let error: string | null = null;
  export let nextCursor: string | null = null;
  export let allStatusesLabel = 'All';
  export let emptyMessage = 'No matching titles in your library.';
  export let emptySubMessage: string | null = null;
  export let emptyActionLabel: string | null = null;
  export let enableBulk = false;
  export let enableRandomPick = false;
  export let userLists: ListSummaryResponse[] = [];

  const dispatch = createEventDispatcher<{
    statusChange: '' | 'watching' | 'completed' | 'plan_to_watch' | 'dropped';
    sortChange: {
      sortBy: 'updated_at' | 'rating' | 'title' | 'release_year';
      sortDir: 'asc' | 'desc';
    };
    retry: void;
    loadMore: void;
    emptyAction: void;
    bulkComplete: void;
  }>();

  let selectionMode = false;
  let selectedIds: Record<string, boolean> = {};
  let bulkStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' = 'completed';
  let bulkListId = '';
  let applyingBulk = false;

  let randomOpen = false;
  let randomTarget: RandomPickTarget | null = null;

  $: statusTabs = [
    { id: '' as const, label: allStatusesLabel },
    { id: 'watching' as const, label: 'Watching' },
    { id: 'completed' as const, label: 'Completed' },
    { id: 'plan_to_watch' as const, label: 'Plan to Watch' },
    { id: 'dropped' as const, label: 'Dropped' }
  ];

  $: selectedMediaIds = items
    .filter((it) => selectedIds[it.media_id])
    .map((it) => it.media_id);

  $: if (userLists.length > 0 && !bulkListId) {
    bulkListId = userLists[0].id;
  }

  function handleSortChange(nextSort: 'updated_at' | 'rating' | 'title' | 'release_year') {
    const defaultDir = nextSort === 'title' ? 'asc' : 'desc';
    dispatch('sortChange', { sortBy: nextSort, sortDir: defaultDir });
  }

  function toggleSortDir() {
    dispatch('sortChange', {
      sortBy,
      sortDir: sortDir === 'desc' ? 'asc' : 'desc'
    });
  }

  function toggleSelectItem(mediaId: string) {
    selectedIds = { ...selectedIds, [mediaId]: !selectedIds[mediaId] };
  }

  function selectAllItems() {
    const next: Record<string, boolean> = {};
    for (const item of items) {
      next[item.media_id] = true;
    }
    selectedIds = next;
  }

  function clearSelection() {
    selectedIds = {};
  }

  function toggleSelectionMode() {
    selectionMode = !selectionMode;
    if (!selectionMode) {
      clearSelection();
    }
  }

  function pickRandomItem() {
    if (items.length === 0) return;
    const candidates =
      items.length > 1 && randomTarget
        ? items.filter((it) => it.title !== randomTarget?.title)
        : items;
    const chosen = candidates[Math.floor(Math.random() * candidates.length)];
    randomTarget = {
      title: chosen.title ?? 'Untitled',
      kind: chosen.kind,
      releaseYear: chosen.release_year ?? null,
      posterPath: chosen.poster_path ?? null,
      href: mediaHref({
        kind: chosen.kind,
        tmdb_id: chosen.tmdb_id ?? null,
        anilist_id: chosen.anilist_id ?? null
      }),
      rating: chosen.title_rating ?? null
    };
    randomOpen = true;
  }

  async function runBulkAction(action: 'set_status' | 'delete' | 'add_to_list') {
    if (selectedMediaIds.length === 0 || applyingBulk) return;
    if (action === 'add_to_list' && !bulkListId) {
      toast.error('Please select a list first.');
      return;
    }
    applyingBulk = true;
    try {
      const { data, response } = await api.POST('/api/v1/library/bulk', {
        body: {
          media_ids: selectedMediaIds,
          action,
          status: action === 'set_status' ? bulkStatus : undefined,
          list_id: action === 'add_to_list' ? bulkListId : undefined
        }
      });
      if (!response.ok || !data) {
        toast.error(`Bulk action failed (${response.status})`);
        return;
      }
      if (data.failed > 0) {
        toast.info(`Updated ${data.updated} items (${data.failed} skipped).`);
      } else {
        toast.success(`Updated ${data.updated} item${data.updated === 1 ? '' : 's'}.`);
      }
      clearSelection();
      selectionMode = false;
      dispatch('bulkComplete');
    } catch {
      toast.error('Failed to apply bulk action.');
    } finally {
      applyingBulk = false;
    }
  }
</script>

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

  <div class="flex flex-wrap items-center gap-2">
    <slot name="toolbar" />

    <!-- Sort Controls -->
    <div class="flex items-center gap-1.5">
      <select
        aria-label="Sort library by"
        value={sortBy}
        on:change={(e) => handleSortChange(e.currentTarget.value as any)}
        class="glass-input !py-1.5 !text-xs"
      >
        <option value="updated_at">Recently Updated</option>
        <option value="rating">Your Rating</option>
        <option value="release_year">Release Year</option>
        <option value="title">Title</option>
      </select>
      <button
        type="button"
        on:click={toggleSortDir}
        aria-label="Toggle sort direction"
        title={sortDir === 'desc' ? 'Descending' : 'Ascending'}
        class="glass-control !h-8 !px-2.5 font-mono text-xs"
      >
        {sortDir === 'desc' ? '↓' : '↑'}
      </button>
    </div>

    {#if enableRandomPick && status === 'plan_to_watch' && items.length > 0}
      <button
        type="button"
        on:click={pickRandomItem}
        class="glass-control !h-8 !px-3 text-xs !border-indigo-400/40 !text-indigo-200 hover:!bg-indigo-500/20"
      >
        Random Pick
      </button>
    {/if}

    {#if enableBulk && items.length > 0}
      <button
        type="button"
        on:click={toggleSelectionMode}
        class="glass-control !h-8 !px-3 text-xs {selectionMode ? 'glass-control-active' : ''}"
      >
        {selectionMode ? 'Done' : 'Select'}
      </button>
    {/if}
  </div>
</div>

{#if enableBulk && selectionMode && items.length > 0}
  <div class="glass-card p-3.5 border-indigo-400/35 flex flex-wrap items-center justify-between gap-3">
    <div class="flex items-center gap-2 text-xs">
      <span class="font-semibold text-indigo-200">{selectedMediaIds.length} selected</span>
      <button type="button" on:click={selectAllItems} class="glass-control !h-7 !px-2.5 !text-[11px]">
        Select All
      </button>
      <button type="button" on:click={clearSelection} class="glass-control !h-7 !px-2.5 !text-[11px]">
        Clear
      </button>
    </div>

    <div class="flex flex-wrap items-center gap-2">
      <div class="flex items-center gap-1.5">
        <select bind:value={bulkStatus} class="glass-input !py-1 !text-xs">
          <option value="watching">Watching</option>
          <option value="completed">Completed</option>
          <option value="plan_to_watch">Plan to Watch</option>
          <option value="dropped">Dropped</option>
        </select>
        <button
          type="button"
          disabled={selectedMediaIds.length === 0 || applyingBulk}
          on:click={() => runBulkAction('set_status')}
          class="btn-primary-action !py-1.5 !px-3 !text-xs disabled:opacity-50"
        >
          Set Status
        </button>
      </div>

      {#if userLists.length > 0}
        <div class="flex items-center gap-1.5">
          <select bind:value={bulkListId} class="glass-input !py-1 !text-xs max-w-[160px]">
            {#each userLists as lst (lst.id)}
              <option value={lst.id}>{lst.name}</option>
            {/each}
          </select>
          <button
            type="button"
            disabled={selectedMediaIds.length === 0 || applyingBulk}
            on:click={() => runBulkAction('add_to_list')}
            class="glass-control !h-8 !px-3 text-xs disabled:opacity-50"
          >
            Add to List
          </button>
        </div>
      {/if}

      <button
        type="button"
        disabled={selectedMediaIds.length === 0 || applyingBulk}
        on:click={() => runBulkAction('delete')}
        class="glass-control !h-8 !px-3 text-xs !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20 disabled:opacity-50"
      >
        Remove
      </button>
    </div>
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
        selectable={selectionMode}
        selected={Boolean(selectedIds[item.media_id])}
        on:toggleSelect={() => toggleSelectItem(item.media_id)}
        on:statusUpdated={() => dispatch('bulkComplete')}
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

<RandomPickModal
  open={randomOpen}
  item={randomTarget}
  canRepick={items.length > 1}
  on:close={() => (randomOpen = false)}
  on:repick={pickRandomItem}
/>
