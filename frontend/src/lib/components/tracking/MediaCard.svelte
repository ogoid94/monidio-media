<script lang="ts">
  export let mediaId: string | null = null;
  export let kind: 'movie' | 'tv' | 'anime';
  export let title: string;
  export let releaseYear: number | null = null;
  export let posterPath: string | null = null;
  export let tmdbId: number | null = null;
  export let anilistId: number | null = null;
  export let status: string | null = null;
  export let rating: number | null = null;
  export let tmdbRating: number | null = null;
  export let imdbRating: number | null = null;
  export let isAdult = false;
  export let episodesWatched = 0;
  export let totalEpisodes: number | null = null;
  export let nextEpisode: { season_number?: number | null; episode_number: number } | null = null;

  $: href =
    kind === 'anime' && anilistId
      ? `/anime/${anilistId}`
      : kind === 'movie' && tmdbId
        ? `/movies/${tmdbId}`
        : kind === 'tv' && tmdbId
          ? `/tv/${tmdbId}`
          : '#';

  $: posterUrl =
    posterPath
      ? posterPath.startsWith('http')
        ? posterPath
        : `https://image.tmdb.org/t/p/w500${posterPath}`
      : null;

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
        return s;
    }
  }
</script>

<a
  {href}
  class="group rounded-xl bg-neutral-900 border border-neutral-800 overflow-hidden hover:border-indigo-500/50 transition-colors flex flex-col"
  data-media-id={mediaId ?? undefined}
>
  <div class="aspect-[2/3] bg-neutral-950 relative overflow-hidden">
    {#if posterUrl}
      <img
        src={posterUrl}
        alt={title}
        loading="lazy"
        class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-200"
      />
    {:else}
      <div class="w-full h-full flex items-center justify-center text-xs text-neutral-600">
        No Poster
      </div>
    {/if}

    {#if isAdult}
      <span class="absolute top-2 right-2 px-1.5 py-0.5 rounded bg-rose-600/90 text-[10px] font-bold text-white shadow">
        18+
      </span>
    {/if}

    {#if status}
      <span
        class="absolute top-2 left-2 px-2 py-0.5 rounded text-[10px] font-semibold shadow backdrop-blur-sm {status === 'completed'
          ? 'bg-emerald-600/90 text-white'
          : status === 'watching'
            ? 'bg-indigo-600/90 text-white'
            : status === 'dropped'
              ? 'bg-rose-900/90 text-rose-200'
              : 'bg-neutral-800/90 text-neutral-200'}"
      >
        {formatStatus(status)}
      </span>
    {/if}
  </div>

  <div class="p-3 flex-1 flex flex-col justify-between space-y-2">
    <div>
      <h3 class="text-xs font-semibold text-neutral-100 line-clamp-2 group-hover:text-indigo-400">
        {title}
      </h3>
      <p class="text-[11px] text-neutral-400 mt-0.5">
        {releaseYear ?? 'TBA'}
      </p>
    </div>

    <div class="flex items-center justify-between text-[11px] text-neutral-300 pt-1 border-t border-neutral-800/80">
      {#if rating != null}
        <span class="text-amber-300 font-semibold">★ {rating} / 10</span>
      {:else if tmdbRating != null || imdbRating != null}
        <div class="flex items-center gap-1.5 flex-wrap">
          {#if tmdbRating != null}
            <span class="px-1.5 py-0.5 rounded bg-emerald-950/80 border border-emerald-800/60 text-emerald-400 font-medium text-[10px]">
              TMDB {tmdbRating.toFixed(1)}
            </span>
          {/if}
          {#if imdbRating != null}
            <span class="px-1.5 py-0.5 rounded bg-amber-950/80 border border-amber-800/60 text-amber-400 font-medium text-[10px]">
              IMDb {imdbRating.toFixed(1)}
            </span>
          {/if}
        </div>
      {:else}
        <span class="text-neutral-500">Unrated</span>
      {/if}

      {#if nextEpisode}
        <span class="text-indigo-400 font-mono text-[10px]">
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
