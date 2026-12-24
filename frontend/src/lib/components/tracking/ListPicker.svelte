<script lang="ts">
  import { onMount, createEventDispatcher } from 'svelte';
  import { api, type ListSummaryResponse } from '$lib/api';
  import { computePopoverOffset, reveal } from '$lib/utils/media';
  import Icon from '$lib/components/navigation/Icons.svelte';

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
  let popoverLeftPx = 0;

  function toggleOpen() {
    open = !open;
    if (open) {
      popoverLeftPx = computePopoverOffset(containerEl, 240);
    }
  }

  function handleResize() {
    if (open) {
      popoverLeftPx = computePopoverOffset(containerEl, 240);
    }
  }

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

  $: hasSavedLists = isFavourite || listIds.length > 0;
  $: triggerLabel = !hasSavedLists
    ? 'Add to List'
    : listIds.length > 1
      ? `In ${listIds.length} lists`
      : isFavourite
        ? 'Favourite'
        : 'In 1 list';
</script>

<svelte:window on:click={handleWindowClick} on:keydown={handleKeydown} on:resize={handleResize} />

<div bind:this={containerEl} class="relative inline-block text-left {open ? 'z-40' : ''}">
  <button
    type="button"
    on:click={toggleOpen}
    class="glass-control {hasSavedLists ? 'glass-control-active' : ''}"
    aria-haspopup="menu"
    aria-expanded={open}
  >
    {#if isFavourite}
      <span class="text-rose-400 leading-none" aria-hidden="true">♥</span>
    {:else}
      <Icon name="lists" className="w-3.5 h-3.5 text-slate-400" />
    {/if}
    <span>{triggerLabel}</span>
    <Icon
      name="chevron-down"
      className="w-3.5 h-3.5 text-slate-400 transition-transform duration-200 {open ? 'rotate-180' : ''}"
    />
  </button>

  {#if open}
    <div
      use:reveal
      class="glass-popover absolute top-full mt-2 w-60 p-2 z-50 space-y-1"
      style="left: {popoverLeftPx}px;"
      role="menu"
      aria-label="Save to lists"
    >
      <div class="px-2.5 py-1.5 bento-label !text-[10px] border-b border-white/[0.08]">
        Save to Lists
      </div>
      {#if errorMsg}
        <div class="px-2 py-1 text-xs text-rose-400">{errorMsg}</div>
      {/if}
      {#if lists.length > 0}
        {#each lists as lst (lst.id)}
          {@const inList = isMember(lst)}
          {@const isFav = lst.kind === 'favourites'}
          <button
            type="button"
            role="menuitemcheckbox"
            aria-checked={inList}
            disabled={busyListId === lst.id}
            on:click={() => toggleList(lst)}
            class="w-full text-left px-2.5 py-2 rounded-[9px] text-xs flex items-center justify-between border transition-colors {inList
              ? isFav
                ? 'bg-rose-500/20 border-rose-400/35 text-rose-200 font-semibold'
                : 'bg-indigo-500/20 border-indigo-400/35 text-white font-semibold'
              : 'border-transparent text-slate-300 hover:bg-white/[0.06] hover:text-white'}"
          >
            <span class="truncate flex items-center gap-2">
              {#if isFav}
                <span class={inList ? 'text-rose-400' : 'text-slate-500'} aria-hidden="true">♥</span>
              {/if}
              <span class="truncate">{lst.name}</span>
            </span>
            {#if inList}
              <Icon name="check" className="w-3.5 h-3.5 shrink-0 {isFav ? 'text-rose-300' : 'text-indigo-300'}" />
            {:else}
              <span class="text-slate-500 font-mono text-xs">+</span>
            {/if}
          </button>
        {/each}
      {:else}
        <div class="p-2.5 text-xs text-slate-400 text-center">No lists available</div>
      {/if}
    </div>
  {/if}
</div>
