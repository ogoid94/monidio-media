<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, type ListSummaryResponse, type ListItemResponse } from '$lib/api';
  import { toast } from '$lib/stores/toast';
  import { getDayKey } from '$lib/utils/dates';
  import { mediaHref, tmdbImageUrl } from '$lib/utils/media';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ListItemRow from '$lib/components/tracking/ListItemRow.svelte';
  import RandomPickModal, { type RandomPickTarget } from '$lib/components/tracking/RandomPickModal.svelte';

  export let routeListId: string | null = null;

  let lists: ListSummaryResponse[] = [];
  let listsLoaded = false;
  let selectedListId: string | null = null;
  let activeFetchedListId: string | null = null;
  let loadSeq = 0;

  let items: ListItemResponse[] = [];
  let nextCursor: string | null = null;
  let loading = false;
  let loadingMore = false;
  let notFoundError: string | null = null;
  let listGrouping: 'order' | 'day' | 'kind' = 'order';

  let selectionMode = false;
  let selectedIds: Record<string, boolean> = {};
  let removingBulk = false;

  let randomOpen = false;
  let randomTarget: RandomPickTarget | null = null;

  $: selectedMediaIds = items
    .filter((it) => selectedIds[it.media_id])
    .map((it) => it.media_id);

  // Create form
  let showCreateForm = false;
  let newName = '';
  let newDescription = '';
  let creating = false;
  let createError: string | null = null;

  // Delete confirmation
  let confirmDeleteList = false;

  // Drag-and-drop state
  let dragIndex: number | null = null;
  let dragOverIndex: number | null = null;

  // Inline Add Title search state
  interface AddSearchHit {
    key: string;
    kind: 'movie' | 'tv' | 'anime';
    title: string;
    year: number | null;
    poster: string | null;
    tmdbId: number | null;
    anilistId: number | null;
    mediaId: string | null;
  }
  let addQuery = '';
  let addSearching = false;
  let addDropdownOpen = false;
  let addResults: AddSearchHit[] = [];
  let addingKey: string | null = null;
  let addSearchTimer: ReturnType<typeof setTimeout> | null = null;
  let addContainerEl: HTMLElement | null = null;

  // Edit form (custom lists only)
  let editing = false;
  let editName = '';
  let editDescription = '';
  let savingEdit = false;
  let editError: string | null = null;

  $: selectedList = lists.find((l) => l.id === selectedListId) ?? null;

  $: if (listsLoaded) {
    resolveRouteTarget(routeListId);
  }

  function resolveRouteTarget(targetId: string | null) {
    if (targetId !== null) {
      const match = lists.find((l) => l.id === targetId);
      if (match) {
        notFoundError = null;
        selectedListId = targetId;
        if (activeFetchedListId !== targetId) {
          editing = false;
          confirmDeleteList = false;
          editError = null;
          void loadListItems(targetId);
        }
      } else {
        selectedListId = null;
        activeFetchedListId = null;
        items = [];
        nextCursor = null;
        editing = false;
        editError = null;
        notFoundError = 'This list could not be found.';
      }
    } else {
      notFoundError = null;
      if (lists.length > 0) {
        const favList =
          lists.find((l) => l.kind === 'favourites') ??
          lists.find((l) => /favou?rit/i.test(l.name)) ??
          lists[0];
        const defaultId = favList.id;
        selectedListId = defaultId;
        if (activeFetchedListId !== defaultId) {
          editing = false;
          confirmDeleteList = false;
          editError = null;
          void loadListItems(defaultId);
        }
      } else {
        selectedListId = null;
        activeFetchedListId = null;
        items = [];
        nextCursor = null;
      }
    }
  }

  async function loadLists() {
    const { data } = await api.GET('/api/v1/lists');
    if (data) {
      lists = data;
      listsLoaded = true;
    }
  }

  async function loadListItems(listId: string, cursor?: string | null) {
    const seq = ++loadSeq;
    if (cursor) {
      loadingMore = true;
    } else {
      loading = true;
      items = [];
      nextCursor = null;
    }

    try {
      const { data } = await api.GET('/api/v1/lists/{list_id}/items', {
        params: {
          path: { list_id: listId },
          query: cursor ? { limit: 100, cursor } : { limit: 100 }
        }
      });
      if (seq !== loadSeq) return;
      if (cursor) {
        items = [...items, ...(data?.items ?? [])];
      } else {
        items = data?.items ?? [];
        activeFetchedListId = listId;
      }
      nextCursor = data?.next_cursor ?? null;
    } finally {
      if (seq === loadSeq) {
        loading = false;
        loadingMore = false;
      }
    }
  }

  async function createList() {
    const trimmed = newName.trim();
    if (!trimmed) {
      createError = 'List name cannot be empty.';
      return;
    }
    creating = true;
    createError = null;
    try {
      const { data, response } = await api.POST('/api/v1/lists', {
        body: { name: trimmed, description: newDescription.trim() || null }
      });
      if (response.ok && data) {
        newName = '';
        newDescription = '';
        showCreateForm = false;
        await loadLists();
        await goto(`/lists/${data.id}`);
      } else {
        createError = `Failed to create list (${response.status}).`;
      }
    } finally {
      creating = false;
    }
  }

  function startEdit() {
    if (!selectedList || selectedList.kind !== 'custom') return;
    editName = selectedList.name;
    editDescription = selectedList.description ?? '';
    editError = null;
    editing = true;
  }

  function cancelEdit() {
    editing = false;
    editError = null;
  }

  async function saveListEdit() {
    if (!selectedList || selectedList.kind !== 'custom') return;
    const trimmedName = editName.trim();
    if (!trimmedName) {
      editError = 'List name cannot be empty.';
      return;
    }
    const trimmedDesc = editDescription.trim();
    savingEdit = true;
    editError = null;
    try {
      const { data, response } = await api.PATCH('/api/v1/lists/{list_id}', {
        params: { path: { list_id: selectedList.id } },
        body: {
          name: trimmedName,
          description: trimmedDesc || null
        }
      });
      if (response.ok && data) {
        lists = lists.map((l) => (l.id === data.id ? data : l));
        editing = false;
        editError = null;
        toast.success('List updated.');
      } else {
        editError = `Failed to update list (${response.status}).`;
      }
    } finally {
      savingEdit = false;
    }
  }

  async function deleteList(listId: string) {
    const { response } = await api.DELETE('/api/v1/lists/{list_id}', {
      params: { path: { list_id: listId } }
    });
    if (response.ok) {
      selectedListId = null;
      activeFetchedListId = null;
      editing = false;
      confirmDeleteList = false;
      editError = null;
      await loadLists();
      await goto('/lists');
    }
  }

  async function removeItem(mediaId: string) {
    if (!selectedListId) return;
    const { response } = await api.DELETE('/api/v1/lists/{list_id}/items/{media_id}', {
      params: { path: { list_id: selectedListId, media_id: mediaId } }
    });
    if (response.ok) {
      items = items.filter((i) => i.media_id !== mediaId);
      await loadLists();
    }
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

  async function bulkRemoveSelected() {
    if (!selectedListId || selectedMediaIds.length === 0 || removingBulk) return;
    removingBulk = true;
    try {
      const { data, response } = await api.POST('/api/v1/lists/{list_id}/items/bulk-remove', {
        params: { path: { list_id: selectedListId } },
        body: { media_ids: selectedMediaIds }
      });
      if (!response.ok || !data) {
        toast.error(`Failed to remove items (${response.status})`);
        return;
      }
      const removedSet = new Set(selectedMediaIds);
      items = items.filter((it) => !removedSet.has(it.media_id));
      clearSelection();
      selectionMode = false;
      toast.success(`Removed ${data.updated} item${data.updated === 1 ? '' : 's'} from list.`);
      await loadLists();
    } catch {
      toast.error('Failed to remove selected items.');
    } finally {
      removingBulk = false;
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
      title: chosen.title,
      kind: chosen.kind,
      releaseYear: chosen.release_year ?? null,
      posterPath: chosen.poster_path ?? null,
      href: mediaHref(chosen)
    };
    randomOpen = true;
  }

  async function moveItem(index: number, delta: number) {
    if (!selectedListId) return;
    const target = index + delta;
    if (target < 0 || target >= items.length) return;
    const copy = [...items];
    const [moved] = copy.splice(index, 1);
    copy.splice(target, 0, moved);
    items = copy;

    const { data } = await api.PUT('/api/v1/lists/{list_id}/order', {
      params: { path: { list_id: selectedListId } },
      body: { media_ids: items.map((i) => i.media_id) }
    });
    if (data) items = data;
  }

  async function handleDropReorder(targetIndex: number) {
    if (!selectedListId || dragIndex === null || dragIndex === targetIndex) {
      dragIndex = null;
      dragOverIndex = null;
      return;
    }
    const copy = [...items];
    const [moved] = copy.splice(dragIndex, 1);
    copy.splice(targetIndex, 0, moved);
    items = copy;
    dragIndex = null;
    dragOverIndex = null;

    const { data } = await api.PUT('/api/v1/lists/{list_id}/order', {
      params: { path: { list_id: selectedListId } },
      body: { media_ids: items.map((i) => i.media_id) }
    });
    if (data) items = data;
  }

  function handleAddSearchInput() {
    if (addSearchTimer) clearTimeout(addSearchTimer);
    const q = addQuery.trim();
    if (q.length < 2) {
      addResults = [];
      addSearching = false;
      return;
    }
    addDropdownOpen = true;
    addSearchTimer = setTimeout(() => {
      void executeAddSearch(q);
    }, 250);
  }

  async function executeAddSearch(q: string) {
    addSearching = true;
    try {
      const [movRes, tvRes, aniRes] = await Promise.all([
        api.GET('/api/v1/movies', { params: { query: { mode: 'search', q } } }),
        api.GET('/api/v1/tv', { params: { query: { mode: 'search', q } } }),
        api.GET('/api/v1/anime', { params: { query: { q, limit: 4 } } })
      ]);
      const movies: AddSearchHit[] = (movRes.data?.items ?? []).slice(0, 3).map((m) => ({
        key: `movie:${m.tmdb_id}`,
        kind: 'movie',
        title: m.title,
        year: m.release_year ?? null,
        poster: tmdbImageUrl(m.poster_path, 'w200'),
        tmdbId: m.tmdb_id,
        anilistId: null,
        mediaId: null
      }));
      const shows: AddSearchHit[] = (tvRes.data?.items ?? []).slice(0, 3).map((s) => ({
        key: `tv:${s.tmdb_id}`,
        kind: 'tv',
        title: s.title,
        year: s.release_year ?? null,
        poster: tmdbImageUrl(s.poster_path, 'w200'),
        tmdbId: s.tmdb_id,
        anilistId: null,
        mediaId: null
      }));
      const anime: AddSearchHit[] = (aniRes.data?.items ?? []).slice(0, 3).map((a) => ({
        key: `anime:${a.anilist_id}`,
        kind: 'anime',
        title: a.display_title,
        year: a.season_year ?? null,
        poster: a.cover_image ?? null,
        tmdbId: null,
        anilistId: a.anilist_id,
        mediaId: a.media_id ?? null
      }));
      addResults = [...movies, ...shows, ...anime].slice(0, 8);
    } catch {
      addResults = [];
    } finally {
      addSearching = false;
    }
  }

  async function addTitleToList(hit: AddSearchHit) {
    if (!selectedListId || addingKey) return;
    addingKey = hit.key;
    try {
      let mediaId = hit.mediaId;
      if (!mediaId && hit.kind === 'movie' && hit.tmdbId) {
        const res = await api.GET('/api/v1/movies/{tmdb_id}', {
          params: { path: { tmdb_id: hit.tmdbId } }
        });
        mediaId = res.data?.media_id ?? null;
      } else if (!mediaId && hit.kind === 'tv' && hit.tmdbId) {
        const res = await api.GET('/api/v1/tv/{tmdb_id}', {
          params: { path: { tmdb_id: hit.tmdbId } }
        });
        mediaId = res.data?.media_id ?? null;
      } else if (!mediaId && hit.kind === 'anime' && hit.anilistId) {
        const res = await api.GET('/api/v1/anime/{anilist_id}', {
          params: { path: { anilist_id: hit.anilistId } }
        });
        mediaId = res.data?.media_id ?? null;
      }

      if (!mediaId) {
        toast.error(`Could not resolve "${hit.title}" to add to list.`);
        return;
      }

      if (items.some((it) => it.media_id === mediaId)) {
        toast.info(`"${hit.title}" is already in this list.`);
        return;
      }

      const { response } = await api.POST('/api/v1/lists/{list_id}/items', {
        params: { path: { list_id: selectedListId } },
        body: { media_id: mediaId }
      });
      if (response.ok) {
        toast.success(`Added "${hit.title}" to list.`);
        addQuery = '';
        addResults = [];
        addDropdownOpen = false;
        await Promise.all([loadListItems(selectedListId), loadLists()]);
      } else {
        toast.error(`Failed to add "${hit.title}" (${response.status}).`);
      }
    } catch {
      toast.error(`Failed to add "${hit.title}" to list.`);
    } finally {
      addingKey = null;
    }
  }

  function handleWindowPointerDown(e: PointerEvent) {
    if (addDropdownOpen && addContainerEl && !addContainerEl.contains(e.target as Node)) {
      addDropdownOpen = false;
    }
  }

  $: dayGroups = ((): { day: string; items: ListItemResponse[] }[] => {
    if (listGrouping !== 'day') return [];
    const map = new Map<string, ListItemResponse[]>();
    for (const item of items) {
      const day = getDayKey(item.added_at);
      if (!map.has(day)) map.set(day, []);
      map.get(day)!.push(item);
    }
    return Array.from(map.entries()).map(([day, groupedItems]) => ({
      day,
      items: groupedItems
    }));
  })();

  $: kindGroups = ((): { label: string; kind: string; items: ListItemResponse[] }[] => {
    if (listGrouping !== 'kind') return [];
    const order = [
      { kind: 'movie', label: 'Movies' },
      { kind: 'tv', label: 'TV Shows' },
      { kind: 'anime', label: 'Anime' }
    ];
    return order
      .map((g) => ({
        ...g,
        items: items.filter((i) => i.kind === g.kind)
      }))
      .filter((g) => g.items.length > 0);
  })();

  onMount(loadLists);
</script>

<svelte:window on:pointerdown={handleWindowPointerDown} />

<svelte:head>
  <title>{selectedList ? `${selectedList.name} — Lists — Monidio Media` : 'Lists — Monidio Media'}</title>
</svelte:head>

<section class="space-y-6">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-white">Lists</h1>
  </div>

  <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
    <!-- Left Column: Lists + Collapsible Create Form -->
    <div class="space-y-4">
      <div class="glass-card p-4 space-y-2">
        <div class="flex items-center justify-between px-1 pb-1">
          <span class="bento-label">Your Collections</span>
          <button
            type="button"
            on:click={() => {
              showCreateForm = !showCreateForm;
              createError = null;
            }}
            class="glass-control !h-7 !px-2.5 !text-[11px]"
          >
            <Icon name={showCreateForm ? 'x' : 'plus'} className="w-3 h-3" />
            <span>{showCreateForm ? 'Close' : 'New List'}</span>
          </button>
        </div>

        {#if showCreateForm}
          <form on:submit|preventDefault={createList} class="glass-inset p-3.5 space-y-3 mb-2">
            <div>
              <label for="new-list-name" class="block text-xs text-slate-400 mb-1">List Name</label>
              <input
                id="new-list-name"
                type="text"
                required
                maxlength="120"
                bind:value={newName}
                placeholder="e.g. Sci-Fi Classics"
                class="glass-input w-full"
              />
            </div>
            <div>
              <label for="new-list-desc" class="block text-xs text-slate-400 mb-1">Description</label>
              <input
                id="new-list-desc"
                type="text"
                maxlength="2000"
                bind:value={newDescription}
                placeholder="Optional description..."
                class="glass-input w-full"
              />
            </div>
            {#if createError}
              <p class="text-xs text-rose-400 font-medium">{createError}</p>
            {/if}
            <div class="flex items-center gap-2">
              <button
                type="submit"
                disabled={creating}
                class="btn-primary-action flex-1 !h-8 disabled:opacity-50"
              >
                {creating ? 'Creating...' : 'Create List'}
              </button>
              <button
                type="button"
                on:click={() => (showCreateForm = false)}
                class="glass-control !h-8"
              >
                Cancel
              </button>
            </div>
          </form>
        {/if}

        {#each lists as lst (lst.id)}
          <a
            href="/lists/{lst.id}"
            class="w-full text-left p-3 rounded-[10px] border transition-colors flex items-center justify-between {selectedListId === lst.id
              ? 'glass-control-active'
              : 'glass-inset hover:border-white/15 text-slate-300'}"
          >
            <div class="min-w-0 pr-2">
              <p class="text-xs font-semibold flex items-center gap-1.5 truncate">
                {#if lst.kind === 'favourites'}
                  <span class="text-rose-400">♥</span>
                {/if}
                <span>{lst.name}</span>
              </p>
              {#if lst.description}
                <p class="text-[11px] text-slate-400 truncate max-w-[180px] mt-0.5">{lst.description}</p>
              {/if}
            </div>
            <span class="text-xs text-slate-400 font-mono shrink-0">{lst.item_count}</span>
          </a>
        {/each}
      </div>
    </div>

    <!-- Right Column: Selected List Items -->
    <div class="md:col-span-2 space-y-4">
      {#if notFoundError}
        <div class="glass-card p-8 text-center space-y-3">
          <p class="text-sm text-rose-300 font-medium">{notFoundError}</p>
          <a href="/lists" class="glass-control inline-flex">Back to Lists</a>
        </div>
      {:else if selectedList}
        <div class="glass-card p-5 space-y-4">
          {#if editing && selectedList.kind === 'custom'}
            <form on:submit|preventDefault={saveListEdit} class="space-y-3.5">
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label for="edit-list-name" class="block text-xs text-slate-400 mb-1">List Name</label>
                  <input
                    id="edit-list-name"
                    type="text"
                    required
                    maxlength="120"
                    bind:value={editName}
                    class="glass-input w-full"
                  />
                </div>
                <div>
                  <label for="edit-list-desc" class="block text-xs text-slate-400 mb-1">Description</label>
                  <input
                    id="edit-list-desc"
                    type="text"
                    maxlength="2000"
                    bind:value={editDescription}
                    placeholder="Optional description..."
                    class="glass-input w-full"
                  />
                </div>
              </div>

              {#if editError}
                <div class="p-2.5 rounded-[10px] bg-rose-500/15 border border-rose-400/35 text-xs text-rose-300">
                  {editError}
                </div>
              {/if}

              <div class="flex items-center gap-2.5">
                <button
                  type="submit"
                  disabled={savingEdit}
                  class="btn-primary-action disabled:opacity-50"
                >
                  {savingEdit ? 'Saving...' : 'Save'}
                </button>
                <button
                  type="button"
                  disabled={savingEdit}
                  on:click={cancelEdit}
                  class="glass-control disabled:opacity-50"
                >
                  Cancel
                </button>
              </div>
            </form>
          {:else}
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <h2 class="text-lg font-bold text-white flex items-center gap-2">
                  {#if selectedList.kind === 'favourites'}
                    <span class="text-rose-400">♥</span>
                  {/if}
                  <span>{selectedList.name}</span>
                </h2>
                {#if selectedList.description}
                  <p class="text-xs text-slate-400 mt-0.5">{selectedList.description}</p>
                {/if}
              </div>

              <div class="flex flex-wrap items-center gap-2.5">
                <!-- Grouping Switcher -->
                <div class="glass-inset p-1 inline-flex items-center gap-1 overflow-x-auto no-scrollbar max-w-full">
                  {#each [
                    { id: 'order', label: 'List Order' },
                    { id: 'day', label: 'By Day Added' },
                    { id: 'kind', label: 'By Media Type' }
                  ] as opt}
                    <button
                      type="button"
                      on:click={() => (listGrouping = opt.id as 'order' | 'day' | 'kind')}
                      class="shrink-0 whitespace-nowrap px-2.5 py-1 rounded-[10px] text-xs font-semibold transition-all {listGrouping === opt.id
                        ? 'glass-control-active'
                        : 'text-slate-400 hover:text-white'}"
                    >
                      {opt.label}
                    </button>
                  {/each}
                </div>

                {#if items.length > 0}
                  <button
                    type="button"
                    on:click={pickRandomItem}
                    class="glass-control !border-indigo-400/40 !text-indigo-200 hover:!bg-indigo-500/20"
                  >
                    Random Pick
                  </button>
                  <button
                    type="button"
                    on:click={toggleSelectionMode}
                    class="glass-control {selectionMode ? 'glass-control-active' : ''}"
                  >
                    {selectionMode ? 'Done' : 'Select'}
                  </button>
                {/if}

                {#if selectedList.kind === 'custom'}
                  <button
                    type="button"
                    on:click={startEdit}
                    class="glass-control"
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    on:click={() => (confirmDeleteList = true)}
                    class="glass-control !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
                  >
                    Delete List
                  </button>
                {/if}
              </div>
            </div>

            {#if confirmDeleteList && selectedList.kind === 'custom'}
              <div class="p-3 rounded-[10px] bg-rose-950/40 border border-rose-500/40 flex flex-wrap items-center justify-between gap-2 text-xs">
                <span class="text-rose-200 font-medium">
                  Delete "{selectedList.name}" permanently?
                </span>
                <div class="flex items-center gap-2">
                  <button
                    type="button"
                    on:click={() => selectedList && deleteList(selectedList.id)}
                    class="px-3 py-1 rounded-[8px] bg-rose-600 hover:bg-rose-500 text-white font-semibold"
                  >
                    Confirm Delete
                  </button>
                  <button
                    type="button"
                    on:click={() => (confirmDeleteList = false)}
                    class="glass-control !h-7 !px-2.5 !text-[11px]"
                  >
                    Cancel
                  </button>
                </div>
              </div>
            {/if}

            <!-- Inline Add Title to List -->
            <div bind:this={addContainerEl} class="relative pt-1">
              <div class="relative">
                <input
                  type="text"
                  bind:value={addQuery}
                  on:input={handleAddSearchInput}
                  on:focus={() => addQuery.trim().length >= 2 && (addDropdownOpen = true)}
                  placeholder="Add a movie, TV show, or anime to this list..."
                  aria-label="Add title to list"
                  class="glass-input w-full pl-8"
                />
                <span class="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
                  <Icon name="plus" className="w-3.5 h-3.5" />
                </span>
              </div>

              {#if addDropdownOpen && addQuery.trim().length >= 2}
                <div class="glass-popover absolute left-0 right-0 top-full mt-1.5 z-40 max-h-72 overflow-y-auto p-1.5 space-y-1">
                  {#if addSearching}
                    <div class="p-3 text-xs text-slate-400 text-center">Searching...</div>
                  {:else if addResults.length === 0}
                    <div class="p-3 text-xs text-slate-400 text-center">No matching titles found.</div>
                  {:else}
                    {#each addResults as hit (hit.key)}
                      <div class="flex items-center justify-between gap-2.5 p-2 rounded-[8px] hover:bg-white/[0.05]">
                        <div class="flex items-center gap-2.5 min-w-0">
                          {#if hit.poster}
                            <img src={hit.poster} alt="" class="w-7 h-10 rounded-[5px] object-cover border border-white/10 shrink-0" loading="lazy" />
                          {:else}
                            <div class="w-7 h-10 rounded-[5px] bg-[#080a12] border border-white/10 shrink-0"></div>
                          {/if}
                          <div class="min-w-0">
                            <p class="text-xs font-semibold text-slate-100 truncate">{hit.title}</p>
                            <p class="text-[10px] font-mono text-slate-400">{hit.year ?? 'TBA'} · {hit.kind.toUpperCase()}</p>
                          </div>
                        </div>
                        <button
                          type="button"
                          disabled={addingKey === hit.key}
                          on:click={() => addTitleToList(hit)}
                          class="glass-control !h-7 !px-2.5 !text-[11px] shrink-0"
                        >
                          {addingKey === hit.key ? 'Adding...' : '+ Add'}
                        </button>
                      </div>
                    {/each}
                  {/if}
                </div>
              {/if}
            </div>
          {/if}
        </div>

        {#if selectionMode && items.length > 0}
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
            <button
              type="button"
              disabled={selectedMediaIds.length === 0 || removingBulk}
              on:click={bulkRemoveSelected}
              class="glass-control !h-8 !px-3 text-xs !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20 disabled:opacity-50"
            >
              {removingBulk ? 'Removing...' : 'Remove Selected'}
            </button>
          </div>
        {/if}

        {#if items.length > 0}
          {#if listGrouping === 'order'}
            <div class="space-y-2.5">
              {#each items as item, idx (item.media_id)}
                <ListItemRow
                  {item}
                  index={idx}
                  totalItems={items.length}
                  selectable={selectionMode}
                  selected={Boolean(selectedIds[item.media_id])}
                  isDragOver={dragOverIndex === idx && dragIndex !== idx}
                  on:toggleSelect={(e) => toggleSelectItem(e.detail)}
                  on:move={(e) => moveItem(e.detail.index, e.detail.delta)}
                  on:remove={(e) => removeItem(e.detail)}
                  on:dragStart={(e) => (dragIndex = e.detail)}
                  on:dragOver={(e) => (dragOverIndex = e.detail)}
                  on:dragEnd={() => {
                    dragIndex = null;
                    dragOverIndex = null;
                  }}
                  on:dropItem={(e) => handleDropReorder(e.detail)}
                />
              {/each}
            </div>

          {:else if listGrouping === 'day'}
            <div class="space-y-6">
              {#each dayGroups as group (group.day)}
                <div class="space-y-2.5">
                  <h3 class="bento-label text-indigo-400 px-1">
                    {group.day}
                  </h3>
                  <div class="space-y-2.5">
                    {#each group.items as item (item.media_id)}
                      <ListItemRow
                        {item}
                        timeOnly={true}
                        selectable={selectionMode}
                        selected={Boolean(selectedIds[item.media_id])}
                        on:toggleSelect={(e) => toggleSelectItem(e.detail)}
                        on:remove={(e) => removeItem(e.detail)}
                      />
                    {/each}
                  </div>
                </div>
              {/each}
            </div>

          {:else if listGrouping === 'kind'}
            <div class="space-y-6">
              {#each kindGroups as group (group.kind)}
                <div class="space-y-2.5">
                  <div class="flex items-center justify-between px-1">
                    <h3 class="bento-label text-indigo-400">
                      {group.label}
                    </h3>
                    <span class="text-xs text-slate-400 font-mono">{group.items.length} items</span>
                  </div>
                  <div class="space-y-2.5">
                    {#each group.items as item (item.media_id)}
                      <ListItemRow
                        {item}
                        showKindChip={false}
                        selectable={selectionMode}
                        selected={Boolean(selectedIds[item.media_id])}
                        on:toggleSelect={(e) => toggleSelectItem(e.detail)}
                        on:remove={(e) => removeItem(e.detail)}
                      />
                    {/each}
                  </div>
                </div>
              {/each}
            </div>
          {/if}

          {#if nextCursor && selectedListId}
            <div class="flex justify-center pt-2">
              <button
                type="button"
                disabled={loadingMore}
                on:click={() => selectedListId && loadListItems(selectedListId, nextCursor)}
                class="glass-control disabled:opacity-50"
              >
                {loadingMore ? 'Loading...' : 'Load More'}
              </button>
            </div>
          {/if}
        {:else if !loading}
          <div class="glass-card p-8 text-center text-xs text-slate-400">
            This list has no items yet.
          </div>
        {/if}
      {/if}
    </div>
  </div>
</section>

<RandomPickModal
  open={randomOpen}
  item={randomTarget}
  canRepick={items.length > 1}
  on:close={() => (randomOpen = false)}
  on:repick={pickRandomItem}
/>
