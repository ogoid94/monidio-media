<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { hideSpoilers } from '$lib/stores/preferences';
  import { formatShortDate } from '$lib/utils/dates';
  import { tmdbImageUrl } from '$lib/utils/media';
  import EpisodeActions from './EpisodeActions.svelte';

  /** An episode in the checklist of a season: one line with a tick, which opens the picture, the
   * summary and the actions. The next episode starts open. */
  export let episodeNumber: number;
  export let name: string;
  export let stillPath: string | null | undefined = null;
  export let airDate: string | null | undefined = null;
  export let runtime: number | null | undefined = null;
  export let overview: string | null | undefined = null;
  export let isNext = false;
  export let isWatched = false;
  export let watchCount = 0;
  export let isReleased = true;
  /** Days until the first episode that is not out yet. */
  export let daysLeft: number | null = null;
  export let tmdbVoteAverage: number | null | undefined = null;
  export let imdbRating: number | null | undefined = null;
  export let imdbVotes: number | null | undefined = null;
  export let busy = false;
  export let redditSearchQuery = '';
  /** Without it the episode has no actions of its own (see the `footer` slot). */
  export let mediaId: string | null = null;
  export let seasonNumber: number | null = null;
  export let userRating: number | null = null;
  /** False when the tick can't mark the episode, such as one that belongs to several entries. */
  export let canMark = true;

  const dispatch = createEventDispatcher<{
    logWatch: number;
    unwatch: number;
    ratingChange: void;
  }>();

  // Some TMDB summaries contain a raw "&amp;"
  $: summary = overview?.replace(/&amp;/g, '&');
  $: stillUrl = tmdbImageUrl(stillPath, 'w780');

  let open = false;
  let revealed = false;
  let lastKey = '';
  let wasNext = false;
  $: key = `${mediaId ?? ''}:${seasonNumber ?? ''}:${episodeNumber}`;
  $: if (key !== lastKey) {
    lastKey = key;
    wasNext = open = isNext;
    revealed = false;
  }
  // Marking an episode watched closes it and opens the one after it
  $: if (isNext !== wasNext) wasNext = open = isNext;
  $: spoilerHidden = $hideSpoilers && !isWatched && !revealed;

  $: date = formatShortDate(airDate);
  $: facts = [
    date,
    runtime ? `${runtime} min` : null,
    watchCount > 1 ? `watched ${watchCount}×` : null
  ]
    .filter(Boolean)
    .join(' · ');
  $: score = imdbRating ?? tmdbVoteAverage;
  $: release =
    daysLeft === 0
      ? 'Today'
      : daysLeft === 1
        ? 'Tomorrow'
        : daysLeft != null
          ? `In ${daysLeft} days`
          : (date ?? 'Not out yet');

  /** A click on the picture or the text opens and closes it too; its buttons and menus keep their own job. */
  function toggleFromCard(e: MouseEvent) {
    if (!open) return;
    // The path, because a button may have replaced its icon (the target) by now
    const inside = e.composedPath().slice(0, e.composedPath().indexOf(e.currentTarget!));
    const control = 'button, a, input, select, label, .glass-popover';
    if (inside.some((el) => el instanceof Element && el.matches(control))) return;
    if (window.getSelection()?.toString()) return; // the user is selecting text
    open = !open;
  }

  function tick() {
    if (isWatched || !canMark) open = !open;
    else dispatch('logWatch', episodeNumber);
  }
</script>

<!-- The line with the name is the button for keyboards and screen readers -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div
  id={`episode-${episodeNumber}`}
  on:click={toggleFromCard}
  class="episode {open ? 'episode-big cursor-pointer focus-within:z-30' : ''}"
