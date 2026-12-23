<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { LibraryEntryResponse, TimeLeftItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { tmdbImageUrl, mediaHref, nextEpisodeHref, libraryKindLabel } from '$lib/utils/media';
  import { formatMinutes } from '$lib/utils/dates';
  import { epCode } from '$lib/utils/episodes';

  export let item: LibraryEntryResponse;
  export let busy = false;
  export let showDetailsFallback = false;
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
  $: progressParts =
    item.kind === 'movie' || remaining === null
      ? []
      : [
          total > 0 ? `${watched} / ${total}` : `${watched} watched`,
          item.next_episode && remaining > 0 ? `${remaining} left` : '',
          item.next_episode && timeLeft?.minutes ? formatMinutes(timeLeft.minutes) : ''
        ]
          .filter(Boolean);
  $: progressPercent = total > 0 ? Math.min(100, Math.round((watched / total) * 100)) : 0;
  $: progressColor = progressPercent >= 100 ? 'bg-emerald-400' : 'bg-indigo-400';
  $: isUpToDate = !item.next_episode && total > 0 && watched > 0;
</script>

{#if compact}
  <div
    class="glass-card-interactive relative overflow-hidden p-3 flex items-center justify-between gap-3 group {isUpToDate
      ? 'opacity-60 saturate-50 hover:opacity-85'
      : ''}"
  >
    <div class="flex items-center gap-3 min-w-0 flex-1">
      {#if posterUrl}
        <a href={itemHref} class="shrink-0">
          <img
            src={posterUrl}
            alt={item.title ?? ''}
            class="w-10 h-14 rounded-[8px] object-cover border border-white/10"
            loading="lazy"
          />
        </a>
      {:else}
        <div class="w-10 h-14 rounded-[8px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[9px] text-slate-600 shrink-0">
          No Pic
        </div>
      {/if}

      <div class="min-w-0 flex-1 space-y-1">
        <div class="flex items-center gap-2 min-w-0">
          <span class="text-[10px] uppercase font-bold tracking-wider text-indigo-400 shrink-0">
            {libraryKindLabel(item.kind)}
          </span>
          <a
            href={itemHref}
            class="text-sm font-semibold text-white hover:text-indigo-300 truncate transition-colors"
            title={item.title}
          >
            {item.title}
          </a>
          {#if item.release_year}
            <span class="text-[11px] text-slate-500 shrink-0">{item.release_year}</span>
          {/if}
        </div>

        <div class="flex flex-wrap items-center gap-2.5 text-xs">
          {#if item.next_episode}
            <a
              href={nextHref}
              class="inline-flex items-center gap-1 text-slate-300 hover:text-indigo-300 font-medium transition-colors"
            >
              <span>Up next</span>
              <span class="text-indigo-400 font-mono font-bold">{nextCode}</span>
            </a>
          {:else if isUpToDate}
            <span class="text-slate-400 font-medium">Up to date</span>
          {/if}
          {#if progressParts.length > 0}
            <span class="text-[11px] text-slate-400 font-medium">
              {progressParts.join(' · ')}
            </span>
          {/if}
        </div>
      </div>
    </div>

    <div class="shrink-0 ml-2 flex items-center gap-1.5">
      {#if showDrop}
        <button
          type="button"
          disabled={busy}
          on:click={() => dispatch('drop', item)}
          aria-label="Drop {item.title}"
          title="Drop"
          class="w-8 h-8 rounded-full border border-white/15 bg-white/[0.04] text-slate-200 hover:border-rose-400/60 hover:bg-rose-500/20 hover:text-rose-200 inline-flex items-center justify-center transition-all disabled:opacity-50"
        >
          <Icon name="x" className="w-3.5 h-3.5" />
        </button>
      {/if}
      {#if item.next_episode}
        <button
          type="button"
          disabled={busy}
          on:click={() => dispatch('markNext', item)}
          aria-label="Mark {nextCode} watched"
          title="Mark {nextCode} watched"
          class="w-8 h-8 rounded-full border border-white/15 bg-white/[0.04] text-slate-200 hover:border-emerald-400/60 hover:bg-emerald-500/20 hover:text-emerald-200 inline-flex items-center justify-center transition-all disabled:opacity-50"
        >
          {#if busy}
            <Icon name="loader" className="w-3.5 h-3.5 animate-spin" />
          {:else}
            <Icon name="check" className="w-4 h-4" />
          {/if}
        </button>
      {:else if showDetailsFallback}
        <a
          href={itemHref}
          aria-label="View details for {item.title}"
          title="View details"
          class="w-8 h-8 rounded-full border border-white/15 bg-white/[0.04] text-slate-300 hover:border-indigo-400/50 hover:text-white inline-flex items-center justify-center transition-all"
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
{:else}
  <div
    class="glass-card-interactive relative overflow-hidden p-3.5 pb-4 flex items-center justify-between gap-3 group {isUpToDate
      ? 'opacity-60 saturate-50 hover:opacity-85'
      : ''}"
  >
    <div class="flex items-center gap-3.5 min-w-0 flex-1">
      {#if posterUrl}
        <a href={itemHref} class="shrink-0">
          <img
            src={posterUrl}
            alt={item.title ?? ''}
            class="w-14 h-20 rounded-[10px] object-cover border border-white/10"
            loading="lazy"
          />
        </a>
      {:else}
        <div class="w-14 h-20 rounded-[10px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
          No Pic
        </div>
      {/if}

      <div class="min-w-0 flex-1 space-y-1">
        <div class="flex items-center gap-2">
          <span class="text-[10px] uppercase font-bold tracking-wider text-indigo-400 shrink-0">
            {libraryKindLabel(item.kind)}
          </span>
          {#if item.release_year}
            <span class="text-[11px] text-slate-500">{item.release_year}</span>
          {/if}
        </div>

        <a
          href={itemHref}
          class="block text-sm font-bold leading-snug text-white hover:text-indigo-300 line-clamp-2 transition-colors"
          title={item.title}
        >
          {item.title}
        </a>

        {#if item.next_episode}
          <a
            href={nextHref}
            class="inline-flex items-center gap-1.5 text-xs text-slate-300 hover:text-indigo-300 font-medium transition-colors"
          >
            <span>Up next</span>
            <span class="text-indigo-400 font-mono font-bold">{nextCode}</span>
          </a>
        {:else if isUpToDate}
          <p class="text-xs text-slate-400 font-medium">Up to date</p>
        {/if}

        {#if progressParts.length > 0}
          <p class="text-[11px] text-slate-400 font-medium">
            {#each progressParts as part, i}{#if i > 0}{' · '}{/if}<span class="whitespace-nowrap">{part}</span>{/each}
          </p>
        {/if}
      </div>
    </div>

    <div class="shrink-0 flex flex-col gap-1.5">
      {#if showDrop}
        <button
          type="button"
          disabled={busy}
          on:click={() => dispatch('drop', item)}
          aria-label="Drop {item.title}"
          title="Drop"
          class="w-9 h-9 rounded-full border border-white/15 bg-white/[0.04] text-slate-200 hover:border-rose-400/60 hover:bg-rose-500/20 hover:text-rose-200 inline-flex items-center justify-center transition-all disabled:opacity-50"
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
          class="w-9 h-9 rounded-full border border-white/15 bg-white/[0.04] text-slate-200 hover:border-emerald-400/60 hover:bg-emerald-500/20 hover:text-emerald-200 inline-flex items-center justify-center transition-all disabled:opacity-50"
        >
          {#if busy}
            <Icon name="loader" className="w-4 h-4 animate-spin" />
          {:else}
            <Icon name="check" className="w-4 h-4" />
          {/if}
        </button>
      {:else if showDetailsFallback}
        <a
          href={itemHref}
          aria-label="View details for {item.title}"
          title="View details"
          class="w-9 h-9 rounded-full border border-white/15 bg-white/[0.04] text-slate-300 hover:border-indigo-400/50 hover:text-white inline-flex items-center justify-center transition-all"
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
{/if}
