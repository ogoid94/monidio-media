<script lang="ts">
  import { page } from '$app/stores';
  import { api, type ShowDetailResponse } from '$lib/api';

  let show: ShowDetailResponse | null = null;
  let loading = true;
  let error: string | null = null;

  $: tmdbId = Number($page.params.id);
  $: if (tmdbId) {
    loadShow(tmdbId);
  }

  async function loadShow(id: number) {
    loading = true;
    error = null;
    const { data, error: apiErr } = await api.GET('/api/v1/tv/{tmdb_id}', {
      params: { path: { tmdb_id: id } }
    });
    if (apiErr || !data) {
      error = 'TV show entry not found.';
      show = null;
    } else {
      show = data;
    }
    loading = false;
  }
</script>

<svelte:head>
  <title>{show ? `${show.name} — Monidio Media` : 'TV Show Details — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <a
    href="/tv"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-neutral-400 hover:text-neutral-200 transition-colors"
  >
    <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7" />
    </svg>
    Back to TV Shows
  </a>
</div>

{#if loading}
  <div class="p-8 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-sm text-neutral-400">
    Loading TV show details...
  </div>
{:else if error || !show}
  <div class="p-8 rounded-xl bg-rose-950/20 border border-rose-900/40 text-center text-sm text-rose-300">
    {error ?? 'TV show not found.'}
  </div>
{:else}
  <article class="space-y-8">
    <!-- Header Card -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 flex flex-col md:flex-row gap-6">
      {#if show.poster_path}
        <img
          src="https://image.tmdb.org/t/p/w500{show.poster_path}"
          alt={show.name}
          class="w-44 md:w-56 rounded-xl object-cover self-center md:self-start border border-neutral-800 shadow-lg"
        />
      {:else}
        <div class="w-44 md:w-56 aspect-[2/3] rounded-xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 self-center md:self-start">
          No Poster
        </div>
      {/if}

      <div class="flex-1 space-y-4">
        <div>
          <h1 class="text-2xl md:text-3xl font-bold text-neutral-100">{show.name}</h1>
          <p class="text-sm text-neutral-400 mt-1">
            {#if show.release_year}{show.release_year}{/if}
            {#if show.status} · {show.status}{/if}
            {#if show.networks && show.networks.length > 0} · {show.networks.join(', ')}{/if}
          </p>
        </div>

        <!-- Community Ratings & External Links (T-13) -->
        <div class="flex flex-wrap gap-3">
          <a
            href={show.tmdb_url}
            target="_blank"
            rel="noopener noreferrer"
            class="px-3.5 py-2 rounded-lg bg-neutral-950 border border-neutral-800 hover:border-emerald-500/50 text-xs flex items-center gap-2 transition-colors"
          >
            <span class="font-semibold text-emerald-400">TMDB</span>
            <span class="text-neutral-200">
              {show.tmdb_vote_average != null ? `${show.tmdb_vote_average.toFixed(1)} / 10` : 'N/A'}
            </span>
            {#if show.tmdb_vote_count != null}
              <span class="text-neutral-400">({show.tmdb_vote_count.toLocaleString()} votes)</span>
            {/if}
          </a>

          {#if show.imdb_url}
            <a
              href={show.imdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="px-3.5 py-2 rounded-lg bg-neutral-950 border border-neutral-800 hover:border-amber-500/50 text-xs flex items-center gap-2 transition-colors"
            >
              <span class="font-semibold text-amber-400">IMDb</span>
              <span class="text-neutral-200">
                {show.imdb_rating != null ? `${show.imdb_rating.toFixed(1)} / 10` : 'N/A'}
              </span>
              {#if show.imdb_votes != null}
                <span class="text-neutral-400">({show.imdb_votes.toLocaleString()} votes)</span>
              {/if}
            </a>
          {/if}
        </div>

        <!-- Genres -->
        {#if show.genres && show.genres.length > 0}
          <div class="flex flex-wrap gap-1.5">
            {#each show.genres as genre}
              <span class="px-2.5 py-1 rounded-full bg-neutral-800 text-neutral-300 text-xs border border-neutral-700/60">
                {genre}
              </span>
            {/each}
          </div>
        {/if}

        {#if show.creators && show.creators.length > 0}
          <p class="text-xs text-neutral-400">
            <span class="font-semibold text-neutral-300">Created by:</span>
            {show.creators.map(c => c.name).join(', ')}
          </p>
        {/if}

        {#if show.overview}
          <p class="text-sm text-neutral-300 leading-relaxed pt-2 border-t border-neutral-800/80">
            {show.overview}
          </p>
        {/if}
      </div>
    </div>

    <!-- Seasons List -->
    {#if show.seasons && show.seasons.length > 0}
      <div class="space-y-4">
        <h2 class="text-lg font-semibold text-neutral-100">Seasons ({show.seasons.length})</h2>
        <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-4">
          {#each show.seasons as season (season.season_number)}
            <a
              href="/tv/{show.tmdb_id}/season/{season.season_number}"
              class="group p-3 rounded-xl bg-neutral-900 border border-neutral-800 hover:border-indigo-500/50 flex gap-3 transition-colors"
            >
              {#if season.poster_path}
                <img
                  src="https://image.tmdb.org/t/p/w185{season.poster_path}"
                  alt={season.name}
                  loading="lazy"
                  class="w-16 h-24 rounded-lg object-cover border border-neutral-800 shrink-0 group-hover:scale-102 transition-transform"
                />
              {:else}
                <div class="w-16 h-24 rounded-lg bg-neutral-950 border border-neutral-800 flex items-center justify-center text-[10px] text-neutral-500 shrink-0">
                  S{season.season_number}
                </div>
              {/if}

              <div class="min-w-0 flex-1 flex flex-col justify-center">
                <h3 class="text-xs font-semibold text-neutral-100 truncate group-hover:text-indigo-400">
                  {season.name || `Season ${season.season_number}`}
                </h3>
                <p class="text-[11px] text-neutral-400 mt-1">
                  {season.episode_count} episodes
                </p>
                {#if season.air_date}
                  <p class="text-[10px] text-neutral-500 mt-0.5">
                    {season.air_date}
                  </p>
                {/if}
                <span class="text-[11px] text-indigo-400 mt-2 font-medium flex items-center gap-1">
                  View Episodes
                  <svg class="w-3 h-3 group-hover:translate-x-0.5 transition-transform" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5l7 7-7 7" />
                  </svg>
                </span>
              </div>
            </a>
          {/each}
        </div>
      </div>
    {/if}

    <!-- Cast Members -->
    {#if show.cast && show.cast.length > 0}
      <div class="space-y-3">
        <h2 class="text-lg font-semibold text-neutral-100">Series Cast</h2>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-3">
          {#each show.cast.slice(0, 12) as actor}
            <div class="p-2.5 rounded-xl bg-neutral-900 border border-neutral-800 flex items-center gap-2.5">
              {#if actor.profile_path}
                <img
                  src="https://image.tmdb.org/t/p/w185{actor.profile_path}"
                  alt={actor.name}
                  loading="lazy"
                  class="w-10 h-10 rounded-full object-cover shrink-0 border border-neutral-800"
                />
              {:else}
                <div class="w-10 h-10 rounded-full bg-neutral-950 border border-neutral-800 flex items-center justify-center text-[10px] text-neutral-500 shrink-0">
                  N/A
                </div>
              {/if}
              <div class="min-w-0 flex-1">
                <p class="text-xs font-semibold text-neutral-200 truncate">{actor.name}</p>
                {#if actor.character}
                  <p class="text-[11px] text-neutral-400 truncate">{actor.character}</p>
                {/if}
              </div>
            </div>
          {/each}
        </div>
      </div>
    {/if}

    <!-- TMDB Attribution Footer -->
    <footer class="pt-6 border-t border-neutral-900 text-center text-[11px] text-neutral-500 space-y-1">
      <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
      <p>Ratings and vote counts are enriched with IMDb datasets.</p>
    </footer>
  </article>
{/if}
