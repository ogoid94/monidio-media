<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { WatchEventResponse } from '$lib/api';
  import { KINDS, kindLabel, mediaHref, tmdbImageUrl } from '$lib/utils/media';
  import { toDatetimeLocalValue } from '$lib/utils/dates';
  import { epCode } from '$lib/utils/episodes';

  export let event: WatchEventResponse;
  export let showMediaInfo = false;
  export let timeOnly = false;
  export let editingId: string | null = null;

  const dispatch = createEventDispatcher<{
    saveDate: { eventId: string; iso: string | null };
    deleteEvent: string;
  }>();

  let editDateVal = '';

  function startEdit() {
    editingId = event.id;
    editDateVal = toDatetimeLocalValue(event.watched_at);
  }

  function submitDate() {
    const iso = editDateVal ? new Date(editDateVal).toISOString() : null;
    dispatch('saveDate', { eventId: event.id, iso });
  }

  $: posterUrl = showMediaInfo ? tmdbImageUrl(event.poster_path, 'w200') : null;
  $: epBadge = epCode(event.season_number, event.episode_number, 'Episode ');
  $: formattedTimestamp = event.watched_at
    ? timeOnly
      ? new Date(event.watched_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      : new Date(event.watched_at).toLocaleString()
    : timeOnly
      ? ''
      : 'Unknown date';
</script>

<div
  class={showMediaInfo
    ? 'glass-card p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3'
    : 'py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs'}
>
  {#if showMediaInfo}
    <div class="flex items-center gap-3.5 min-w-0">
      {#if posterUrl}
        <img
          src={posterUrl}
          alt={event.title}
          class="w-12 h-16 sm:w-14 sm:h-20 rounded-[10px] object-cover border border-white/10 shrink-0 shadow-sm"
          loading="lazy"
        />
      {:else}
        <div class="w-12 h-16 sm:w-14 sm:h-20 rounded-[10px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
          No Pic
        </div>
      {/if}

      <div class="space-y-1 min-w-0">
        <div class="flex flex-wrap items-center gap-2">
          <span class="meta-chip !py-0.5 !px-2 !text-[10px] uppercase font-bold">
            {kindLabel(event.kind)}
          </span>
          <a href={mediaHref(event)} class="text-sm font-semibold text-white hover:text-indigo-300 truncate">
            {event.title}
          </a>
          {#if epBadge}
            <span class="text-xs text-indigo-400 font-mono font-semibold">{epBadge}</span>
          {/if}
          {#if event.play_index > 1}
            <span class="px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-400/30 text-[10px] font-mono font-bold">
              Play #{event.play_index}
            </span>
          {/if}
        </div>
        <p class="text-xs text-slate-400 font-mono">{formattedTimestamp}</p>
      </div>
    </div>
  {:else}
    <div class="flex items-center gap-2 flex-wrap">
      {#if epBadge}
        <span class="font-mono text-indigo-400 font-semibold">{epBadge}</span>
      {:else}
        <span class="text-slate-300 font-medium">{KINDS[event.kind].history.done}</span>
      {/if}
      {#if event.play_index > 1}
        <span class="px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-400/30 text-[10px] font-mono font-bold">
          Play #{event.play_index}
        </span>
      {/if}
      <span class="text-slate-400 font-mono text-[11px]">{formattedTimestamp}</span>
    </div>
  {/if}

  <div class="flex flex-wrap items-center gap-2 shrink-0 max-w-full">
    {#if editingId === event.id}
      <input
        type="datetime-local"
        bind:value={editDateVal}
        aria-label="Date and time"
        class="glass-input !py-1 !px-2 max-w-full"
      />
      <button
        type="button"
        on:click={submitDate}
        class="btn-primary-action !h-7 !px-2.5 !text-[11px]"
      >
        Save
      </button>
      <button
        type="button"
        on:click={() => dispatch('saveDate', { eventId: event.id, iso: null })}
        class="glass-control !h-7 !px-2.5 !text-[11px]"
        title="Clear date and mark as unknown"
      >
        Unknown Date
      </button>
      <button
        type="button"
        on:click={() => (editingId = null)}
        class="glass-control !h-7 !px-2.5 !text-[11px]"
      >
        Cancel
      </button>
    {:else}
      <button
        type="button"
        on:click={startEdit}
        class="glass-control !h-7 !px-2.5 !text-[11px]"
      >
        Edit Date
      </button>
      <button
        type="button"
        on:click={() => dispatch('deleteEvent', event.id)}
        class="glass-control !h-7 !px-2.5 !text-[11px] !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
      >
        Delete
      </button>
    {/if}
  </div>
</div>
