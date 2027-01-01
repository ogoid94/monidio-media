<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { CalendarReleaseItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { kindLabel, mediaHref } from '$lib/utils/media';
  import { formatCalendarBadge } from '$lib/utils/calendarGrid';
  import Cover from './Cover.svelte';

  /** The cover of a release with the episode below it, and a tick once it is out. */
  export let item: CalendarReleaseItem;
  /** The day, where the cover does not already stand at its day. */
  export let day = '';
  export let canQuickWatch = false;
  export let watched = false;
  export let busy = false;

  const dispatch = createEventDispatcher<{ quickWatch: CalendarReleaseItem }>();

  $: code =
    item.kind === 'movie' || item.kind === 'game' ? kindLabel(item.kind) : formatCalendarBadge(item);
</script>

<article class="group relative min-w-0">
  <a href={mediaHref(item)} title={item.title} class="block">
    <Cover
      path={item.poster_path}
      kind={item.kind}
      size="w300"
      className="w-full aspect-[2/3] rounded-[6px] !border-0"
      imageClass="transition-transform duration-500 group-hover:scale-[1.04]"
    />
    <p class="mt-1.5 text-sm font-semibold text-slate-100 truncate group-hover:text-accent-300 transition-colors">
      {item.title}
    </p>
    <p class="text-xs text-slate-400 truncate">
      {#if day}<span class="font-semibold text-accent-300">{day}</span>{' · '}{/if}{code}
    </p>
  </a>
  {#if watched || canQuickWatch}
    <button
      type="button"
      disabled={busy || watched}
      on:click={() => dispatch('quickWatch', item)}
      aria-label={watched ? `Watched ${item.title}` : `Mark ${item.title} watched`}
      title={watched ? 'Watched' : 'Mark watched'}
      class="quick-add !absolute top-0 right-0"
      data-status={watched ? 'completed' : undefined}
      data-shown
    >
      <Icon name={busy ? 'loader' : 'check'} className="w-[18px] h-[18px] {busy ? 'animate-spin' : ''}" />
    </button>
  {/if}
</article>
