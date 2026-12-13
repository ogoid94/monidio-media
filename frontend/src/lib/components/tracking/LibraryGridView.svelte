<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api, type LibraryEntryResponse, type ListSummaryResponse } from '$lib/api';
  import { toast } from '$lib/stores/toast';
  import { mediaHref, tmdbImageUrl, LIBRARY_STATUS_DOT, formatLibraryStatus, libraryKindLabel } from '$lib/utils/media';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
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
  let confirmBulkDelete = false;
  let viewMode: 'grid' | 'table' = 'grid';
  let unratedOnly = false;

  let randomOpen = false;
  let randomTarget: RandomPickTarget | null = null;

  $: displayedItems = unratedOnly ? items.filter((it) => it.title_rating == null) : items;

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
    confirmBulkDelete = false;
    selectedIds = { ...selectedIds, [mediaId]: !selectedIds[mediaId] };
  }

  function selectAllItems() {
    confirmBulkDelete = false;
    const next: Record<string, boolean> = {};
    for (const item of displayedItems) {
      next[item.media_id] = true;
    }
    selectedIds = next;
  }

  function clearSelection() {
    confirmBulkDelete = false;
    selectedIds = {};
  }

  function toggleSelectionMode() {
    selectionMode = !selectionMode;
    confirmBulkDelete = false;
    if (!selectionMode) {
      clearSelection();
    }
  }

  function pickRandomItem() {
    if (displayedItems.length === 0) return;
    const candidates =
      displayedItems.length > 1 && randomTarget
        ? displayedItems.filter((it) => it.title !== randomTarget?.title)
        : displayedItems;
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
      confirmBulkDelete = false;
      selectionMode = false;
      dispatch('bulkComplete');
    } catch {
      toast.error('Failed to apply bulk action.');
    } finally {
      applyingBulk = false;
    }
  }
</script>

