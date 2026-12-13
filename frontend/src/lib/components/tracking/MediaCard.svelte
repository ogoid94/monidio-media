<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ProgressBar from './ProgressBar.svelte';
  import {
    tmdbImageUrl,
    mediaHref,
    LIBRARY_STATUS_DOT,
    formatLibraryStatus
  } from '$lib/utils/media';
  import { epCode } from '$lib/utils/episodes';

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

  /** Optional full release date (YYYY-MM-DD) for precise same-year unreleased detection. */
  export let releaseDate: string | null = null;
  /** Explicit server-provided flag; when null the card derives it from the other props. */
  export let isUnreleasedOverride: boolean | null = null;

  const todayIso = new Date().toISOString().slice(0, 10);
  const currentYear = new Date().getFullYear();

  $: isUnreleased =
    isUnreleasedOverride != null
      ? isUnreleasedOverride
      : airingStatus === 'NOT_YET_RELEASED' ||
        airingStatus === 'NOT_YET_AIRED' ||
        airingStatus === 'not_yet_released' ||
        (releaseDate != null && releaseDate !== '' && releaseDate > todayIso) ||
        (releaseDate == null && releaseYear != null && releaseYear > currentYear);

  $: href = mediaHref({ kind, tmdb_id: tmdbId, anilist_id: anilistId, tconst });
  $: posterUrl = tmdbImageUrl(posterPath, 'w500');
</script>

<a
  {href}
  target={href.startsWith('http') ? '_blank' : undefined}
  rel={href.startsWith('http') ? 'noopener noreferrer' : undefined}
  class="glass-card-interactive overflow-hidden !rounded-[16px] flex flex-col flex-1 group hover:-translate-y-1"
  data-media-id={mediaId ?? undefined}
>
  <div class="aspect-[2/3] relative overflow-hidden bg-[#080a12]">
    {#if posterUrl}
      <img
        src={posterUrl}
        alt={title}
        loading="lazy"
        decoding="async"
        class="w-full h-full object-cover group-hover:scale-[1.04] transition-transform duration-500 ease-out"
      />
    {:else}
      <div class="w-full h-full flex flex-col items-center justify-center p-3 text-center bg-gradient-to-b from-[#0e1220] to-[#080a12]">
        <span class="text-xs font-mono font-semibold text-slate-400">{tconst || 'No Poster'}</span>
        <span class="text-[10px] text-slate-500 mt-1">Image not available</span>
      </div>
    {/if}

    <!-- Gradient Vignette -->
    <div class="absolute inset-0 bg-gradient-to-t from-[#05060b]/85 via-transparent to-black/25 pointer-events-none"></div>

    <!-- Status Badge (Top Left) -->
    {#if status}
      <span
        class="absolute top-2.5 left-2.5 inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-semibold text-slate-100 bg-[#06070b]/85 border border-white/15 shadow-lg"
      >
        <span class="w-1.5 h-1.5 rounded-full {LIBRARY_STATUS_DOT[status] ?? 'bg-slate-400'}"></span>
        <span>{formatLibraryStatus(status)}</span>
      </span>
    {/if}

    <!-- Rank or Adult Badge (Top Right) -->
    <div class="absolute top-2.5 right-2.5 flex items-center gap-1.5">
      {#if rank != null}
        <span class="px-2 py-0.5 rounded-full bg-[#06070b]/85 border border-white/15 text-[11px] font-mono font-bold text-slate-100 shadow-md">
          #{rank}
        </span>
      {/if}
      {#if isAdult}
        <span class="px-2 py-0.5 rounded-full bg-rose-600/90 border border-white/20 text-[10px] font-bold text-white shadow-md">
          18+
        </span>
      {/if}
    </div>

    <!-- In-card Progress Bar (Bottom of poster image) -->
    {#if (kind === 'tv' || kind === 'anime') && totalEpisodes && episodesWatched > 0}
      <div class="absolute bottom-0 left-0 right-0 p-1.5 bg-[#06070b]/85 border-t border-white/10">
        <ProgressBar current={episodesWatched} total={totalEpisodes} status={status ?? 'watching'} showText={false} heightClass="h-1" />
      </div>
    {/if}
  </div>

  <div class="p-2.5 sm:p-3.5 flex-1 flex flex-col justify-between space-y-2">
    <div>
      <h3 class="text-xs font-semibold text-slate-100 line-clamp-2 min-h-[2.75em] group-hover:text-indigo-300 transition-colors leading-snug">
        {title}
      </h3>
      <p class="text-[11px] font-mono text-slate-400 mt-0.5">
        {releaseYear ?? 'TBA'}
      </p>
    </div>

    <div class="flex items-center justify-between text-[11px] text-slate-300 pt-2 border-t border-white/[0.07]">
      {#if isUnreleased}
        <span class="text-slate-500 text-[10px] font-medium">Unreleased</span>
      {:else if rating != null}
        <span class="text-amber-400 font-mono font-semibold flex items-center gap-1">
          <span>★</span> {rating} <span class="text-[10px] text-slate-500">/ 10</span>
        </span>
      {:else if kind === 'anime'}
        <div class="flex items-center gap-1.5 sm:gap-2 flex-wrap">
          {#if anilistScore != null}
            <span class="flex items-center gap-1.5 text-sky-300 font-mono font-semibold text-[11px]" title="AniList Score">
              <Icon name="anilist" className="w-5 h-5 shrink-0" />
              <span>{anilistScore}%</span>
            </span>
          {/if}
          {#if malScore != null}
            <span class="flex items-center gap-1.5 text-slate-200 font-mono font-semibold text-[11px]" title="MyAnimeList Score">
              <Icon name="mal" className="w-5 h-5 shrink-0" />
              <span>{malScore.toFixed(2)}</span>
            </span>
          {/if}
          {#if anilistScore == null && malScore == null}
            <span class="text-slate-500 text-[10px] font-medium">Unrated</span>
          {/if}
        </div>
      {:else if tmdbRating != null || imdbRating != null}
        <div class="flex items-center justify-start gap-1.5 sm:gap-2.5 flex-wrap">
          {#if tmdbRating != null}
            <span class="flex items-center gap-1.5 text-cyan-300 font-mono font-semibold text-[11px]" title="TMDB Rating">
              <Icon name="tmdb" className="w-7 h-3.5 shrink-0" />
              <span>{tmdbRating.toFixed(1)}</span>
            </span>
          {/if}
          {#if imdbRating != null}
            <span class="flex items-center gap-1.5 text-amber-400 font-mono font-semibold text-[11px]" title="IMDb Rating">
              <Icon name="imdb" className="w-7 h-3.5 shrink-0" />
              <span>{imdbRating.toFixed(1)}</span>
            </span>
          {/if}
        </div>
      {:else}
        <span class="text-slate-500 text-[10px] font-medium">Unrated</span>
      {/if}

      {#if nextEpisode}
        <span class="text-indigo-300 font-mono text-[10px] font-semibold">
          Next: {epCode(nextEpisode.season_number, nextEpisode.episode_number)}
        </span>
      {:else if (kind === 'tv' || kind === 'anime') && (episodesWatched > 0 || totalEpisodes != null)}
        <span class="text-slate-400 font-mono text-[10px]">
          {episodesWatched} / {totalEpisodes ?? '—'} eps
        </span>
      {/if}
    </div>
  </div>
</a>
