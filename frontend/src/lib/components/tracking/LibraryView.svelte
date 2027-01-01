<script lang="ts">
  import { createEventDispatcher, onDestroy, onMount } from 'svelte';
  import { api, type LibraryEntryResponse, type ListSummaryResponse } from '$lib/api';
  import { titleProgress } from '$lib/utils/cards';
  import {
    OWNERSHIP_LABELS,
    isTitleKind,
    mediaHref,
    statusOptions,
    type LibraryStatus,
    type MediaKind,
    type Ownership
  } from '$lib/utils/media';
  import { edgeFade } from '$lib/utils/edgeFade';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ResultsGrid from '$lib/components/ui/ResultsGrid.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import SortControl from '$lib/components/ui/SortControl.svelte';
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
  const SORTS: { id: SortBy; label: string }[] = [
    { id: 'updated_at', label: 'Recently Updated' },
    { id: 'rating', label: 'Your Rating' },
    { id: 'release_year', label: 'Release Year' },
    { id: 'title', label: 'Title' }
  ];

  let statusTabs: { id: LibraryStatus | ''; label: string }[];
  $: statusTabs = [{ id: '', label: 'All' }, ...statusOptions(kind)];
  // Books and board games can't be followed
  $: canFollow = kind !== 'book' && kind !== 'boardgame';
  // Only books, board games and video games can be owned
  $: canOwn = kind === '' || isTitleKind(kind);

  let sortBy: SortBy = 'updated_at';
  let sortDir: 'asc' | 'desc' = 'desc';
  let search = '';
  let followedOnly = false;
  let unratedOnly = false;
  let ownership: Ownership | '' = '';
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
  $: isFiltered = Boolean(
    search.trim() || followedOnly || unratedOnly || (canOwn && ownership)
  );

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
          ownership: (canOwn && ownership) || undefined,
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

  function clearFilters() {
    search = '';
    followedOnly = false;
    unratedOnly = false;
    ownership = '';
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

<div class="glass-card flat-phone p-3.5 space-y-3">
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

  <div use:edgeFade class="control-row md:pt-3 md:border-t border-white/[0.08] flex md:flex-wrap items-center justify-between gap-3">
    <div class="max-md:contents flex flex-wrap items-center gap-x-4 gap-y-2">
      {#if canFollow}
        <ToggleSwitch bind:checked={followedOnly} label="Following only" on:change={reload} />
      {/if}
      <ToggleSwitch bind:checked={unratedOnly} label="Unrated" on:change={reload} />
      {#if canOwn}
        <select
          aria-label="Owned or wishlist"
          bind:value={ownership}
          on:change={reload}
          class="glass-input !py-1.5"
        >
          <option value="">Owned or not</option>
          {#each Object.entries(OWNERSHIP_LABELS).reverse() as [id, label] (id)}
            <option value={id}>{label}</option>
          {/each}
        </select>
      {/if}
    </div>

    <div class="max-md:contents flex flex-wrap items-center gap-2 ml-auto">
      <SortControl
        label="Sort library by"
        options={SORTS}
        value={sortBy}
        dir={sortDir}
        on:change={(e) => {
          ({ value: sortBy, dir: sortDir } = e.detail);
          reload();
        }}
      />

      <SegmentedTabs
        label="Layout"
        tabs={[
          { id: 'grid', label: 'Grid view', icon: 'grid', iconOnly: true },
          { id: 'table', label: 'Table view', icon: 'list', iconOnly: true }
        ]}
        bind:value={viewMode}
      />

      {#if items.length > 0}
        <button type="button" on:click={pickRandomItem} class="glass-control whitespace-nowrap">Random Pick</button>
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
  count={items.length}
  emptyMessage={isFiltered ? 'No titles match these filters.' : emptyMessage}
  emptySubMessage={isFiltered ? null : emptySubMessage}
  emptyActionLabel={isFiltered ? 'Clear Filters' : emptyActionLabel}
  hasMore={nextCursor !== null}
  plain={viewMode === 'table'}
  square={kind === 'boardgame'}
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
        ownership={item.ownership}
        square={kind === 'boardgame'}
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