>
  {#if open && stillUrl}
    <div class="episode-still">
      <img
        src={stillUrl}
        alt=""
        loading="lazy"
        class="w-full h-full object-cover {isReleased ? '' : 'grayscale opacity-60'} {spoilerHidden
          ? 'blur-md scale-105'
          : ''}"
      />
      {#if spoilerHidden}
        <button
          type="button"
          data-on-dark
          on:click={() => (revealed = true)}
          class="absolute inset-0 bg-black/35 flex items-center justify-center"
          aria-label="Reveal episode {episodeNumber}"
        >
          <span class="px-2.5 py-1 squircle-sm bg-black/75 border border-white/20 text-xs font-semibold text-white">
            Reveal
          </span>
        </button>
      {/if}
    </div>
  {/if}

  <div class="min-w-0 flex-1">
    <div class="flex items-center gap-3">
      <button
        type="button"
        on:click={() => (open = !open)}
        aria-expanded={open}
        class="episode-line"
      >
        {#if !open}<span class="w-8 shrink-0 font-bold text-accent-300">E{episodeNumber}</span>{/if}
        <span class="min-w-0 flex-1">
          {#if isNext}
            <span class="block text-xs font-bold text-accent-300">Next</span>
          {/if}
          <span class="line-clamp-2 {open ? 'font-semibold' : ''} {isReleased ? 'text-slate-100' : 'text-slate-400'}">
            {#if open}<span class="text-accent-300">E{episodeNumber}</span>{' '}{/if}{spoilerHidden
              ? `Episode ${episodeNumber}`
              : name}
          </span>
          {#if open && facts}
            <span class="block text-xs text-slate-400 mt-0.5">{facts}</span>
          {/if}
        </span>
        {#if !isReleased}
          <span class="text-xs text-slate-400 shrink-0">{release}</span>
        {:else if score != null && !open}
          <span class="text-xs text-slate-400 shrink-0">
            <span class="sr-only">Score</span>
            {score.toFixed(1)}
          </span>
        {/if}
      </button>

      {#if isReleased && (canMark || isWatched)}
        <button
          type="button"
          disabled={busy}
          on:click={tick}
          class="episode-tick"
          data-watched={isWatched || undefined}
          aria-label={isWatched
            ? `Episode ${episodeNumber} is watched, show actions`
            : `Mark episode ${episodeNumber} watched`}
        >
          <Icon name={busy ? 'loader' : 'check'} className="w-5 h-5 {busy ? 'animate-spin' : ''}" />
        </button>
      {/if}
    </div>

    {#if open}
      <div class="space-y-3 pt-2 pb-1">
        {#if isReleased && (tmdbVoteAverage != null || imdbRating != null)}
          <div class="flex items-center gap-4 text-xs font-semibold text-slate-200">
            {#if tmdbVoteAverage != null}
              <span class="inline-flex items-center gap-1.5" title="TMDB score">
                <Icon name="tmdb" className="w-[22px] h-4 shrink-0" />
                {tmdbVoteAverage.toFixed(1)}
              </span>
            {/if}
            {#if imdbRating != null}
              <span
                class="inline-flex items-center gap-1.5"
                title={imdbVotes ? `IMDb score, ${imdbVotes.toLocaleString()} votes` : 'IMDb score'}
              >
                <Icon name="imdb" className="w-8 h-4 shrink-0" />
                {imdbRating.toFixed(1)}
              </span>
            {/if}
          </div>
        {/if}
        {#if summary}
          {#if spoilerHidden}
            <button
              type="button"
              on:click={() => (revealed = true)}
              class="text-xs font-semibold text-accent-300"
            >
              Show the summary
            </button>
          {:else}
            <p class="text-xs text-slate-300 leading-relaxed">{summary}</p>
          {/if}
        {/if}
        {#if isReleased}
          <slot name="footer">
            {#if mediaId}
              <EpisodeActions
                {mediaId}
                {seasonNumber}
                {episodeNumber}
                count={watchCount}
                rating={userRating}
                {busy}
                redditQuery={redditSearchQuery}
                on:log={() => dispatch('logWatch', episodeNumber)}
                on:unwatch={() => dispatch('unwatch', episodeNumber)}
                on:rate={() => dispatch('ratingChange')}
              />
            {/if}
          </slot>
        {/if}
      </div>
    {/if}
  </div>
</div>
