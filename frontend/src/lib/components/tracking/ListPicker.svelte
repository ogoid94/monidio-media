<script lang="ts">
  import { onMount, createEventDispatcher } from 'svelte';
  import { api, type ListSummaryResponse } from '$lib/api';

  export let mediaId: string;
  export let listIds: string[] = [];
  export let isFavourite = false;

  const dispatch = createEventDispatcher<{
    change: { listIds: string[]; isFavourite: boolean };
  }>();

  let lists: ListSummaryResponse[] = [];
  let open = false;
  let busyListId: string | null = null;
  let errorMsg: string | null = null;
  let containerEl: HTMLElement;

  async function loadLists() {
    const { data } = await api.GET('/api/v1/lists');
    if (data) {
      // Keep Favourites first, then custom lists
      lists = [...data].sort((a, b) =>
        a.kind === 'favourites' ? -1 : b.kind === 'favourites' ? 1 : 0
      );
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

  function isMember(lst: ListSummaryResponse): boolean {
    if (lst.kind === 'favourites') {
      return isFavourite || listIds.includes(lst.id);
    }
    return listIds.includes(lst.id);
  }

  async function toggleList(lst: ListSummaryResponse) {
    busyListId = lst.id;
    errorMsg = null;
    const inList = isMember(lst);
    try {
      if (inList) {
        const { response } = await api.DELETE('/api/v1/lists/{list_id}/items/{media_id}', {
          params: { path: { list_id: lst.id, media_id: mediaId } }
        });
        if (response.ok) {
          listIds = listIds.filter((id) => id !== lst.id);
          if (lst.kind === 'favourites') isFavourite = false;
          dispatch('change', { listIds, isFavourite });
        } else {
          errorMsg = `Failed to remove from ${lst.name} (${response.status}).`;
        }
      } else {
        const { data, response } = await api.POST('/api/v1/lists/{list_id}/items', {
          params: { path: { list_id: lst.id } },
          body: { media_id: mediaId }
        });
        if (response.ok && data) {
          if (!listIds.includes(lst.id)) listIds = [...listIds, lst.id];
          if (lst.kind === 'favourites') isFavourite = true;
          dispatch('change', { listIds, isFavourite });
        } else {
          errorMsg = `Failed to add to ${lst.name} (${response.status}).`;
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
    on:click={() => (open = !open)}
    class="px-3 py-1.5 rounded-lg border text-xs font-medium transition-colors flex items-center gap-1.5 {isFavourite || listIds.length > 0
      ? 'border-indigo-500/50 bg-indigo-950/40 text-indigo-200 hover:bg-indigo-950/60'
      : 'border-neutral-800 bg-neutral-950 hover:bg-neutral-900 text-neutral-300'}"
    aria-expanded={open}
  >
    {#if isFavourite}
      <span class="text-rose-400">♥</span>
    {/if}
    <span>Add to List</span>
    <span class="text-[10px]">▾</span>
  </button>

  {#if open}
    <div
      class="absolute left-0 sm:right-0 sm:left-auto mt-1.5 w-56 rounded-xl bg-neutral-900 border border-neutral-700 p-2 shadow-2xl z-50 space-y-1"
    >
      <div class="px-2 py-1 text-[11px] font-semibold text-neutral-400 border-b border-neutral-800">
        Save to Lists
      </div>
      {#if errorMsg}
        <div class="p-1 text-xs text-rose-400">{errorMsg}</div>
      {/if}
      {#if lists.length > 0}
        {#each lists as lst (lst.id)}
          {@const inList = isMember(lst)}
          {@const isFav = lst.kind === 'favourites'}
          <button
            type="button"
            disabled={busyListId === lst.id}
            on:click={() => toggleList(lst)}
            class="w-full text-left px-2.5 py-1.5 rounded-lg text-xs flex items-center justify-between transition-colors {inList
              ? isFav
                ? 'bg-rose-600/20 text-rose-300 font-semibold'
                : 'bg-indigo-600/20 text-indigo-300 font-semibold'
              : 'text-neutral-300 hover:bg-neutral-800'}"
          >
            <span class="truncate flex items-center gap-1.5">
              {#if isFav}
                <span class={inList ? 'text-rose-400' : 'text-neutral-500'}>♥</span>
              {/if}
              {lst.name}
            </span>
            <span>{inList ? '✓' : '+'}</span>
          </button>
        {/each}
      {:else}
        <div class="p-2 text-xs text-neutral-500 text-center">No lists available</div>
      {/if}
    </div>
  {/if}
</div>
