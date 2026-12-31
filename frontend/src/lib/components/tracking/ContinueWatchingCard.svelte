<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { LibraryEntryResponse, TimeLeftItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import {
    KINDS,
    hasEpisodes,
    isTitleKind,
    kindLabel,
    mediaHref,
    nextEpisodeHref
  } from '$lib/utils/media';
  import Cover from './Cover.svelte';
  import { titleProgress } from '$lib/utils/cards';
  import { formatMinutes, formatYear } from '$lib/utils/dates';
  import { epCode } from '$lib/utils/episodes';

  /** A title in progress. Books and games have one button to log a finish or a play. */
  export let item: LibraryEntryResponse;
  export let busy = false;
  export let compact = false;
  export let timeLeft: TimeLeftItem | null = null;
  export let showDrop = false;

  const dispatch = createEventDispatcher<{
    markNext: LibraryEntryResponse;
    drop: LibraryEntryResponse;
  }>();

  $: itemHref = mediaHref(item);
  $: nextHref = nextEpisodeHref(item);
  $: nextCode = item.next_episode
    ? epCode(item.next_episode.season_number, item.next_episode.episode_number)
    : '';
  $: watched = item.episodes_watched ?? 0;
  $: total = item.total_episodes ?? 0;
  $: remaining = timeLeft?.episodes ?? (total > 0 ? Math.max(0, total - watched) : null);
  $: words = KINDS[item.kind].history;
  $: progressParts = (
    !hasEpisodes(item.kind) || remaining === null
      ? [titleProgress(item)]
      : [
          total > 0 ? `${watched} / ${total}` : `${watched} watched`,
          item.next_episode && remaining > 0 ? `${remaining} left` : '',
          item.next_episode && timeLeft?.minutes ? formatMinutes(timeLeft.minutes) : ''
        ]
  ).filter(Boolean);
  $: progressPercent = total > 0 ? Math.min(100, Math.round((watched / total) * 100)) : 0;
  $: progressColor = progressPercent >= 100 ? 'bg-emerald-400' : 'bg-accent-400';
  $: isUpToDate = !item.next_episode && total > 0 && watched > 0;
</script>

<div
  class="glass-card-interactive relative overflow-hidden flex items-center gap-3.5 pr-3 group {isUpToDate
    ? 'opacity-60 saturate-50 hover:opacity-85'
    : ''}"
>
  <a href={itemHref} tabindex="-1" aria-hidden="true" class="shrink-0 self-stretch">
    <Cover
      path={item.poster_path}
      kind={item.kind}
      size="w300"
      className="{compact ? 'w-14 min-h-[84px]' : 'w-[70px] min-h-[104px]'} h-full !border-0"
    />
  </a>

  <div class="min-w-0 flex-1 py-3">
    <a
      href={itemHref}
      class="block text-base font-bold leading-tight text-white hover:text-accent-300 transition-colors {compact
        ? 'truncate'
        : 'line-clamp-2'}"
      title={item.title}
    >
      {item.title}
    </a>

    <p class="mt-1 text-[13px] text-slate-400">
      {#if item.next_episode}
        <a href={nextHref} class="font-bold text-white hover:text-accent-300 transition-colors">
          <span class="sr-only">Up next: </span>{nextCode}</a
        >{:else if isUpToDate}Up to date{/if}{#each progressParts as part, i}{#if i > 0 || item.next_episode || isUpToDate}{', '}{/if}<span
          class="whitespace-nowrap">{part}</span
        >{/each}
    </p>

    <p class="mt-0.5 text-xs text-slate-500">
      {kindLabel(item.kind)}{item.release_year ? `, ${formatYear(item.release_year)}` : ''}
    </p>
  </div>

  <div class="shrink-0 flex gap-1.5 {compact ? 'items-center' : 'flex-col'}">
    {#if showDrop}
      <button
        type="button"
        disabled={busy}
        on:click={() => dispatch('drop', item)}
        aria-label="Drop {item.title}"
        title="Drop"
        class="round-action hover:border-rose-400/60 hover:bg-rose-500/20 hover:text-rose-200"
      >
        <Icon name="x" className="w-4 h-4" />
      </button>
    {/if}
    {#if item.next_episode}
      <button
        type="button"
        disabled={busy}
        on:click={() => dispatch('markNext', item)}
        aria-label="Mark {nextCode} watched"
        title="Mark {nextCode} watched"
        class="round-action hover:border-emerald-400/60 hover:bg-emerald-500/20 hover:text-emerald-200"
      >
        <Icon name={busy ? 'loader' : 'check'} className="w-4 h-4 {busy ? 'animate-spin' : ''}" />
      </button>
    {:else if isTitleKind(item.kind)}
      <button
        type="button"
        disabled={busy}
        on:click={() => dispatch('markNext', item)}
        aria-label="{words.log}: {item.title}"
        title={words.log}
        class="round-action hover:border-emerald-400/60 hover:bg-emerald-500/20 hover:text-emerald-200"
      >
        <Icon
          name={busy ? 'loader' : item.kind === 'boardgame' ? 'plus' : 'check'}
          className="w-4 h-4 {busy ? 'animate-spin' : ''}"
        />
      </button>
    {:else}
      <a
        href={itemHref}
        aria-label="View details for {item.title}"
        title="View details"
        class="round-action hover:border-accent-400/50"
      >
        <Icon name="chevron-right" className="w-4 h-4" />
      </a>
    {/if}
  </div>

  {#if total > 0}
    <div class="absolute bottom-0 left-0 right-0 h-1 bg-white/[0.12]">
      <div
        class="{progressColor} h-full transition-all duration-300 ease-out"
        style="width: {progressPercent}%;"
      ></div>
    </div>
  {/if}
</div>
