<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { CalendarReleaseItem as ReleaseItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { kindLabel, mediaHref } from '$lib/utils/media';
  import { formatCalendarBadge } from '$lib/utils/calendarGrid';
  import Cover from './Cover.svelte';

  export let item: ReleaseItem;
  export let canQuickWatch = false;
  export let watched = false;
  export let busy = false;

  const dispatch = createEventDispatcher<{ quickWatch: ReleaseItem }>();

  $: href = mediaHref(item);
  $: badgeText = formatCalendarBadge(item);
  const BADGE_COLORS: Record<string, string> = {
    anime: 'text-sky-400',
    tv: 'text-amber-400',
    movie: 'text-accent-300',
    game: 'text-emerald-400'
  };
  $: badgeColor = BADGE_COLORS[item.kind];
</script>

<a
  {href}
  class="flex items-center gap-3.5 p-2.5 squircle glass-inset hover:border-accent-400/40 transition-colors group"
>
  <Cover
    path={item.poster_path}
    kind={item.kind}
    alt={item.title}
    className="w-12 h-16 rounded-[6px]"
  />
  <div class="min-w-0 flex-1 space-y-0.5">
    <div class="flex items-center gap-1.5 flex-wrap">
      <span
        class="px-1.5 py-0.5 rounded bg-white/[0.04] border border-white/10 text-[10px] font-bold {badgeColor}"
      >
        {badgeText}
      </span>
      <span class="text-[10px] font-bold text-slate-500">
        {kindLabel(item.kind)}
      </span>
    </div>
    <p class="text-xs sm:text-sm font-bold text-white group-hover:text-accent-300 truncate max-md:line-clamp-2 max-md:whitespace-normal">
      {item.title}
    </p>
    {#if item.episode_title}
      <p class="text-[11px] text-slate-400 truncate">
        {item.episode_title}
      </p>
    {/if}
  </div>
  {#if canQuickWatch}
    <button
      type="button"
      disabled={busy || watched}
      on:click|stopPropagation|preventDefault={() => dispatch('quickWatch', item)}
      aria-label={watched ? `Watched ${item.title}` : `Mark ${item.title} watched`}
      class="shrink-0 h-9 sm:h-7 px-3 sm:px-2.5 squircle text-[11px] font-semibold border transition-colors inline-flex items-center gap-1 {watched
        ? 'bg-emerald-500/15 border-emerald-400/35 text-emerald-300 cursor-default'
        : 'bg-white/[0.05] border-white/10 text-slate-200 hover:bg-accent-600 hover:border-accent-500 hover:text-white'}"
    >
      <Icon name="check" className="w-3 h-3" />
      <span class="hidden sm:inline">{busy ? '...' : watched ? 'Watched' : 'Mark Watched'}</span>
    </button>
  {/if}
</a>
