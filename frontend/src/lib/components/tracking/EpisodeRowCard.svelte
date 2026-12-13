<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import { hideSpoilers } from '$lib/stores/preferences';
  import { tmdbImageUrl } from '$lib/utils/media';

  export let episodeNumber: number;
  export let name: string;
  export let stillPath: string | null | undefined = null;
  export let airDate: string | null | undefined = null;
  export let runtime: number | null | undefined = null;
  export let overview: string | null | undefined = null;
  export let isWatched = false;
  export let watchCount = 0;
  export let isReleased = true;
  export let isFirstUnreleased = false;
  export let daysLeft: number | null = null;
  export let tmdbVoteAverage: number | null | undefined = null;
  export let imdbRating: number | null | undefined = null;
  export let imdbVotes: number | null | undefined = null;
  export let busy = false;
  export let redditSearchQuery = '';
  export let mediaId: string | null = null;
  export let seasonNumber: number | null = null;
  export let userRating: number | null = null;

  const dispatch = createEventDispatcher<{
    logWatch: number;
    unwatch: number;
    ratingChange: number | null;
  }>();

  $: stillUrl = tmdbImageUrl(stillPath, 'w300');

  let revealed = false;
  let lastEpKey = '';
  $: epKey = `${mediaId ?? ''}:${seasonNumber ?? ''}:${episodeNumber}`;
  $: if (epKey !== lastEpKey) {
    lastEpKey = epKey;
    revealed = false;
  }
  $: if (isWatched) {
    revealed = false;
  }
  $: spoilerHidden = $hideSpoilers && !isWatched && !revealed;
</script>

<div
  id={`episode-${episodeNumber}`}
  class="glass-card relative focus-within:z-30 p-3.5 sm:p-4 transition-all duration-200 flex flex-col md:flex-row gap-3.5 md:gap-5 {isReleased
    ? isWatched
      ? '!border-emerald-400/25'
      : ''
    : '!border-dashed opacity-75'}"
