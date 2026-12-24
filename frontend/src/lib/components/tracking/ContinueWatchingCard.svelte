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
    nextEpisodeHref,
    tmdbImageUrl
  } from '$lib/utils/media';
  import { titleProgress } from '$lib/utils/cards';
  import { formatMinutes } from '$lib/utils/dates';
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

  $: posterUrl = tmdbImageUrl(item.poster_path, 'w200');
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
  $: progressColor = progressPercent >= 100 ? 'bg-emerald-400' : 'bg-indigo-400';
  $: isUpToDate = !item.next_episode && total > 0 && watched > 0;
</script>

<div
  class="glass-card-interactive relative overflow-hidden flex items-center justify-between gap-3 group {compact
    ? 'p-3'
    : 'p-3.5 pb-4'} {isUpToDate ? 'opacity-60 saturate-50 hover:opacity-85' : ''}"
>
  <div class="flex items-center gap-3.5 min-w-0 flex-1">
    <a
      href={itemHref}
      tabindex="-1"
      aria-hidden="true"
      class="shrink-0 flex items-center justify-center rounded-[10px] overflow-hidden bg-[#080a12] border border-white/10 {compact
        ? 'w-10 h-14'
        : 'w-14 h-20'}"
    >
      {#if posterUrl}
        <img src={posterUrl} alt="" class="w-full h-full object-cover" loading="lazy" />
      {:else}
        <Icon name={KINDS[item.kind].icon} className="w-5 h-5 text-slate-500" />
      {/if}
    </a>

    <div class="min-w-0 flex-1 space-y-1">
      <div class="flex items-center gap-2">
        <span class="text-[10px] uppercase font-bold tracking-wider text-indigo-400 shrink-0">
          {kindLabel(item.kind)}
        </span>
        {#if item.release_year}
          <span class="text-[11px] text-slate-500">{item.release_year}</span>
        {/if}
      </div>

      <a
        href={itemHref}
        class="block text-sm font-bold leading-snug text-white hover:text-indigo-300 transition-colors {compact
          ? 'truncate'
          : 'line-clamp-2'}"
        title={item.title}
      >
        {item.title}
      </a>

      <div class="text-xs {compact ? 'flex flex-wrap items-center gap-x-2.5' : 'space-y-1'}">
        {#if item.next_episode}
          <a
            href={nextHref}
            class="inline-flex items-center gap-1.5 text-slate-300 hover:text-indigo-300 font-medium transition-colors"
          >
            <span>Up next</span>
            <span class="text-indigo-400 font-mono font-bold">{nextCode}</span>
          </a>
        {:else if isUpToDate}
          <p class="text-slate-400 font-medium">Up to date</p>
        {/if}

        {#if progressParts.length > 0}
          <p class="text-[11px] text-slate-400 font-medium">
            {#each progressParts as part, i}{#if i > 0}{' · '}{/if}<span class="whitespace-nowrap">{part}</span>{/each}
          </p>
        {/if}
      </div>
    </div>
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
        class="round-action hover:border-indigo-400/50"
      >
        <Icon name="chevron-right" className="w-4 h-4" />
      </a>
    {/if}
  </div>

  {#if total > 0}
    <div class="absolute bottom-0 left-0 right-0 h-[3px] bg-white/[0.07]">
      <div
        class="{progressColor} h-full transition-all duration-300 ease-out"
        style="width: {progressPercent}%;"
      ></div>
    </div>
  {/if}
</div>
