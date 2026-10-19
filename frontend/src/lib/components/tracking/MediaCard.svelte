<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ProgressBar from './ProgressBar.svelte';
  import { api } from '$lib/api';

  const dispatch = createEventDispatcher<{ add: void }>();

  export let mediaId: string | null = null;
  export let kind: 'movie' | 'tv' | 'anime';
  export let title: string;
  export let releaseYear: number | null = null;
  export let posterPath: string | null = null;
  export let tmdbId: number | null = null;
  export let anilistId: number | null = null;
  export let tconst: string | null = null;
  export let status: string | null = null;
  export let rating: number | null = null;
  export let tmdbRating: number | null = null;
  export let imdbRating: number | null = null;
  export let malScore: number | null = null;
  export let anilistScore: number | null = null;
  export let isAdult = false;
  export let rank: number | null = null;
  export let episodesWatched = 0;
  export let totalEpisodes: number | null = null;
  export let nextEpisode: { season_number?: number | null; episode_number: number } | null = null;
  export let airingStatus: string | null = null;
  export let showAddButton: boolean = false;
  export let addingToLibrary: boolean = false;

  let localAdding = false;
  let addError: string | null = null;

  async function handleQuickAdd(e: MouseEvent) {
    e.preventDefault();
    e.stopPropagation();
    dispatch('add');
    if (!tconst || addingToLibrary || localAdding) return;
    localAdding = true;
    addError = null;
    try {
      const res = await api.POST('/api/v1/imdb/{tconst}/library', {
        params: { path: { tconst } },
        body: { status: 'plan_to_watch' }
      });
      if (res.error) {
        addError = 'Failed to add';
      } else {
        status = 'plan_to_watch';
      }
    } catch {
      addError = 'Error';
    } finally {
      localAdding = false;
    }
  }

  function computeHref(
    k: 'movie' | 'tv' | 'anime',
    tmdb: number | null,
    anilist: number | null,
    tc: string | null
  ): string {
    if (k === 'anime') {
      return anilist ? `/anime/${anilist}` : '#';
    }
    if (k === 'movie') {
      if (tmdb) return `/movies/${tmdb}`;
      if (tc) return `/movies/${tc}`;
      return '#';
    }
    if (k === 'tv') {
      if (tmdb) return `/tv/${tmdb}`;
      if (tc) return `/tv/${tc}`;
      return '#';
    }
    return '#';
  }

  $: href = computeHref(kind, tmdbId, anilistId, tconst);

  $: posterUrl =
    posterPath
      ? posterPath.startsWith('http')
        ? posterPath
        : `https://image.tmdb.org/t/p/w500${posterPath}`
      : null;

  const currentYear = new Date().getFullYear();
  $: isUnreleased =
    (releaseYear != null && releaseYear > currentYear) ||
    airingStatus === 'NOT_YET_AIRED' ||
    airingStatus === 'not_yet_released';

  function formatStatus(s: string): string {
    switch (s) {
      case 'watching':
        return 'Watching';
      case 'completed':
        return 'Completed';
      case 'plan_to_watch':
        return 'Plan to Watch';
      case 'dropped':
        return 'Dropped';
      default:
        return s.replace(/_/g, ' ');
    }
  }
</script>

<a
  {href}
  target={href.startsWith('http') ? '_blank' : undefined}
  rel={href.startsWith('http') ? 'noopener noreferrer' : undefined}
  class="group relative rounded-2xl bg-neutral-900/90 border border-neutral-800/80 hover:border-neutral-700 hover:shadow-2xl hover:shadow-black/50 hover:-translate-y-1 transition-all duration-300 ease-out flex flex-col overflow-hidden"
  data-media-id={mediaId ?? undefined}
