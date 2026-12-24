<script lang="ts">
  import { createEventDispatcher, onDestroy, onMount } from 'svelte';
  import { api, type LibraryEntryResponse, type ListSummaryResponse } from '$lib/api';
  import { titleProgress } from '$lib/utils/cards';
  import { mediaHref, statusOptions, type LibraryStatus, type MediaKind } from '$lib/utils/media';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ResultsGrid from '$lib/components/ui/ResultsGrid.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
  import LibraryBulkBar from './LibraryBulkBar.svelte';
  import LibraryTable from './LibraryTable.svelte';
  import MediaCard from './MediaCard.svelte';
  import RandomPickModal, { type RandomPickTarget } from './RandomPickModal.svelte';

  /** The user's library, for all sections or one. Loads its own data. */
  export let kind: MediaKind | '' = '';
  export let status: LibraryStatus | '' = '';
  export let emptyMessage = 'No matching titles in your library.';
  export let emptySubMessage: string | null = null;
  export let emptyActionLabel: string | null = null;

  const dispatch = createEventDispatcher<{ statusChange: void; emptyAction: void }>();

  type SortBy = 'updated_at' | 'rating' | 'title' | 'release_year';

  let statusTabs: { id: LibraryStatus | ''; label: string }[];
  $: statusTabs = [{ id: '', label: 'All' }, ...statusOptions(kind)];
  // Books and board games can't be followed
  $: canFollow = kind !== 'book' && kind !== 'boardgame';

  let sortBy: SortBy = 'updated_at';
  let sortDir: 'asc' | 'desc' = 'desc';
  let search = '';
  let followedOnly = false;
  let unratedOnly = false;
  let viewMode: 'grid' | 'table' = 'grid';

  let items: LibraryEntryResponse[] = [];
  let userLists: ListSummaryResponse[] = [];
  let nextCursor: string | null = null;
  let loading = true;
  let loadingMore = false;
  let error: string | null = null;
  let activeRequestId = 0;
  let searchTimer: ReturnType<typeof setTimeout> | undefined;

  let selectionMode = false;
  let selected: Record<string, boolean> = {};
  let randomOpen = false;
  let randomTarget: RandomPickTarget | null = null;

  $: selectedIds = items.filter((it) => selected[it.media_id]).map((it) => it.media_id);
  $: isFiltered = Boolean(search.trim() || followedOnly || unratedOnly);

  async function load(reset: boolean) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    const { data } = await api.GET('/api/v1/library', {
      params: {
        query: {
          kind: kind ? [kind] : undefined,
          status: status || undefined,
          is_followed: (canFollow && followedOnly) || undefined,
          unrated: unratedOnly || undefined,
          q: search.trim() || undefined,
          sort_by: sortBy,
          sort_dir: sortDir,
          limit: 40,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });
    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;
    if (!data) {
      error = 'Failed to load library items.';
      return;
    }
    items = reset ? data.items : [...items, ...data.items];
    nextCursor = data.next_cursor ?? null;
  }

  function reload(..._deps: unknown[]) {
    void load(true);
  }
  // Runs on mount, and again when the page switches section or status
  $: reload(kind, status);

  onMount(async () => {
    const { data } = await api.GET('/api/v1/lists');
    if (data) userLists = data;
  });
  onDestroy(() => clearTimeout(searchTimer));

  function handleSearchInput() {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(reload, 250);
  }

  function handleSortChange() {
    sortDir = sortBy === 'title' ? 'asc' : 'desc';
    reload();
  }

  function toggleSortDir() {
    sortDir = sortDir === 'desc' ? 'asc' : 'desc';
    reload();
  }

  function clearFilters() {
    search = '';
    followedOnly = false;
    unratedOnly = false;
    reload();
  }

  function toggleSelected(mediaId: string) {
    selected = { ...selected, [mediaId]: !selected[mediaId] };
  }

  function setSelectionMode(on: boolean) {
    selectionMode = on;
    selected = {};
  }

  function pickRandomItem() {
    const others = items.filter((it) => it.title !== randomTarget?.title);
    const candidates = others.length > 0 ? others : items;
    const chosen = candidates[Math.floor(Math.random() * candidates.length)];
    if (!chosen) return;
    randomTarget = {
      title: chosen.title ?? 'Untitled',
      kind: chosen.kind,
      releaseYear: chosen.release_year ?? null,
      posterPath: chosen.poster_path ?? null,
      href: mediaHref(chosen),
      rating: chosen.title_rating ?? null
    };
    randomOpen = true;
  }
</script>

<div class="glass-card p-3.5 space-y-3">
  <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
    <SegmentedTabs
      label="Library status"
      tabs={statusTabs}
      bind:value={status}
      on:change={() => dispatch('statusChange')}
    />
    <div class="relative w-full lg:w-64">
      <input
        type="search"
        bind:value={search}
        on:input={handleSearchInput}
        placeholder="Filter library titles..."
        aria-label="Filter library titles"
        class="glass-input w-full !pl-9"
      />
      <span class="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
        <Icon name="search" className="w-3.5 h-3.5" />
      </span>
    </div>
  </div>

  <div class="pt-3 border-t border-white/[0.08] flex flex-wrap items-center justify-between gap-3">
    <div class="flex flex-wrap items-center gap-x-4 gap-y-2">
      {#if canFollow}
        <ToggleSwitch bind:checked={followedOnly} label="Following only" on:change={reload} />
      {/if}
      <ToggleSwitch bind:checked={unratedOnly} label="Unrated" on:change={reload} />
    </div>

    <div class="flex flex-wrap items-center gap-2 sm:ml-auto">
      <div class="flex items-center gap-1.5">
        <select
          aria-label="Sort library by"
          bind:value={sortBy}
          on:change={handleSortChange}
          class="glass-input !py-1.5"
        >
          <option value="updated_at">Recently Updated</option>
          <option value="rating">Your Rating</option>
          <option value="release_year">Release Year</option>
          <option value="title">Title</option>
        </select>
        <button
          type="button"
          on:click={toggleSortDir}
          aria-label="Sort direction: {sortDir === 'desc' ? 'descending' : 'ascending'}"
          title={sortDir === 'desc' ? 'Descending' : 'Ascending'}
          class="glass-control !px-3 font-mono"
        >
          {sortDir === 'desc' ? '↓' : '↑'}
        </button>
      </div>

      <SegmentedTabs
        label="Layout"
        tabs={[
          { id: 'grid', label: 'Grid view', icon: 'grid', iconOnly: true },
          { id: 'table', label: 'Table view', icon: 'list', iconOnly: true }
        ]}
        bind:value={viewMode}
      />

      {#if items.length > 0}
        <button type="button" on:click={pickRandomItem} class="glass-control">Random Pick</button>
        <button
          type="button"
          aria-pressed={selectionMode}
          on:click={() => setSelectionMode(!selectionMode)}
          class="glass-control {selectionMode ? 'glass-control-active' : ''}"
        >
          {selectionMode ? 'Done' : 'Select'}
        </button>
      {/if}
    </div>
  </div>
</div>

{#if selectionMode && items.length > 0}
  <LibraryBulkBar
    {selectedIds}
    {userLists}
    {kind}
    on:selectAll={() => (selected = Object.fromEntries(items.map((it) => [it.media_id, true])))}
    on:clear={() => (selected = {})}
    on:done={() => {
      setSelectionMode(false);
      reload();
    }}
  />
{/if}

<ResultsGrid
  {loading}
  {loadingMore}
  {error}
  empty={items.length === 0}
  emptyMessage={isFiltered ? 'No titles match these filters.' : emptyMessage}
  emptySubMessage={isFiltered ? null : emptySubMessage}
  emptyActionLabel={isFiltered ? 'Clear Filters' : emptyActionLabel}
  hasMore={nextCursor !== null}
  plain={viewMode === 'table'}
  on:retry={reload}
  on:loadMore={() => load(false)}
  on:emptyAction={() => (isFiltered ? clearFilters() : dispatch('emptyAction'))}
>
  {#if viewMode === 'table'}
    <LibraryTable
      {items}
      {selectionMode}
      selectedIds={selected}
      on:toggleSelect={(e) => toggleSelected(e.detail)}
    />
  {:else}
    {#each items as item (item.media_id)}
      <MediaCard
        mediaId={item.media_id}
        kind={item.kind}
        title={item.title ?? 'Untitled'}
        releaseYear={item.release_year ?? null}
        posterPath={item.poster_path ?? null}
        tmdbId={item.tmdb_id ?? null}
        anilistId={item.anilist_id ?? null}
        externalId={item.external_id ?? null}
        progressText={titleProgress(item)}
        status={item.status}
        rating={item.title_rating ?? null}
        isAdult={item.is_adult ?? false}
        episodesWatched={item.episodes_watched}
        totalEpisodes={item.total_episodes ?? null}
        nextEpisode={item.next_episode ?? null}
        selectable={selectionMode}
        selected={Boolean(selected[item.media_id])}
        on:toggleSelect={() => toggleSelected(item.media_id)}
        on:statusUpdated={reload}
      />
    {/each}
  {/if}
</ResultsGrid>

<RandomPickModal
  open={randomOpen}
  item={randomTarget}
  canRepick={items.length > 1}
  on:close={() => (randomOpen = false)}
  on:repick={pickRandomItem}
/>
