<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type ListSummaryResponse, type ListItemResponse } from '$lib/api';

  let lists: ListSummaryResponse[] = [];
  let selectedListId: string | null = null;
  let items: ListItemResponse[] = [];
  let newName = '';
  let newDescription = '';
  let loading = false;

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

  onMount(loadLists);
</script>

<svelte:head>
  <title>Lists — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Lists</h1>
    <p class="text-sm text-neutral-400 mt-1">
      Built-in Favourites and custom ordered lists.
    </p>
  </div>

  <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
    <!-- Left Column: Lists + Create Form -->
    <div class="space-y-4">
      <div class="p-4 rounded-xl bg-neutral-900 border border-neutral-800 space-y-2">
        {#each lists as lst (lst.id)}
          <button
            type="button"
            on:click={() => loadListItems(lst.id)}
            class="w-full text-left p-3 rounded-lg border transition-colors flex items-center justify-between {selectedListId === lst.id
              ? 'bg-neutral-800 border-indigo-500/50 text-white'
              : 'bg-neutral-950 border-neutral-800 text-neutral-300 hover:bg-neutral-800/60'}"
          >
            <div>
              <p class="text-xs font-semibold">
                {lst.kind === 'favourites' ? '♥ ' : ''}{lst.name}
              </p>
              {#if lst.description}
                <p class="text-[11px] text-neutral-400 truncate max-w-[180px]">{lst.description}</p>
              {/if}
            </div>
            <span class="text-xs text-neutral-400">{lst.item_count}</span>
          </button>
        {/each}
      </div>

      <form on:submit|preventDefault={createList} class="p-4 rounded-xl bg-neutral-900 border border-neutral-800 space-y-3">
        <h2 class="text-sm font-semibold text-neutral-200">New Custom List</h2>
        <div>
          <label for="new-list-name" class="block text-xs text-neutral-400 mb-1">List Name</label>
          <input
            id="new-list-name"
            type="text"
            required
            bind:value={newName}
            placeholder="e.g. Sci-Fi Classics"
            class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
          />
        </div>
        <div>
          <label for="new-list-desc" class="block text-xs text-neutral-400 mb-1">Description</label>
          <input
            id="new-list-desc"
            type="text"
            bind:value={newDescription}
            placeholder="Optional description..."
            class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
          />
        </div>
        <button
          type="submit"
          class="w-full py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white"
        >
          Create List
        </button>
      </form>
    </div>

    <!-- Right Column: Selected List Items -->
    <div class="md:col-span-2 space-y-4">
      {#if selectedList}
        <div class="p-4 rounded-xl bg-neutral-900 border border-neutral-800 flex items-center justify-between">
          <div>
            <h2 class="text-lg font-semibold text-neutral-100">{selectedList.name}</h2>
            {#if selectedList.description}
              <p class="text-xs text-neutral-400">{selectedList.description}</p>
            {/if}
          </div>
          {#if selectedList.kind === 'custom'}
            <button
              type="button"
              on:click={() => selectedList && deleteList(selectedList.id)}
              class="px-3 py-1.5 rounded-lg bg-rose-950/40 border border-rose-800/50 text-xs text-rose-300"
            >
              Delete List
            </button>
          {/if}
        </div>

        {#if items.length > 0}
          <div class="space-y-2">
            {#each items as item, idx (item.media_id)}
              <div class="p-3 rounded-xl bg-neutral-900 border border-neutral-800 flex items-center justify-between gap-3">
                <div class="flex items-center gap-3 min-w-0">
                  <span class="text-xs font-mono text-neutral-500 w-6">#{idx + 1}</span>
                  <div class="min-w-0">
                    <p class="text-xs font-semibold text-neutral-100 truncate">{item.title}</p>
                    <p class="text-[11px] text-neutral-400 uppercase">{item.kind} {item.release_year ? `· ${item.release_year}` : ''}</p>
                  </div>
                </div>
                <div class="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={idx === 0}
                    on:click={() => moveItem(idx, -1)}
                    aria-label="Move item up"
                    class="px-2 py-1 rounded bg-neutral-800 disabled:opacity-40 text-xs"
                  >
                    ↑
                  </button>
                  <button
                    type="button"
                    disabled={idx === items.length - 1}
                    on:click={() => moveItem(idx, 1)}
                    aria-label="Move item down"
                    class="px-2 py-1 rounded bg-neutral-800 disabled:opacity-40 text-xs"
                  >
                    ↓
                  </button>
                  <button
                    type="button"
                    on:click={() => removeItem(item.media_id)}
                    class="px-2.5 py-1 rounded bg-rose-950/30 border border-rose-800/40 text-xs text-rose-300"
                  >
                    Remove
                  </button>
                </div>
              </div>
            {/each}
          </div>
        {:else if !loading}
          <div class="p-8 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-xs text-neutral-400">
            This list has no items yet.
          </div>
        {/if}
      {/if}
    </div>
  </div>
</section>