>
  <div class="aspect-[2/3] bg-neutral-950 relative overflow-hidden">
    {#if posterUrl}
      <img
        src={posterUrl}
        alt={title}
        loading="lazy"
        class="w-full h-full object-cover group-hover:scale-[1.025] transition-transform duration-500 ease-out"
      />
    {:else}
      <div class="w-full h-full flex flex-col items-center justify-center p-3 text-center text-neutral-600 bg-gradient-to-b from-neutral-900 to-neutral-950">
        <span class="text-xs font-semibold text-neutral-500">{tconst || 'No Poster'}</span>
        <span class="text-[10px] text-neutral-600 mt-1">Image not available</span>
      </div>
    {/if}

    <!-- Gradient Vignette -->
    <div class="absolute inset-0 bg-gradient-to-t from-neutral-950/80 via-transparent to-black/20 pointer-events-none"></div>

    <!-- Status Badge or Quick Add Button (Top Left) -->
    {#if status}
      <span
        class="absolute top-2 left-2 px-2.5 py-0.5 rounded-full text-[10px] font-semibold shadow-lg backdrop-blur-md border {status === 'completed'
          ? 'bg-emerald-500/90 border-emerald-400/40 text-white'
          : status === 'watching'
            ? 'bg-indigo-600/90 border-indigo-400/40 text-white'
            : status === 'plan_to_watch'
              ? 'bg-sky-600/90 border-sky-400/40 text-white'
              : status === 'dropped'
                ? 'bg-rose-800/90 border-rose-500/40 text-rose-100'
                : 'bg-neutral-800/90 border-neutral-700/40 text-neutral-200'}"
      >
        {formatStatus(status)}
      </span>
    {:else if showAddButton || tconst}
      <button
        type="button"
        on:click={handleQuickAdd}
        disabled={addingToLibrary || localAdding}
        class="absolute top-2 left-2 px-2.5 py-0.5 rounded-full text-[10px] font-semibold shadow-lg backdrop-blur-md border bg-neutral-900/90 hover:bg-indigo-600 border-neutral-700/60 hover:border-indigo-400/40 text-neutral-200 hover:text-white transition-all duration-150 z-10"
        title="Quick add to Plan to Watch"
      >
        {#if addingToLibrary || localAdding}
          Adding...
        {:else if addError}
          {addError}
        {:else}
          + Add to Library
        {/if}
      </button>
    {/if}

    <!-- Rank or Adult Badge (Top Right) -->
    <div class="absolute top-2 right-2 flex items-center gap-1.5">
      {#if rank != null}
        <span class="px-2 py-0.5 rounded-md bg-neutral-900/90 border border-neutral-700/70 backdrop-blur-md text-[11px] font-mono font-bold text-neutral-100 shadow-md">
          #{rank}
        </span>
      {/if}
      {#if isAdult}
        <span class="px-1.5 py-0.5 rounded-md bg-rose-600/90 backdrop-blur-md text-[10px] font-bold text-white shadow-md">
          18+
        </span>
      {/if}
    </div>

    <!-- In-card Progress Bar (Bottom of poster image) -->
    {#if (kind === 'tv' || kind === 'anime') && totalEpisodes && episodesWatched > 0}
      <div class="absolute bottom-0 left-0 right-0 p-1.5 bg-neutral-950/60 backdrop-blur-sm">
        <ProgressBar current={episodesWatched} total={totalEpisodes} status={status ?? 'watching'} showText={false} heightClass="h-1" />
      </div>
    {/if}
  </div>

  <div class="p-3.5 flex-1 flex flex-col justify-between space-y-2">
    <div>
      <h3 class="text-xs font-semibold text-neutral-100 line-clamp-2 group-hover:text-indigo-400 transition-colors leading-snug">
        {title}
      </h3>
      <p class="text-[11px] text-neutral-400 mt-0.5 font-medium">
        {releaseYear ?? 'TBA'}
      </p>
    </div>

    <div class="flex items-center justify-between text-[11px] text-neutral-300 pt-2 border-t border-neutral-800/60">
      {#if rating != null}
        <span class="text-amber-400 font-semibold flex items-center gap-1">
          <span>★</span> {rating} <span class="text-[10px] text-neutral-500">/ 10</span>
        </span>
      {:else if kind === 'anime'}
        <div class="flex items-center gap-2 flex-wrap">
          {#if anilistScore != null}
            <span class="flex items-center gap-1 text-sky-400 font-medium text-[10px]" title="AniList Score">
              <Icon name="anilist" className="w-10 h-4 shrink-0" />
              <span>{anilistScore}%</span>
            </span>
          {/if}
          {#if malScore != null}
            <span class="flex items-center gap-1 text-neutral-200 font-medium text-[10px]" title="MyAnimeList Score">
              <Icon name="mal" className="w-10 h-4 shrink-0" />
              <span>{malScore.toFixed(2)}</span>
            </span>
          {/if}
          {#if anilistScore == null && malScore == null}
            <span class="text-neutral-500 text-[10px]">{isUnreleased ? 'Unreleased' : 'Unrated'}</span>
          {/if}
        </div>
      {:else if tmdbRating != null || imdbRating != null}
        <div class="flex items-center gap-2 flex-wrap">
          {#if tmdbRating != null}
            <span class="flex items-center gap-1 text-cyan-400 font-medium text-[10px]" title="TMDB Rating">
              <Icon name="tmdb" className="w-10 h-4 shrink-0" />
              <span>{tmdbRating.toFixed(1)}</span>
            </span>
          {/if}
          {#if imdbRating != null}
            <span class="flex items-center gap-1 text-amber-400 font-medium text-[10px]" title="IMDb Rating">
              <Icon name="imdb" className="w-10 h-4 shrink-0" />
              <span>{imdbRating.toFixed(1)}</span>
            </span>
          {/if}
        </div>
      {:else}
        <span class="text-neutral-500 text-[10px]">{isUnreleased ? 'Unreleased' : 'Unrated'}</span>
      {/if}

      {#if nextEpisode}
        <span class="text-indigo-400 font-mono text-[10px] font-semibold">
          Next: {nextEpisode.season_number != null ? `S${nextEpisode.season_number}E${nextEpisode.episode_number}` : `Ep ${nextEpisode.episode_number}`}
        </span>
      {:else if (kind === 'tv' || kind === 'anime') && (episodesWatched > 0 || totalEpisodes != null)}
        <span class="text-neutral-400 font-mono text-[10px]">
          {episodesWatched} / {totalEpisodes ?? '—'} eps
        </span>
      {/if}
    </div>
  </div>
</a>
