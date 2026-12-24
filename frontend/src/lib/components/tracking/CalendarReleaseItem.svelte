<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { CalendarReleaseItem as ReleaseItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { kindLabel, mediaHref, tmdbImageUrl } from '$lib/utils/media';
  import { formatCalendarBadge } from '$lib/utils/calendarGrid';
  import { getRelativeDayKey } from '$lib/utils/dates';

  export let item: ReleaseItem;
  export let variant: 'cell' | 'agenda' | 'row' = 'row';
  export let showDate: boolean = false;
  export let canQuickWatch = false;
  export let watched = false;
  export let busy = false;

  const dispatch = createEventDispatcher<{ quickWatch: ReleaseItem }>();

  $: href = mediaHref(item);
  $: posterUrl = variant === 'cell' ? null : tmdbImageUrl(item.poster_path, 'w200');
  $: badgeText = formatCalendarBadge(item);
  const BADGE_COLORS: Record<string, string> = {
    anime: 'text-sky-400',
    tv: 'text-indigo-400',
    movie: 'text-emerald-400',
    game: 'text-amber-400'
  };
  $: badgeColor = BADGE_COLORS[item.kind];
  $: dateLabel = item.release_date ? getRelativeDayKey(item.release_date) : null;
</script>

{#if variant === 'cell'}
  <a
    {href}
    class="block p-1.5 rounded-[8px] glass-inset hover:border-indigo-400/40 transition-colors text-[11px] space-y-0.5 group"
  >
    <div class="flex items-center justify-between gap-1">
      <span class="font-mono font-bold text-[10px] {badgeColor}">
        {badgeText}
      </span>
      {#if item.is_watched}
        <span title="Watched" class="text-emerald-400">
          <Icon name="check" className="w-3 h-3" />
          <span class="sr-only">Watched</span>
        </span>
      {/if}
    </div>
    <p class="font-semibold text-slate-200 group-hover:text-indigo-300 truncate">
      {item.title}
    </p>
  </a>
{:else}
  <a
    {href}
    class="flex items-center gap-3.5 p-2.5 rounded-[10px] glass-inset hover:border-indigo-400/40 transition-colors group"
  >
    {#if posterUrl}
      <img
        src={posterUrl}
        alt={item.title}
        class="{variant === 'agenda' ? 'w-10 h-14' : 'w-12 h-16'} rounded-[8px] object-cover shrink-0 border border-white/10"
        loading="lazy"
      />
    {:else}
      <div class="{variant === 'agenda' ? 'w-10 h-14' : 'w-12 h-16'} rounded-[8px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[9px] text-slate-600 shrink-0">
        No Pic
      </div>
    {/if}
    <div class="min-w-0 flex-1 space-y-0.5">
      <div class="flex items-center gap-1.5 flex-wrap">
        <span
          class="{variant === 'row'
            ? 'px-1.5 py-0.5 rounded bg-white/[0.04] border border-white/10'
            : ''} text-[10px] font-mono font-bold {badgeColor}"
        >
          {badgeText}
        </span>
        {#if variant === 'row'}
          <span class="text-[10px] uppercase font-bold text-slate-500">
            {kindLabel(item.kind)}
          </span>
        {/if}
      </div>
      <p class="text-xs {variant === 'row' ? 'sm:text-sm' : ''} font-bold text-white group-hover:text-indigo-300 truncate">
        {item.title}
      </p>
      {#if item.episode_title}
        <p class="{variant === 'agenda' ? 'text-[10px]' : 'text-[11px]'} text-slate-400 truncate">
          {item.episode_title}
        </p>
      {/if}
    </div>
    {#if showDate && dateLabel}
      <span class="text-slate-400 text-[11px] font-mono shrink-0">
        {dateLabel}
      </span>
    {/if}
    {#if canQuickWatch}
      <button
        type="button"
        disabled={busy || watched}
        on:click|stopPropagation|preventDefault={() => dispatch('quickWatch', item)}
        aria-label={watched ? `Watched ${item.title}` : `Mark ${item.title} watched`}
        class="shrink-0 h-9 sm:h-7 px-3 sm:px-2.5 rounded-[7px] text-[11px] font-semibold border transition-colors inline-flex items-center gap-1 {watched
          ? 'bg-emerald-500/15 border-emerald-400/35 text-emerald-300 cursor-default'
          : 'bg-white/[0.05] border-white/10 text-slate-200 hover:bg-indigo-600 hover:border-indigo-500 hover:text-white'}"
      >
        <Icon name="check" className="w-3 h-3" />
        <span class="hidden sm:inline">{busy ? '...' : watched ? 'Watched' : 'Mark Watched'}</span>
      </button>
    {/if}
  </a>
{/if}