<div class="glass-card p-3.5 space-y-3">
  <!-- Row 1: Status Tabs + Search -->
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
    <div class="glass-inset p-1 inline-flex items-center gap-1 shrink-0 overflow-x-auto no-scrollbar max-w-full">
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

    <slot name="search" />
  </div>

  <!-- Row 2: Filters (Left) + Sort, View & Actions (Right) -->
  <div class="pt-3 border-t border-white/[0.08] flex flex-wrap items-center justify-between gap-3">
    <div class="flex flex-wrap items-center gap-3">
      <slot name="filters" />
      <ToggleSwitch bind:checked={unratedOnly} label="Unrated" />
      <slot name="toolbar" />
    </div>

    <div class="flex flex-wrap items-center gap-2 ml-auto">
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

      <div class="glass-inset p-0.5 inline-flex items-center gap-0.5">
        <button
          type="button"
          on:click={() => (viewMode = 'grid')}
          aria-label="Grid view"
          title="Grid view"
          class="h-7 w-7 inline-flex items-center justify-center rounded-[6px] transition-colors {viewMode === 'grid'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          <Icon name="grid" className="w-3.5 h-3.5" />
        </button>
        <button
          type="button"
          on:click={() => (viewMode = 'table')}
          aria-label="Table view"
          title="Table view"
          class="h-7 w-7 inline-flex items-center justify-center rounded-[6px] transition-colors {viewMode === 'table'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          <Icon name="list" className="w-3.5 h-3.5" />
        </button>
      </div>

      {#if enableRandomPick && displayedItems.length > 0}
        <button
          type="button"
          on:click={pickRandomItem}
          class="glass-control !h-8 !px-3 text-xs !border-indigo-400/40 !text-indigo-200 hover:!bg-indigo-500/20"
        >
          Random Pick
        </button>
      {/if}

      {#if enableBulk && displayedItems.length > 0}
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
</div>

{#if enableBulk && selectionMode && displayedItems.length > 0}
  <div class="glass-card p-3.5 border-indigo-400/35 space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-3">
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
            class="btn-primary-action !h-8 !px-3 !text-xs disabled:opacity-50"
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
          on:click={() => (confirmBulkDelete = true)}
          class="glass-control !h-8 !px-3 text-xs !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20 disabled:opacity-50"
        >
          Remove
        </button>
      </div>
    </div>

    {#if confirmBulkDelete && selectedMediaIds.length > 0}
      <div class="p-3 rounded-[10px] bg-rose-950/40 border border-rose-500/40 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span class="text-rose-200 font-medium">
          Remove {selectedMediaIds.length} selected {selectedMediaIds.length === 1 ? 'entry' : 'entries'} and their watch history from your library?
        </span>
        <div class="flex items-center gap-2">
          <button
            type="button"
            disabled={applyingBulk}
            on:click={() => runBulkAction('delete')}
            class="px-3 py-1 rounded-[8px] bg-rose-600 hover:bg-rose-500 text-white font-semibold disabled:opacity-50"
          >
            {applyingBulk ? 'Removing...' : 'Confirm Remove'}
          </button>
          <button
            type="button"
            disabled={applyingBulk}
            on:click={() => (confirmBulkDelete = false)}
            class="glass-control !h-7 !px-2.5 !text-[11px]"
          >
            Cancel
          </button>
        </div>
      </div>
    {/if}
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
{:else if displayedItems.length === 0}
  <div class="glass-card p-12 text-center text-slate-400 space-y-2">
    <p class="text-sm font-medium text-white">
      {unratedOnly && items.length > 0 ? 'No unrated titles on this page.' : emptyMessage}
    </p>
    {#if emptySubMessage && !unratedOnly}
      <p class="text-xs text-slate-400">{emptySubMessage}</p>
    {/if}
    {#if emptyActionLabel && !unratedOnly}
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
  {#if viewMode === 'table'}
    <div class="glass-card overflow-x-auto">
      <table class="w-full text-left border-collapse text-xs">
        <thead>
          <tr class="border-b border-white/[0.08] text-[11px] uppercase tracking-wider text-slate-400">
            {#if selectionMode}
              <th class="py-3 pl-4 pr-2 w-8"></th>
            {/if}
            <th class="py-3 px-4 font-semibold">Title</th>
            <th class="py-3 px-3 font-semibold hidden sm:table-cell">Type</th>
            <th class="py-3 px-3 font-semibold hidden md:table-cell">Year</th>
            <th class="py-3 px-3 font-semibold">Progress</th>
            <th class="py-3 px-3 font-semibold">Rating</th>
            <th class="py-3 pl-3 pr-4 font-semibold">Status</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-white/[0.06]">
          {#each displayedItems as item (item.media_id)}
            {@const href = mediaHref({ kind: item.kind, tmdb_id: item.tmdb_id ?? null, anilist_id: item.anilist_id ?? null })}
            {@const poster = tmdbImageUrl(item.poster_path, 'w200')}
            <tr class="hover:bg-white/[0.03] transition-colors {selectedIds[item.media_id] ? 'bg-indigo-500/10' : ''}">
              {#if selectionMode}
                <td class="py-2.5 pl-4 pr-2">
                  <input
                    type="checkbox"
                    checked={Boolean(selectedIds[item.media_id])}
                    on:change={() => toggleSelectItem(item.media_id)}
                    aria-label="Select {item.title ?? 'item'}"
                    class="rounded bg-[#080a12] border-white/25 text-indigo-500 focus:ring-0"
                  />
                </td>
              {/if}
              <td class="py-2.5 px-4">
                <a {href} class="flex items-center gap-3 min-w-0 group">
                  {#if poster}
                    <img src={poster} alt="" class="w-8 h-11 rounded-[6px] object-cover border border-white/10 shrink-0" loading="lazy" />
                  {:else}
                    <div class="w-8 h-11 rounded-[6px] bg-[#080a12] border border-white/10 shrink-0"></div>
                  {/if}
                  <span class="font-semibold text-slate-100 group-hover:text-indigo-300 truncate max-w-[200px] sm:max-w-[300px]">
                    {item.title ?? 'Untitled'}
                  </span>
                </a>
              </td>
              <td class="py-2.5 px-3 text-slate-400 hidden sm:table-cell">{libraryKindLabel(item.kind)}</td>
              <td class="py-2.5 px-3 font-mono text-slate-400 hidden md:table-cell">{item.release_year ?? '—'}</td>
              <td class="py-2.5 px-3 font-mono text-slate-300 whitespace-nowrap">
                {#if item.kind === 'movie'}
                  —
                {:else}
                  {item.episodes_watched} / {item.total_episodes ?? '—'}
                {/if}
              </td>
              <td class="py-2.5 px-3 font-mono whitespace-nowrap">
                {#if item.title_rating != null}
                  <span class="text-amber-400 font-semibold">★ {item.title_rating}</span>
                {:else}
                  <span class="text-slate-500">—</span>
                {/if}
              </td>
              <td class="py-2.5 pl-3 pr-4 whitespace-nowrap">
                <span class="inline-flex items-center gap-1.5 text-slate-200">
                  <span class="w-2 h-2 rounded-full {LIBRARY_STATUS_DOT[item.status] ?? 'bg-slate-400'}"></span>
                  <span class="hidden sm:inline">{formatLibraryStatus(item.status)}</span>
                </span>
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {:else}
    <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5">
      {#each displayedItems as item (item.media_id)}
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
  {/if}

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
  canRepick={displayedItems.length > 1}
  on:close={() => (randomOpen = false)}
  on:repick={pickRandomItem}
/>
