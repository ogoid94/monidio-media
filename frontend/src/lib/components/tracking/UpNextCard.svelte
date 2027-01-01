<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { LibraryEntryResponse, TimeLeftItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { formatMinutes } from '$lib/utils/dates';
  import { epCode } from '$lib/utils/episodes';
  import { mediaHref, nextEpisodeHref } from '$lib/utils/media';
  import WideCover from './WideCover.svelte';

  /** A show, anime or movie in progress, with a wide picture (Continue Watching on Home). */
  export let item: LibraryEntryResponse;
  export let timeLeft: TimeLeftItem | null = null;
  export let busy = false;

  const dispatch = createEventDispatcher<{ markNext: LibraryEntryResponse }>();

  $: next = item.next_episode;
  $: code = next ? epCode(next.season_number, next.episode_number) : '';
  $: total = item.total_episodes ?? 0;
  $: percent = total > 0 ? Math.min(100, (item.episodes_watched / total) * 100) : 0;
  $: episodesLeft = timeLeft?.episodes ?? (total > 0 ? Math.max(0, total - item.episodes_watched) : 0);
  $: left =
    next && episodesLeft > 0
      ? [`${episodesLeft} left`, timeLeft?.minutes ? formatMinutes(timeLeft.minutes) : '']
          .filter(Boolean)
          .join(' · ')
      : '';
</script>

<article class="group min-w-0">
  <a href={mediaHref(item)} tabindex="-1" aria-hidden="true" class="block">
    <div data-on-dark class="relative aspect-video overflow-hidden rounded-[8px] bg-[#181213]">
      <WideCover
        {item}
        kind={item.kind}
        imageClass="transition-transform duration-500 group-hover:scale-[1.03]"
      />
      {#if left}
        <span
          class="absolute right-2 bottom-2.5 px-2 py-0.5 rounded-[4px] bg-black/75 text-[11px] font-semibold text-white"
        >
          {left}
        </span>
      {/if}
      {#if percent > 0}
        <div class="absolute inset-x-0 bottom-0 h-1 bg-black/60">
          <div class="h-full bg-accent-400" style="width: {percent}%;"></div>
        </div>
      {/if}
    </div>
  </a>
  <div class="mt-2 flex items-start gap-2">
    <div class="min-w-0 flex-1">
      <a
        href={mediaHref(item)}
        title={item.title}
        class="block truncate text-sm font-bold text-white hover:text-accent-300 transition-colors"
      >
        {item.title}
      </a>
      <p class="text-xs text-slate-400">
        {#if next}
          <a href={nextEpisodeHref(item)} class="hover:text-accent-300 transition-colors">
            <span class="sr-only">Up next: </span>{code}
          </a>
        {:else}
          {total > 0 && item.episodes_watched > 0 ? 'Up to date' : 'Watching'}
        {/if}
      </p>
    </div>
    {#if next}
      <button
        type="button"
        disabled={busy}
        on:click={() => dispatch('markNext', item)}
        aria-label="Mark {code} of {item.title} watched"
        title="Mark {code} watched"
        class="round-action"
      >
        <Icon name={busy ? 'loader' : 'check'} className="w-4 h-4 {busy ? 'animate-spin' : ''}" />
      </button>
    {/if}
  </div>
</article>
