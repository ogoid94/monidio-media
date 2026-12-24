<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { ListItemResponse } from '$lib/api';
  import { kindLabel, mediaHref, tmdbImageUrl } from '$lib/utils/media';
  import { formatYear } from '$lib/utils/dates';
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let item: ListItemResponse;
  export let index: number | null = null;
  export let totalItems = 0;
  export let showKindChip = true;
  export let timeOnly = false;
  export let selectable = false;
  export let selected = false;
  export let isDragOver = false;

  const dispatch = createEventDispatcher<{
    move: { index: number; delta: number };
    remove: string;
    toggleSelect: string;
    dragStart: number;
    dragOver: number;
    dragEnd: void;
    dropItem: number;
  }>();

  $: posterUrl = tmdbImageUrl(item.poster_path, 'w200');
  $: canDrag = index !== null && !selectable;
  $: addedText = timeOnly
    ? new Date(item.added_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : new Date(item.added_at).toLocaleDateString();
</script>

<div
  draggable={canDrag}
  role={canDrag ? 'listitem' : undefined}
  on:dragstart={() => canDrag && index !== null && dispatch('dragStart', index)}
  on:dragover={(e) => {
    if (canDrag && index !== null) {
      e.preventDefault();
      dispatch('dragOver', index);
    }
  }}
  on:drop={(e) => {
    if (canDrag && index !== null) {
      e.preventDefault();
      dispatch('dropItem', index);
    }
  }}
  on:dragend={() => canDrag && dispatch('dragEnd')}
  class="glass-card p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 transition-colors {selected
    ? 'ring-1 ring-indigo-400 border-indigo-400/60'
    : isDragOver
      ? 'border-indigo-400 bg-indigo-500/10'
      : ''}"
>
  <div class="flex items-center gap-3.5 min-w-0">
    {#if canDrag}
      <span class="text-slate-500 hover:text-slate-300 cursor-grab shrink-0" title="Drag to reorder">
        <Icon name="grip" className="w-4 h-4" />
      </span>
    {/if}

    {#if selectable}
      <input
        type="checkbox"
        checked={selected}
        on:change={() => dispatch('toggleSelect', item.media_id)}
        aria-label="Select {item.title}"
        class="rounded bg-[#080a12] border-white/25 text-indigo-500 focus:ring-0 w-4 h-4 shrink-0 cursor-pointer"
      />
    {/if}

    {#if index !== null}
      <span class="text-xs font-mono text-slate-500 w-6 text-center shrink-0">#{index + 1}</span>
    {/if}

    {#if posterUrl}
      <img
        src={posterUrl}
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
        {#if showKindChip}
          <span class="meta-chip !py-0.5 !px-2 !text-[10px] uppercase font-bold">
            {kindLabel(item.kind)}
          </span>
        {/if}
        <a
          href={mediaHref(item)}
          class="text-sm font-bold text-white hover:text-indigo-300 truncate transition-colors"
        >
          {item.title}
        </a>
      </div>
      <p class="text-[11px] text-slate-400 font-mono">
        {#if item.release_year}<span>{formatYear(item.release_year)} · </span>{/if}
        <span>Added {addedText}</span>
      </p>
    </div>
  </div>

  <div class="flex items-center justify-end gap-1.5 shrink-0 w-full sm:w-auto pt-2 sm:pt-0 border-t sm:border-t-0 border-white/[0.06]">
    {#if index !== null}
      <button
        type="button"
        disabled={index === 0}
        on:click={() => index !== null && dispatch('move', { index, delta: -1 })}
        aria-label="Move item up"
        class="glass-control !px-2.5 disabled:opacity-40"
      >
        ↑
      </button>
      <button
        type="button"
        disabled={index === totalItems - 1}
        on:click={() => index !== null && dispatch('move', { index, delta: 1 })}
        aria-label="Move item down"
        class="glass-control !px-2.5 disabled:opacity-40"
      >
        ↓
      </button>
    {/if}
    <button
      type="button"
      on:click={() => dispatch('remove', item.media_id)}
      class="glass-control !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
    >
      Remove
    </button>
  </div>
</div>
