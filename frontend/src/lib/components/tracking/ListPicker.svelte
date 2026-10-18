<script lang="ts">
  import { onMount, createEventDispatcher } from 'svelte';
  import { api, type ListSummaryResponse } from '$lib/api';

  export let mediaId: string;
  export let listIds: string[] = [];

  const dispatch = createEventDispatcher<{ change: { listIds: string[] } }>();

  let lists: ListSummaryResponse[] = [];
  let open = false;
  let busyListId: string | null = null;
  let errorMsg: string | null = null;
  let containerEl: HTMLElement;

  async function loadLists() {
    const { data } = await api.GET('/api/v1/lists');
    if (data) {
      lists = data.filter((l) => l.kind === 'custom');
    }
  }

  function handleWindowClick(e: MouseEvent) {
    if (open && containerEl && !containerEl.contains(e.target as Node)) {
      open = false;
    }
  }

  function handleKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && open) {
      open = false;
    }
  }

  async function toggleList(listId: string) {
    busyListId = listId;
    errorMsg = null;
    const inList = listIds.includes(listId);
    try {
      if (inList) {
        const { response } = await api.DELETE('/api/v1/lists/{list_id}/items/{media_id}', {
          params: { path: { list_id: listId, media_id: mediaId } }
        });
        if (response.ok) {
          listIds = listIds.filter((id) => id !== listId);
          dispatch('change', { listIds });
        } else {
          errorMsg = `Failed to remove from list (${response.status}).`;
        }
      } else {
        const { data, response } = await api.POST('/api/v1/lists/{list_id}/items', {
          params: { path: { list_id: listId } },
          body: { media_id: mediaId }
        });
        if (response.ok && data) {
          listIds = [...listIds, listId];
          dispatch('change', { listIds });
        } else {
          errorMsg = `Failed to add to list (${response.status}).`;
        }
      }
    } catch {
      errorMsg = 'Network error while updating list.';
    } finally {
      busyListId = null;
    }
  }

  onMount(loadLists);
</script>

<svelte:window on:click={handleWindowClick} on:keydown={handleKeydown} />

<div bind:this={containerEl} class="relative inline-block text-left">
  <button
    type="button"
    on:click|stopPropagation={() => (open = !open)}
    class="px-3 py-1.5 rounded-lg border border-neutral-800 bg-neutral-950 hover:bg-neutral-900 text-xs font-medium text-neutral-300 transition-colors flex items-center gap-1.5"
    aria-expanded={open}
  >
    <span>Add to List</span>
    <span class="text-[10px]">▾</span>
  </button>

  {#if open}
    <div
      class="absolute right-0 mt-1.5 w-52 rounded-xl bg-neutral-900 border border-neutral-800 p-2 shadow-2xl z-30 space-y-1"
    >
      <div class="px-2 py-1 text-[11px] font-semibold text-neutral-400 border-b border-neutral-800">
        Custom Lists
      </div>
      {#if errorMsg}
        <div class="p-1 text-xs text-rose-400">{errorMsg}</div>
      {/if}
      {#if lists.length > 0}
        {#each lists as lst (lst.id)}
          {@const inList = listIds.includes(lst.id)}
          <button
            type="button"
            disabled={busyListId === lst.id}
            on:click={() => toggleList(lst.id)}
            class="w-full text-left px-2 py-1.5 rounded-lg text-xs flex items-center justify-between transition-colors {inList
              ? 'bg-indigo-600/20 text-indigo-300'
              : 'text-neutral-300 hover:bg-neutral-800'}"
          >
            <span class="truncate">{lst.name}</span>
            <span>{inList ? '✓' : '+'}</span>
          </button>
        {/each}
      {:else}
        <div class="p-2 text-xs text-neutral-500 text-center">No custom lists yet</div>
      {/if}
    </div>
  {/if}
</div>
