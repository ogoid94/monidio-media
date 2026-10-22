<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type ListSummaryResponse, type ListItemResponse } from '$lib/api';

  let lists: ListSummaryResponse[] = [];
  let selectedListId: string | null = null;
  let items: ListItemResponse[] = [];
  let newName = '';
  let newDescription = '';
  let loading = false;
  let listGrouping: 'order' | 'day' | 'kind' = 'order';

  $: selectedList = lists.find((l) => l.id === selectedListId) ?? null;

  async function loadLists() {
    const { data } = await api.GET('/api/v1/lists');
    if (data) {
      lists = data;
      if (!selectedListId && lists.length > 0) {
        selectedListId = lists[0].id;
        await loadListItems(selectedListId);
      }
    }
  }

  async function loadListItems(listId: string) {
    loading = true;
    selectedListId = listId;
    const { data } = await api.GET('/api/v1/lists/{list_id}/items', {
      params: { path: { list_id: listId }, query: { limit: 100 } }
    });
    items = data?.items ?? [];
    loading = false;
  }

  async function createList() {
    if (!newName.trim()) return;
    const { data } = await api.POST('/api/v1/lists', {
      body: { name: newName.trim(), description: newDescription.trim() || null }
    });
    if (data) {
      newName = '';
      newDescription = '';
      await loadLists();
      await loadListItems(data.id);
    }
  }

  async function deleteList(listId: string) {
    const { response } = await api.DELETE('/api/v1/lists/{list_id}', {
      params: { path: { list_id: listId } }
    });
    if (response.ok) {
      selectedListId = null;
      await loadLists();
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

  function hrefForItem(item: { kind: string; tmdb_id?: number | null; anilist_id?: number | null }): string {
    if (item.kind === 'anime' && item.anilist_id) return `/anime/${item.anilist_id}`;
    if (item.kind === 'movie' && item.tmdb_id) return `/movies/${item.tmdb_id}`;
    if (item.kind === 'tv' && item.tmdb_id) return `/tv/${item.tmdb_id}`;
    return '/';
  }

  function formatPoster(p: string | null | undefined): string | null {
    if (!p) return null;
    return p.startsWith('http') ? p : `https://image.tmdb.org/t/p/w200${p}`;
  }

  function getDayKey(dateStr: string | null | undefined): string {
    if (!dateStr) return 'Unknown Date';
    try {
      const d = new Date(dateStr);
      const today = new Date();
      const yesterday = new Date();
      yesterday.setDate(today.getDate() - 1);

      if (d.toDateString() === today.toDateString()) return 'Today';
      if (d.toDateString() === yesterday.toDateString()) return 'Yesterday';

      return d.toLocaleDateString('en-US', {
        weekday: 'short',
        month: 'short',
        day: 'numeric',
        year: d.getFullYear() !== today.getFullYear() ? 'numeric' : undefined
      });
    } catch {
      return dateStr.slice(0, 10);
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

<svelte:head>
  <title>Lists — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-white">Lists</h1>
    <p class="text-sm text-slate-400 mt-1">
      Built-in Favourites and custom ordered collections.
    </p>
  </div>

  <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
    <!-- Left Column: Lists + Create Form -->
    <div class="space-y-4">
      <div class="glass-card p-4 space-y-2">
        <span class="bento-label block px-1 pb-1">Your Collections</span>
        {#each lists as lst (lst.id)}
          <button
            type="button"
            on:click={() => loadListItems(lst.id)}
            class="w-full text-left p-3 rounded-[12px] border transition-all flex items-center justify-between {selectedListId === lst.id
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
          </button>
        {/each}
      </div>

      <form on:submit|preventDefault={createList} class="glass-card p-5 space-y-3.5">
        <h2 class="bento-label">New Custom List</h2>
        <div>
          <label for="new-list-name" class="block text-xs text-slate-400 mb-1">List Name</label>
          <input
            id="new-list-name"
            type="text"
            required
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
            bind:value={newDescription}
            placeholder="Optional description..."
            class="glass-input w-full"
          />
        </div>
        <button
          type="submit"
          class="btn-primary-action w-full"
        >
          Create List
        </button>
      </form>
    </div>

    <!-- Right Column: Selected List Items -->
    <div class="md:col-span-2 space-y-4">
      {#if selectedList}
        <div class="glass-card p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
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
            <div class="glass-inset p-1 inline-flex items-center gap-1">
              {#each [
                { id: 'order', label: 'List Order' },
                { id: 'day', label: 'By Day Added' },
                { id: 'kind', label: 'By Media Type' }
              ] as opt}
                <button
                  type="button"
                  on:click={() => (listGrouping = opt.id as any)}
                  class="px-2.5 py-1 rounded-[10px] text-xs font-semibold transition-all {listGrouping === opt.id
                    ? 'glass-control-active'
                    : 'text-slate-400 hover:text-white'}"
                >
                  {opt.label}
                </button>
              {/each}
            </div>

            {#if selectedList.kind === 'custom'}
              <button
                type="button"
                on:click={() => selectedList && deleteList(selectedList.id)}
                class="glass-control !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
              >
                Delete List
              </button>
            {/if}
          </div>
        </div>

        {#if items.length > 0}
          {#if listGrouping === 'order'}
            <div class="space-y-2.5">
              {#each items as item, idx (item.media_id)}
                <div class="glass-card p-3.5 flex items-center justify-between gap-3">
                  <div class="flex items-center gap-3.5 min-w-0">
                    <span class="text-xs font-mono text-slate-500 w-6 text-center shrink-0">#{idx + 1}</span>

                    {#if formatPoster(item.poster_path)}
                      <img
                        src={formatPoster(item.poster_path)}
                        alt={item.title}
                        class="w-12 h-16 sm:w-14 sm:h-20 rounded-[10px] object-cover border border-white/10 shrink-0 shadow-sm"
                        loading="lazy"
                      />
                    {:else}
                      <div class="w-12 h-16 sm:w-14 sm:h-20 rounded-[10px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
                        No Pic
                      </div>
                    {/if}

                    <div class="min-w-0 space-y-1">
                      <div class="flex items-center gap-2 flex-wrap">
                        <span class="meta-chip !py-0.5 !px-2 !text-[10px] uppercase font-bold">
                          {item.kind}
                        </span>
                        <a href={hrefForItem(item)} class="text-sm font-bold text-white hover:text-indigo-300 truncate transition-colors">
                          {item.title}
                        </a>
                      </div>
                      <p class="text-[11px] text-slate-400 font-mono">
                        {#if item.release_year}<span>{item.release_year} · </span>{/if}
                        <span>Added {new Date(item.added_at).toLocaleDateString()}</span>
                      </p>
                    </div>
                  </div>

                  <div class="flex items-center gap-1.5 shrink-0">
                    <button
                      type="button"
                      disabled={idx === 0}
                      on:click={() => moveItem(idx, -1)}
                      aria-label="Move item up"
                      class="glass-control !px-2.5 disabled:opacity-40"
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      disabled={idx === items.length - 1}
                      on:click={() => moveItem(idx, 1)}
                      aria-label="Move item down"
                      class="glass-control !px-2.5 disabled:opacity-40"
                    >
                      ↓
                    </button>
                    <button
                      type="button"
                      on:click={() => removeItem(item.media_id)}
                      class="glass-control !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
                    >
                      Remove
                    </button>
                  </div>
                </div>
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
                      <div class="glass-card p-3.5 flex items-center justify-between gap-3">
                        <div class="flex items-center gap-3.5 min-w-0">
                          {#if formatPoster(item.poster_path)}
                            <img
                              src={formatPoster(item.poster_path)}
                              alt={item.title}
                              class="w-12 h-16 sm:w-14 sm:h-20 rounded-[10px] object-cover border border-white/10 shrink-0 shadow-sm"
                              loading="lazy"
                            />
                          {:else}
                            <div class="w-12 h-16 sm:w-14 sm:h-20 rounded-[10px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
                              No Pic
                            </div>
                          {/if}

                          <div class="min-w-0 space-y-1">
                            <div class="flex items-center gap-2 flex-wrap">
                              <span class="meta-chip !py-0.5 !px-2 !text-[10px] uppercase font-bold">
                                {item.kind}
                              </span>
                              <a href={hrefForItem(item)} class="text-sm font-bold text-white hover:text-indigo-300 truncate transition-colors">
                                {item.title}
                              </a>
                            </div>
                            <p class="text-[11px] text-slate-400 font-mono">
                              {#if item.release_year}<span>{item.release_year} · </span>{/if}
                              <span>Added {new Date(item.added_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
                            </p>
                          </div>
                        </div>

                        <button
                          type="button"
                          on:click={() => removeItem(item.media_id)}
                          class="glass-control !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20 shrink-0"
                        >
                          Remove
                        </button>
                      </div>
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
                      <div class="glass-card p-3.5 flex items-center justify-between gap-3">
                        <div class="flex items-center gap-3.5 min-w-0">
                          {#if formatPoster(item.poster_path)}
                            <img
                              src={formatPoster(item.poster_path)}
                              alt={item.title}
                              class="w-12 h-16 sm:w-14 sm:h-20 rounded-[10px] object-cover border border-white/10 shrink-0 shadow-sm"
                              loading="lazy"
                            />
                          {:else}
                            <div class="w-12 h-16 sm:w-14 sm:h-20 rounded-[10px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
                              No Pic
                            </div>
                          {/if}

                          <div class="min-w-0 space-y-1">
                            <a href={hrefForItem(item)} class="text-sm font-bold text-white hover:text-indigo-300 truncate block transition-colors">
                              {item.title}
                            </a>
                            <p class="text-[11px] text-slate-400 font-mono">
                              {#if item.release_year}<span>{item.release_year} · </span>{/if}
                              <span>Added {new Date(item.added_at).toLocaleDateString()}</span>
                            </p>
                          </div>
                        </div>

                        <button
                          type="button"
                          on:click={() => removeItem(item.media_id)}
                          class="glass-control !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20 shrink-0"
                        >
                          Remove
                        </button>
                      </div>
                    {/each}
                  </div>
                </div>
              {/each}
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