>
  {#if stillUrl}
    <div class="relative w-full md:w-52 aspect-video rounded-[12px] overflow-hidden border border-white/10 shrink-0 bg-[#080a12]">
      <img
        src={stillUrl}
        alt={spoilerHidden ? `Episode ${episodeNumber}` : name}
        class="w-full h-full object-cover transition-all duration-200 {isReleased ? '' : 'filter grayscale opacity-60'} {spoilerHidden ? 'blur-md scale-105' : ''}"
      />
      {#if !isReleased}
        <div class="absolute inset-0 bg-black/50 flex items-center justify-center">
          <span class="text-[10px] font-semibold text-slate-200 uppercase tracking-wider bg-black/70 px-2 py-1 rounded-[6px] border border-white/15">
            Unreleased
          </span>
        </div>
      {:else if spoilerHidden}
        <button
          type="button"
          data-on-dark
          on:click={() => (revealed = true)}
          class="absolute inset-0 bg-black/35 hover:bg-black/45 flex items-center justify-center transition-colors"
          aria-label="Reveal episode {episodeNumber} still"
        >
          <span class="px-2.5 py-1 rounded-full bg-black/75 border border-white/20 text-[10px] font-semibold text-white">
            Click to reveal
          </span>
        </button>
      {/if}
    </div>
  {:else}
    <div class="hidden md:flex md:w-52 aspect-video rounded-[12px] bg-[#080a12] border border-white/10 items-center justify-center text-xs font-mono text-slate-500 shrink-0">
      Ep {episodeNumber}
    </div>
  {/if}

  <div class="flex-1 flex flex-col justify-between space-y-3">
    <div class="space-y-1.5">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 flex-wrap">
          <h3 class="text-sm font-semibold {isReleased ? 'text-white' : 'text-slate-400'}">
            <span class="text-indigo-300 font-mono">E{episodeNumber}</span> ·
            {#if spoilerHidden}
              <button
                type="button"
                on:click={() => (revealed = true)}
                title="Click to reveal episode title"
                class="inline text-left blur-sm select-none hover:opacity-80 transition-all"
              >
                {name}
              </button>
            {:else}
              {name}
            {/if}
          </h3>

          {#if isWatched}
            <span class="px-2 py-0.5 rounded-[6px] bg-emerald-500/15 border border-emerald-400/30 text-emerald-300 text-[10px] font-mono font-semibold">
              {watchCount > 1 ? `✓ ${watchCount}×` : '✓ Watched'}
            </span>
          {/if}

          {#if isFirstUnreleased && daysLeft !== null}
            <span class="px-2.5 py-0.5 rounded-full bg-indigo-500/15 border border-indigo-400/35 text-indigo-300 text-xs font-semibold">
              {#if daysLeft === 0}
                Releases today
              {:else if daysLeft === 1}
                Releases tomorrow
              {:else}
                Releases in {daysLeft} days
              {/if}
            </span>
          {:else if !isReleased}
            <span class="meta-chip !text-[10px] !text-slate-400">
              Unreleased
            </span>
          {/if}

          <slot name="badges" />
        </div>

        <!-- Episode Scores (TMDB & IMDb) -->
        {#if isReleased}
          <div class="flex items-center gap-2">
            {#if tmdbVoteAverage != null}
              <div class="meta-chip !font-mono" title="TMDB Episode Score">
                <Icon name="tmdb" className="w-9 h-4 shrink-0" />
                <span class="font-bold text-slate-100">{tmdbVoteAverage.toFixed(1)}</span>
              </div>
            {/if}
            {#if imdbRating != null}
              <div class="meta-chip !font-mono" title="IMDb Episode Score">
                <Icon name="imdb" className="w-9 h-4 shrink-0" />
                <span class="font-bold text-slate-100">{imdbRating.toFixed(1)}</span>
                {#if imdbVotes}
                  <span class="text-[10px] text-slate-400">({imdbVotes.toLocaleString()})</span>
                {/if}
              </div>
            {/if}
          </div>
        {/if}
      </div>

      <p class="text-[11px] font-mono text-slate-400">
        {#if airDate}{airDate}{/if}
        {#if runtime} · {runtime} min{/if}
      </p>

      {#if overview}
        {#if spoilerHidden}
          <button
            type="button"
            on:click={() => (revealed = true)}
            title="Click to reveal episode summary"
            class="block text-left text-xs text-slate-300 leading-relaxed line-clamp-3 md:line-clamp-none blur-sm select-none hover:opacity-85 transition-all"
          >
            {overview}
          </button>
        {:else}
          <p class="text-xs text-slate-300 leading-relaxed line-clamp-3 md:line-clamp-none">
            {overview}
          </p>
        {/if}
      {/if}
    </div>

    <!-- Episode Tracking, Reddit & Personal Rating Row -->
    {#if isReleased}
      <slot name="footer">
        <div class="pt-2.5 border-t border-white/[0.08] flex flex-wrap items-center justify-between gap-3">
          <div class="flex items-center gap-2">
            <button
              type="button"
              disabled={busy}
              on:click={() => dispatch('logWatch', episodeNumber)}
              class={isWatched ? 'glass-control !h-8' : 'btn-primary-action !h-8'}
            >
              {#if busy}
                <span>...</span>
              {:else if isWatched}
                <span>+ Rewatch ({watchCount}×)</span>
              {:else}
                <Icon name="check" className="w-3.5 h-3.5 shrink-0" />
                <span>Mark Watched</span>
              {/if}
            </button>

            {#if isWatched}
              <button
                type="button"
                disabled={busy}
                on:click={() => dispatch('unwatch', episodeNumber)}
                class="glass-control !h-8 !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
              >
                Unwatch
              </button>
            {/if}

            {#if redditSearchQuery}
              <a
                href={`https://www.google.com/search?q=${encodeURIComponent(redditSearchQuery)}`}
                target="_blank"
                rel="noopener noreferrer"
                title="Search Reddit episode discussion on Google"
                class="glass-control !h-8 !w-8 !px-0 hover:!border-orange-400/50"
              >
                <Icon name="reddit" className="w-3.5 h-3.5 text-[#FF4500]" />
              </a>
            {/if}

            <slot name="actions" />
          </div>

          {#if mediaId}
            <RatingInput
              {mediaId}
              {seasonNumber}
              {episodeNumber}
              rating={userRating ?? null}
              label="Score"
              on:change={(e) => dispatch('ratingChange', e.detail.rating)}
            />
          {/if}
        </div>
      </slot>
    {:else}
      <div class="pt-2 border-t border-white/[0.06] text-[11px] text-slate-500 italic">
        Airs on {airDate ?? 'a future date'} — tracking available upon release
      </div>
    {/if}
  </div>
</div>
