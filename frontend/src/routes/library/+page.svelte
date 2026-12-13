<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type LibraryEntryResponse, type ListSummaryResponse } from '$lib/api';
  import LibraryGridView from '$lib/components/tracking/LibraryGridView.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  let kindFilter: '' | 'anime' | 'movie' | 'tv' = '';
  let statusFilter: '' | 'watching' | 'completed' | 'plan_to_watch' | 'dropped' = '';
  let sortBy: 'updated_at' | 'rating' | 'title' | 'release_year' = 'updated_at';
  let sortDir: 'asc' | 'desc' = 'desc';
  let searchQuery = '';
  let followedOnly = false;

  let items: LibraryEntryResponse[] = [];
  let userLists: ListSummaryResponse[] = [];
  let nextCursor: string | null = null;
  let loading = true;
  let loadingMore = false;
  let error: string | null = null;
  let activeRequestId = 0;
  let searchDebounceTimer: ReturnType<typeof setTimeout> | null = null;

  function syncUrl() {
    const params = new URLSearchParams();
    if (kindFilter) params.set('kind', kindFilter);
    if (statusFilter) params.set('status', statusFilter);
    const qs = params.toString();
    goto(qs ? `?${qs}` : '/library', { replaceState: true, noScroll: true, keepFocus: true });
  }

  function handleSearchInput() {
    if (searchDebounceTimer) clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(() => {
      fetchLibrary(true);
    }, 250);
  }

  async function fetchLibrary(reset = false) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset) {
      items = [];
      nextCursor = null;
    }

    const { data, error: apiErr } = await api.GET('/api/v1/library', {
      params: {
        query: {
          kind: kindFilter || undefined,
          status: statusFilter || undefined,
          is_followed: followedOnly ? true : undefined,
          q: searchQuery.trim() || undefined,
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

    if (apiErr || !data) {
      error = 'Failed to load library items.';
    } else {
      items = reset ? data.items : [...items, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
  }

  async function loadUserLists() {
    const { data } = await api.GET('/api/v1/lists');
    if (data) userLists = data;
  }

  onMount(() => {
    const urlKind = $page.url.searchParams.get('kind');
    if (urlKind === 'anime' || urlKind === 'movie' || urlKind === 'tv') {
      kindFilter = urlKind;
    }
    const urlStatus = $page.url.searchParams.get('status');
    if (
      urlStatus === 'watching' ||
      urlStatus === 'completed' ||
      urlStatus === 'plan_to_watch' ||
      urlStatus === 'dropped'
    ) {
      statusFilter = urlStatus;
    }
    void loadUserLists();
    fetchLibrary(true);
  });
</script>

<svelte:head>
  <title>Library — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">Library</h1>
      <p class="text-sm text-slate-400 mt-1">
        All your tracked Anime, Movies, and TV Shows in one place.
      </p>
    </div>

    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start sm:self-auto overflow-x-auto no-scrollbar max-w-full">
      {#each [
        { id: '', label: 'All' },
        { id: 'anime', label: 'Anime' },
        { id: 'movie', label: 'Movies' },
        { id: 'tv', label: 'TV Shows' }
      ] as tab (tab.id)}
        <button
          type="button"
          on:click={() => {
            kindFilter = tab.id as any;
            syncUrl();
            fetchLibrary(true);
          }}
          class="shrink-0 whitespace-nowrap px-3.5 py-1.5 rounded-[10px] text-xs font-semibold transition-all {kindFilter === tab.id
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {tab.label}
        </button>
      {/each}
    </div>
  </div>

  <LibraryGridView
    {items}
    status={statusFilter}
    {sortBy}
    {sortDir}
    {loading}
    {loadingMore}
    {error}
    {nextCursor}
    enableBulk={true}
    enableRandomPick={true}
    {userLists}
    allStatusesLabel="All Statuses"
    emptyMessage="No matching titles in your library."
    emptySubMessage="Explore Anime, Movies, or TV Shows to add titles to your library."
    on:statusChange={(e) => {
      statusFilter = e.detail;
      syncUrl();
      fetchLibrary(true);
    }}
    on:sortChange={(e) => {
      sortBy = e.detail.sortBy;
      sortDir = e.detail.sortDir;
      fetchLibrary(true);
    }}
    on:bulkComplete={() => fetchLibrary(true)}
    on:retry={() => fetchLibrary(true)}
    on:loadMore={() => fetchLibrary(false)}
  >
    <div slot="toolbar" class="flex flex-wrap items-center gap-3">
      <label class="inline-flex items-center gap-2 cursor-pointer text-xs text-slate-300 select-none">
        <input
          type="checkbox"
          bind:checked={followedOnly}
          on:change={() => fetchLibrary(true)}
          class="rounded bg-[#080a12] border-white/15 text-indigo-500 focus:ring-0"
        />
        <span>Following only</span>
      </label>

      <div class="relative flex-1 sm:w-60">
        <input
          type="text"
          bind:value={searchQuery}
          on:input={handleSearchInput}
          placeholder="Filter library titles..."
          aria-label="Filter library titles"
          class="glass-input w-full pl-8"
        />
        <span class="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
          <Icon name="search" className="w-3.5 h-3.5" />
        </span>
      </div>
    </div>
  </LibraryGridView>
</section>
