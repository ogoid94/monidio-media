<script lang="ts">
  import { nearEnd } from '$lib/utils/overlay';
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, type ListSummaryResponse, type ListItemResponse } from '$lib/api';
  import { toast } from '$lib/stores/toast';
  import { getRelativeDayKey } from '$lib/utils/dates';
  import { runAction } from '$lib/utils/action';
  import { ALL_KINDS, KINDS, mediaHref } from '$lib/utils/media';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ListItemRow from '$lib/components/tracking/ListItemRow.svelte';
  import RandomPickModal, { type RandomPickTarget } from '$lib/components/tracking/RandomPickModal.svelte';
  import ListAddTitle from './lists/ListAddTitle.svelte';
  import ListForm from './lists/ListForm.svelte';
  import ConfirmButton from '$lib/components/ui/ConfirmButton.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';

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
  let deleting = false;

  let randomOpen = false;
  let randomTarget: RandomPickTarget | null = null;

  $: selectedMediaIds = items
    .filter((it) => selectedIds[it.media_id])
    .map((it) => it.media_id);

  let showCreateForm = false;
  let editing = false;

  let dragIndex: number | null = null;
  let dragOverIndex: number | null = null;

  $: if (listsLoaded) {
    resolveRouteTarget(routeListId, lists);
  }

  $: selectedList = lists.find((l) => l.id === selectedListId) ?? null;

  function selectList(listId: string) {
    notFoundError = null;
    selectedListId = listId;
    if (activeFetchedListId !== listId) {
      editing = false;
      void loadListItems(listId);
    }
  }

  function resolveRouteTarget(targetId: string | null, currentLists: ListSummaryResponse[]) {
    if (targetId !== null) {
      const match = currentLists.find((l) => l.id === targetId);
      if (match) {
        selectList(targetId);
      } else {
        selectedListId = null;
        activeFetchedListId = null;
        items = [];
        nextCursor = null;
        editing = false;
        notFoundError = 'This list could not be found.';
      }
    } else {
      notFoundError = null;
      if (currentLists.length > 0) {
        const favourites = currentLists.find((l) => l.kind === 'favourites');
        selectList((favourites ?? currentLists[0]).id);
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
      resolveRouteTarget(routeListId, data);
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

  async function createList(name: string, description: string | null) {
    const { data, response } = await api.POST('/api/v1/lists', { body: { name, description } });
    if (!data) return `Failed to create list (${response.status}).`;
    showCreateForm = false;
    await loadLists();
    await goto(`/lists/${data.id}`);
    return null;
  }

  async function updateList(name: string, description: string | null) {
    if (!selectedListId) return null;
    const { data, response } = await api.PATCH('/api/v1/lists/{list_id}', {
      params: { path: { list_id: selectedListId } },
      body: { name, description }
    });
    if (!data) return `Failed to update list (${response.status}).`;
    lists = lists.map((l) => (l.id === data.id ? data : l));
    editing = false;
    toast.success('List updated.');
    return null;
  }

  async function deleteList() {
    if (!selectedListId) return;
    deleting = true;
    const deleted = await runAction(
      api.DELETE('/api/v1/lists/{list_id}', { params: { path: { list_id: selectedListId } } }),
      'Could not delete the list'
    );
    deleting = false;
    if (!deleted) return;
    editing = false;
    await goto('/lists');
    await loadLists();
  }

  async function removeItem(mediaId: string) {
    if (!selectedListId) return;
    const removed = await runAction(
      api.DELETE('/api/v1/lists/{list_id}/items/{media_id}', {
        params: { path: { list_id: selectedListId, media_id: mediaId } }
      }),
      'Could not remove the title'
    );
    if (!removed) return;
    items = items.filter((i) => i.media_id !== mediaId);
    await loadLists();
  }

  function toggleSelectItem(mediaId: string) {
    selectedIds = { ...selectedIds, [mediaId]: !selectedIds[mediaId] };
  }

  function selectAllItems() {
    selectedIds = Object.fromEntries(items.map((item) => [item.media_id, true]));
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

  async function moveItem(from: number, to: number) {
    if (!selectedListId || from === to || to < 0 || to >= items.length) return;
    const reordered = [...items];
    const [moved] = reordered.splice(from, 1);
    reordered.splice(to, 0, moved);
    items = reordered;

    const seq = ++loadSeq; // a page still loading was made for the old order
    loadingMore = false;
    const { data } = await api.PUT('/api/v1/lists/{list_id}/order', {
      params: { path: { list_id: selectedListId } },
      body: { media_ids: items.map((i) => i.media_id) }
    });
    if (seq !== loadSeq) return; // another list was opened, or the order changed again
    if (data) {
      items = data.items;
      nextCursor = data.next_cursor ?? null;
    } else toast.error('Could not save the new order.');
  }

  function dropItem(target: number) {
    if (dragIndex !== null) void moveItem(dragIndex, target);
    dragIndex = null;
    dragOverIndex = null;
  }

  function groupItems(all: ListItemResponse[], grouping: typeof listGrouping) {
    if (grouping === 'order') return [{ label: '', items: all }];
    const groups = new Map<string, ListItemResponse[]>(
      grouping === 'kind' ? ALL_KINDS.map((kind) => [KINDS[kind].section, []]) : []
    );
    for (const item of all) {
      const label =
        grouping === 'day' ? getRelativeDayKey(item.added_at) : KINDS[item.kind].section;
      groups.set(label, [...(groups.get(label) ?? []), item]);
    }
    return [...groups]
      .map(([label, grouped]) => ({ label, items: grouped }))
      .filter((g) => g.items.length > 0);
  }

  $: groups = groupItems(items, listGrouping);

  onMount(loadLists);
</script>

<svelte:head>
  <title>{selectedList ? `${selectedList.name} - Lists - Monidio Media` : 'Lists - Monidio Media'}</title>
</svelte:head>

<section class="space-y-6">
  <h1 class="page-title">Lists</h1>

  <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
    <!-- Left Column: Lists + Collapsible Create Form -->
    <div class="space-y-4">
      <div class="glass-card p-4 space-y-2">
        <div class="flex items-center justify-between px-1 pb-1">
          <span class="bento-label">Your Collections</span>
          <button
            type="button"
            on:click={() => (showCreateForm = !showCreateForm)}
            class="glass-control !h-7 !px-2.5 !text-[11px]"
          >
            <Icon name={showCreateForm ? 'x' : 'plus'} className="w-3 h-3" />
            <span>{showCreateForm ? 'Close' : 'New List'}</span>
          </button>
        </div>

        {#if showCreateForm}
          <div class="glass-inset p-3.5 mb-2">
            <ListForm
              submitLabel="Create List"
              save={createList}
              on:cancel={() => (showCreateForm = false)}
            />
          </div>
        {/if}

        {#each lists as lst (lst.id)}
          <a
            href="/lists/{lst.id}"
            on:click={() => selectList(lst.id)}
            class="w-full text-left p-3 rounded-[6px] border transition-colors flex items-center justify-between {selectedListId === lst.id
              ? 'border-accent-400 bg-white/[0.06] text-white shadow-[inset_3px_0_0_#f2415a]'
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
            <span class="text-xs text-slate-400 shrink-0">{lst.item_count}</span>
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
            <ListForm
              name={selectedList.name}
              description={selectedList.description ?? ''}
              submitLabel="Save"
              save={updateList}
              on:cancel={() => (editing = false)}
            />
          {:else}
            <div class="flex flex-col gap-3">
              <div class="min-w-0">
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
                <SegmentedTabs
                  label="Group list by"
                  tabs={[
                    { id: 'order', label: 'List Order' },
                    { id: 'day', label: 'By Day Added' },
                    { id: 'kind', label: 'By Media Type' }
                  ]}
                  bind:value={listGrouping}
                />

                {#if items.length > 0}
                  <button
                    type="button"
                    on:click={pickRandomItem}
                    class="glass-control"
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
                    on:click={() => (editing = true)}
                    class="glass-control"
                  >
                    Edit
                  </button>
                  <ConfirmButton
                    label="Delete List"
                    confirmLabel="Delete permanently?"
                    busy={deleting}
                    on:confirm={deleteList}
                  />
                {/if}
              </div>
            </div>

            <ListAddTitle
              listId={selectedList.id}
              existingIds={new Set(items.map((i) => i.media_id))}
              on:added={() => {
                if (selectedListId) void loadListItems(selectedListId);
                void loadLists();
              }}
            />
          {/if}
        </div>

        {#if selectionMode && items.length > 0}
          <div class="glass-card p-3.5 border-accent-400/35 flex flex-wrap items-center justify-between gap-3">
            <div class="flex items-center gap-2 text-xs">
              <span class="font-semibold text-accent-200">{selectedMediaIds.length} selected</span>
              <button type="button" on:click={selectAllItems} class="glass-control !h-7 !px-2.5 !text-[11px]">
                Select All
              </button>
              <button type="button" disabled={selectedMediaIds.length === 0} on:click={clearSelection} class="glass-control !h-7 !px-2.5 !text-[11px]">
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
          <div class="space-y-6">
            {#each groups as group (group.label)}
              <div class="space-y-2.5">
                {#if group.label}
                  <div class="flex items-center justify-between px-1">
                    <h3 class="bento-label text-accent-400">{group.label}</h3>
                    <span class="text-xs text-slate-400">
                      {group.items.length} {group.items.length === 1 ? 'item' : 'items'}
                    </span>
                  </div>
                {/if}
                {#each group.items as item, idx (item.media_id)}
                  <ListItemRow
                    {item}
                    index={listGrouping === 'order' ? idx : null}
                    totalItems={items.length}
                    timeOnly={listGrouping === 'day'}
                    showKindChip={listGrouping !== 'kind'}
                    selectable={selectionMode}
                    selected={Boolean(selectedIds[item.media_id])}
                    isDragOver={dragOverIndex === idx && dragIndex !== null && dragIndex !== idx}
                    on:toggleSelect={(e) => toggleSelectItem(e.detail)}
                    on:move={(e) => moveItem(e.detail.index, e.detail.index + e.detail.delta)}
                    on:remove={(e) => removeItem(e.detail)}
                    on:dragStart={(e) => (dragIndex = e.detail)}
                    on:dragOver={(e) => (dragOverIndex = e.detail)}
                    on:dragEnd={() => {
                      dragIndex = null;
                      dragOverIndex = null;
                    }}
                    on:dropItem={(e) => dropItem(e.detail)}
                  />
                {/each}
              </div>
            {/each}
          </div>

          {#if nextCursor && selectedListId}
            <div
              use:nearEnd={{
                key: nextCursor,
                busy: loadingMore,
                load: () => selectedListId && loadListItems(selectedListId, nextCursor)
              }}
              class="flex justify-center pt-2"
            >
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
