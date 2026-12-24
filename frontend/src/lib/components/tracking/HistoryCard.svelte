<script lang="ts">
  import { createEventDispatcher, onDestroy } from 'svelte';
  import type { WatchEventResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { tmdbImageUrl, mediaHref } from '$lib/utils/media';
  import { toDatetimeLocalValue } from '$lib/utils/dates';

  export let event: WatchEventResponse;

  const dispatch = createEventDispatcher<{
    saveDate: { eventId: string; iso: string | null };
    deleteEvent: string;
  }>();

  let menuOpen = false;
  let editing = false;
  let editDateVal = '';
  let rootEl: HTMLDivElement | null = null;

  $: imageUrl = tmdbImageUrl(event.poster_path, 'w500');
  $: subtitle =
    event.kind === 'movie'
      ? 'Movie'
      : event.episode_number != null
        ? `${event.season_number != null ? `S${event.season_number} • ` : ''}E${event.episode_number}`
        : event.kind === 'anime'
          ? 'Anime'
          : 'TV Show';
  $: timeLabel = event.watched_at
    ? new Date(event.watched_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : 'Unknown';

  function openEdit() {
    editDateVal = toDatetimeLocalValue(event.watched_at);
    editing = true;
    menuOpen = false;
  }

  function submitDate() {
    const iso = editDateVal ? new Date(editDateVal).toISOString() : null;
    dispatch('saveDate', { eventId: event.id, iso });
    editing = false;
  }

  function onDocClick(e: MouseEvent) {
    if (rootEl && !rootEl.contains(e.target as Node)) {
      menuOpen = false;
      editing = false;
    }
  }

  $: if (typeof document !== 'undefined') {
    if (menuOpen || editing) document.addEventListener('click', onDocClick);
    else document.removeEventListener('click', onDocClick);
  }

  onDestroy(() => {
    if (typeof document !== 'undefined') document.removeEventListener('click', onDocClick);
  });
</script>

<div bind:this={rootEl} class="group relative min-w-0">
  <a href={mediaHref(event)} class="block">
    <div
      data-on-dark
      class="relative aspect-video rounded-[12px] overflow-hidden bg-[#080a12] border border-white/10"
    >
      {#if imageUrl}
        <img
          src={imageUrl}
          alt={event.title}
          loading="lazy"
          class="w-full h-full object-cover object-[center_22%] transition-transform duration-500 group-hover:scale-[1.04]"
        />
      {:else}
        <div class="w-full h-full flex items-center justify-center text-xs text-slate-600">
          <Icon name="film" className="w-6 h-6" />
        </div>
      {/if}
      <div class="absolute inset-0 bg-gradient-to-t from-black/70 via-black/10 to-transparent"></div>
      <span
        class="absolute left-2 bottom-2 px-2 py-0.5 rounded-full bg-black/60 backdrop-blur-sm text-[10px] font-semibold text-white"
      >
        {timeLabel}
      </span>
      {#if event.play_index > 1}
        <span
          class="absolute right-2 bottom-2 px-2 py-0.5 rounded-full bg-amber-500/85 text-[10px] font-bold text-black"
          title="Rewatch"
        >
          Play {event.play_index}
        </span>
      {/if}
    </div>
  </a>

  <button
    type="button"
    data-on-dark
    aria-label="Options for {event.title}"
    on:click|stopPropagation={() => {
      menuOpen = !menuOpen;
      editing = false;
    }}
    class="absolute top-1.5 right-1.5 w-9 h-9 md:w-7 md:h-7 rounded-full bg-black/45 hover:bg-black/75 text-white inline-flex items-center justify-center transition-all [@media(hover:hover)]:opacity-0 group-hover:!opacity-100 focus:opacity-100 {menuOpen ||
    editing
      ? '!opacity-100'
      : ''}"
  >
    <svg class="w-4 h-4" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <circle cx="12" cy="5" r="1.8" /><circle cx="12" cy="12" r="1.8" /><circle cx="12" cy="19" r="1.8" />
    </svg>
  </button>

  {#if menuOpen}
    <div
      data-on-dark
      role="menu"
      class="absolute top-12 md:top-10 right-1.5 z-30 w-40 rounded-[12px] bg-[#0b0e18]/95 backdrop-blur-xl border border-white/15 shadow-2xl p-1"
    >
      <button
        type="button"
        role="menuitem"
        on:click|stopPropagation={openEdit}
        class="w-full text-left px-2.5 py-2.5 md:py-1.5 rounded-[8px] text-xs font-medium text-slate-200 hover:bg-white/10"
      >
        Edit watch date
      </button>
      <button
        type="button"
        role="menuitem"
        on:click|stopPropagation={() => {
          menuOpen = false;
          dispatch('deleteEvent', event.id);
        }}
        class="w-full text-left px-2.5 py-2.5 md:py-1.5 rounded-[8px] text-xs font-medium text-rose-300 hover:bg-rose-500/15"
      >
        Remove from history
      </button>
    </div>
  {/if}

  {#if editing}
    <form
      data-on-dark
      on:submit|preventDefault={submitDate}
      class="absolute top-10 right-1.5 left-1.5 z-30 rounded-[12px] bg-[#0b0e18]/95 backdrop-blur-xl border border-white/15 shadow-2xl p-2 space-y-2"
    >
      <input type="datetime-local" bind:value={editDateVal} class="glass-input w-full" />
      <div class="flex justify-end gap-1.5">
        <button type="button" on:click={() => (editing = false)} class="glass-control !h-7 !text-xs">Cancel</button>
        <button type="submit" class="btn-primary-action !h-7 !text-xs">Save</button>
      </div>
    </form>
  {/if}

  <div class="mt-2 min-w-0">
    <a
      href={mediaHref(event)}
      class="block text-[13px] font-semibold text-slate-100 truncate hover:text-indigo-300 transition-colors"
      title={event.title}
    >
      {event.title}
    </a>
    <p class="text-[11px] text-slate-400 truncate">{subtitle}</p>
  </div>
</div>
