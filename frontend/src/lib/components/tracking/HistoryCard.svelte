<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { WatchEventResponse } from '$lib/api';
  import { kindLabel, mediaHref } from '$lib/utils/media';
  import { toDatetimeLocalValue } from '$lib/utils/dates';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import Cover from './Cover.svelte';

  export let event: WatchEventResponse;

  const dispatch = createEventDispatcher<{
    saveDate: { eventId: string; iso: string | null };
    deleteEvent: string;
  }>();

  let menuOpen = false;
  let editing = false;
  let editDateVal = '';

  $: subtitle =
    event.episode_number != null
      ? `${event.season_number != null ? `S${event.season_number} • ` : ''}E${event.episode_number}`
      : kindLabel(event.kind);
  $: timeLabel = event.watched_at
    ? new Date(event.watched_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : 'Unknown';

  function openEdit() {
    editDateVal = toDatetimeLocalValue(event.watched_at);
    editing = true;
  }

  function submitDate() {
    const iso = editDateVal ? new Date(editDateVal).toISOString() : null;
    dispatch('saveDate', { eventId: event.id, iso });
    close();
  }

  function close() {
    menuOpen = false;
    editing = false;
  }
</script>

<div class="group relative min-w-0">
  <a href={mediaHref(event)} class="block">
    <div
      data-on-dark
      class="relative aspect-video rounded-[6px] overflow-hidden bg-[#181213] border border-white/10"
    >
      <Cover
        path={event.poster_path}
        kind={event.kind}
        size="w500"
        alt={event.title}
        className="w-full h-full !border-0"
        imageClass="object-[center_22%] transition-transform duration-500 group-hover:scale-[1.04]"
      />
      <div class="absolute inset-0 bg-gradient-to-t from-black/70 via-black/10 to-transparent"></div>
      <span
        class="absolute left-2 bottom-2 px-2 py-0.5 rounded-[4px] bg-black/60 text-[10px] font-semibold text-white"
      >
        {timeLabel}
      </span>
      {#if event.play_index > 1}
        <span
          class="absolute right-2 bottom-2 px-2 py-0.5 rounded-[4px] bg-amber-500/85 text-[10px] font-bold text-black"
        >
          Play {event.play_index}
        </span>
      {/if}
    </div>
  </a>

  <div class="absolute top-1.5 right-1.5 {menuOpen ? 'z-30' : ''}">
  <button
    type="button"
    data-on-dark
    aria-label="Options for {event.title}"
    on:click|stopPropagation={() => {
      if (menuOpen) close();
      else menuOpen = true;
    }}
    class="w-9 h-9 md:w-7 md:h-7 rounded-full bg-black/45 hover:bg-black/75 text-white inline-flex items-center justify-center transition-all [@media(hover:hover)]:opacity-0 group-hover:!opacity-100 focus:opacity-100 {menuOpen
      ? '!opacity-100'
      : ''}"
  >
    <svg class="w-4 h-4" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <circle cx="12" cy="5" r="1.8" /><circle cx="12" cy="12" r="1.8" /><circle cx="12" cy="19" r="1.8" />
    </svg>
  </button>

    {#if menuOpen}
      <Sheet title={editing ? 'Edit date' : event.title} width={editing ? 232 : 176} align="right" on:close={close}>
        {#if editing}
          <form on:submit|preventDefault={submitDate} class="p-1 space-y-3">
            <input
              type="datetime-local"
              aria-label="Date and time"
              bind:value={editDateVal}
              class="glass-input w-full"
            />
            <div class="flex justify-end gap-2">
              <button type="button" on:click={close} class="glass-control">Cancel</button>
              <button type="submit" class="btn-primary-action">Save</button>
            </div>
          </form>
        {:else}
          <button type="button" on:click={openEdit} class="menu-item border-transparent text-slate-200 hover:bg-white/[0.06]">
            Edit date
          </button>
          <button
            type="button"
            on:click={() => {
              close();
              dispatch('deleteEvent', event.id);
            }}
            class="menu-item border-transparent text-rose-300 hover:bg-rose-500/15"
          >
            Remove from history
          </button>
        {/if}
      </Sheet>
    {/if}
  </div>

  <div class="mt-2 min-w-0">
    <a
      href={mediaHref(event)}
      class="block text-[13px] font-semibold text-slate-100 truncate max-md:line-clamp-2 max-md:whitespace-normal hover:text-accent-300 transition-colors"
      title={event.title}
    >
      {event.title}
    </a>
    <p class="text-[11px] text-slate-400 truncate">{subtitle}</p>
  </div>
</div>
