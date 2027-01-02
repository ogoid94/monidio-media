<script lang="ts">
  import { createEventDispatcher, onDestroy, onMount, tick } from 'svelte';
  import {
    api,
    type LibraryEntryResponse,
    type LibraryStatusSummary,
    type ListSummaryResponse
  } from '$lib/api';
  import { toast } from '$lib/stores/toast';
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
  import { isPhone } from '$lib/utils/overlay';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import PresetChips from '$lib/components/ui/PresetChips.svelte';
  import ResultsGrid from '$lib/components/ui/ResultsGrid.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import SortControl from '$lib/components/ui/SortControl.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
  import FilterPanel from './FilterPanel.svelte';
  import LibraryBulkBar from './LibraryBulkBar.svelte';
  import LibraryTable from './LibraryTable.svelte';
  import LibraryTiles from './LibraryTiles.svelte';
  import MediaCard from './MediaCard.svelte';
  import RandomPickModal, { type RandomPickTarget } from './RandomPickModal.svelte';

  /** The user's library, for all sections or one. Loads its own data. The `heading` stands in the row
   * of the search and filters, and the default slot between the tiles and the titles. */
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
  let lastPick: string | undefined;
  let picking = false;

  let summary: LibraryStatusSummary[] = [];
  let searchOpen = false;
  let searchField: HTMLInputElement | undefined;
  let menuOpen = false;

  $: menu = [
    {
      label: viewMode === 'grid' ? 'Show as table' : 'Show as covers',
      icon: viewMode === 'grid' ? 'list' : 'grid',
      needsTitles: false,
      run: () => (viewMode = viewMode === 'grid' ? 'table' : 'grid')
    },
    { label: 'Select titles', icon: 'check', needsTitles: true, run: () => setSelectionMode(true) },
    // On phones it floats next to Filters
    ...($isPhone
      ? []
      : [{ label: 'Random Pick', icon: 'shuffle', needsTitles: true, run: pickRandomItem }])
  ];

  $: chips = [
    ...(canFollow && followedOnly ? [{ id: 'followed', label: 'Following only' }] : []),
    ...(unratedOnly ? [{ id: 'unrated', label: 'Unrated' }] : []),
    ...(canOwn && ownership ? [{ id: 'ownership', label: OWNERSHIP_LABELS[ownership] }] : [])
  ];

  $: selectedIds = items.filter((it) => selected[it.media_id]).map((it) => it.media_id);
  $: isFiltered = Boolean(
    search.trim() || followedOnly || unratedOnly || (canOwn && ownership)
  );

  const filterQuery = () => ({
    kind: kind ? [kind] : undefined,
    status: status || undefined,
    is_followed: (canFollow && followedOnly) || undefined,
    unrated: unratedOnly || undefined,
    ownership: (canOwn && ownership) || undefined,
    q: search.trim() || undefined
  });

  async function load(reset: boolean) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    const { data } = await api.GET('/api/v1/library', {
      params: {
        query: {
          ...filterQuery(),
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

  async function loadSummary(of: MediaKind | '') {
    const { data } = await api.GET('/api/v1/library/summary', {
      params: { query: { kind: of ? [of] : undefined } }
    });
    if (data && of === kind) summary = data;
  }
  $: void loadSummary(kind);

  /** After a change to a title: the list and the numbers. */
  function refresh() {
    reload();
    void loadSummary(kind);
  }

  async function toggleSearch() {
    searchOpen = !searchOpen;
    if (searchOpen) {
      await tick();
      searchField?.focus();
    } else if (search) {
      search = '';
      reload();
    }
  }

  function removeChip(id: string) {
    if (id === 'followed') followedOnly = false;
    if (id === 'unrated') unratedOnly = false;
    if (id === 'ownership') ownership = '';
    reload();
  }

  function resetFilters() {
    followedOnly = false;
    unratedOnly = false;
    ownership = '';
    reload();
  }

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
    resetFilters();
  }

  function toggleSelected(mediaId: string) {
    selected = { ...selected, [mediaId]: !selected[mediaId] };
  }

  function setSelectionMode(on: boolean) {
    selectionMode = on;
    selected = {};
  }

  /** From all titles that match the filters, also those not loaded yet. */
  async function pickRandomItem() {
    if (picking) return;
    picking = true;
    const { data: chosen, response } = await api.GET('/api/v1/library/random', {
      params: { query: { ...filterQuery(), exclude: lastPick } }
    });
    picking = false;
    if (!response.ok) {
      toast.error(`Could not pick a title (${response.status})`);
      return;
    }
    if (!chosen) {
      toast.info('Nothing to pick from: these titles are only on your wishlist.');
      return;
    }
    lastPick = chosen.media_id;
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

<div class="flex flex-col gap-4 md:gap-5">
  <div class="flex flex-wrap items-center gap-2.5 {$$slots.heading ? '' : 'order-1'}">
    <div class="mr-auto min-w-0">
      <slot name="heading">
        <p class="text-base font-bold text-white">
          {status ? (statusOptions(kind).find((s) => s.id === status)?.label ?? '') : 'All titles'}
        </p>
      </slot>
    </div>

    {#if $isPhone}
      <button
        type="button"
        on:click={toggleSearch}
        aria-expanded={searchOpen}
        aria-label="Search your library"
        class="glass-control icon-action {searchOpen ? 'glass-control-active' : ''}"
      >
        <Icon name={searchOpen ? 'x' : 'search'} className="w-[18px] h-[18px]" />
      </button>
    {/if}
    {#if searchOpen || !$isPhone}
      <div class="relative {$isPhone ? 'order-last basis-full' : 'w-44 xl:w-64'}">
        <input
          type="search"
          bind:this={searchField}
          bind:value={search}
          on:input={handleSearchInput}
          placeholder="Search your library..."
          aria-label="Filter library titles"
          class="glass-input w-full !pl-9"
        />
        <span class="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
          <Icon name="search" className="w-3.5 h-3.5" />
        </span>
      </div>
    {/if}

    {#if !selectionMode}
      <FilterPanel
        title="Filters"
        activeCount={chips.length}
        {chips}
        signature={JSON.stringify([followedOnly, unratedOnly, ownership, sortBy, sortDir])}
        on:apply={() => reload()}
        on:reset={resetFilters}
        on:removeChip={(e) => removeChip(e.detail)}
      >
        <svelte:fragment slot="actions">
          {#if $isPhone}
            <button type="button" on:click={pickRandomItem} disabled={items.length === 0} class="dock-button">
              <Icon name="shuffle" className="w-4 h-4" /> Random
            </button>
          {:else}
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
          {/if}
        </svelte:fragment>
        <div class="space-y-4">
          {#if $isPhone}
            <div>
              <span class="block text-xs font-semibold text-slate-300 mb-1.5">Sort by</span>
              <SortControl
                label="Sort library by"
                options={SORTS}
                value={sortBy}
                dir={sortDir}
                on:change={(e) => ({ value: sortBy, dir: sortDir } = e.detail)}
              />
            </div>
          {/if}
          {#if canOwn}
            <PresetChips
              label="Owned"
              options={Object.entries(OWNERSHIP_LABELS)
                .reverse()
                .map(([value, label]) => ({ value, label }))}
              bind:value={ownership}
            />
          {/if}
          <div class="flex flex-wrap gap-x-6 gap-y-4">
            {#if canFollow}
              <ToggleSwitch bind:checked={followedOnly} label="Following only" />
            {/if}
            <ToggleSwitch bind:checked={unratedOnly} label="Unrated" />
          </div>
        </div>
      </FilterPanel>
    {/if}

    {#if selectionMode}
      <button type="button" on:click={() => setSelectionMode(false)} class="glass-control glass-control-active">
        Done
      </button>
    {:else}
      <div class="relative {menuOpen ? 'z-40' : ''}">
        <button
          type="button"
          on:click={() => (menuOpen = !menuOpen)}
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          aria-label="More actions"
          title="More actions"
          class="glass-control icon-action"
        >
          <Icon name="dots" className="w-5 h-5" />
        </button>
        {#if menuOpen}
          <Sheet title="Library" role="menu" width={210} align="right" on:close={() => (menuOpen = false)}>
            {#each menu as entry (entry.label)}
              <button
                type="button"
                role="menuitem"
                disabled={entry.needsTitles && items.length === 0}
                on:click={() => {
                  menuOpen = false;
                  entry.run();
                }}
                class="menu-row w-full text-slate-200 disabled:opacity-50"
              >
                <Icon name={entry.icon} className="w-[18px] h-[18px] text-slate-400 shrink-0" />
                {entry.label}
              </button>
            {/each}
          </Sheet>
        {/if}
      </div>
    {/if}
  </div>

  <LibraryTiles {kind} bind:status {summary} on:change={() => dispatch('statusChange')} />

  <slot />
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
      refresh();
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
        on:statusUpdated={refresh}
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
