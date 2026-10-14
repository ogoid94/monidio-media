<script lang="ts">
  import { page } from '$app/stores';
  import { api, type SeasonDetailResponse } from '$lib/api';

  let season: SeasonDetailResponse | null = null;
  let loading = true;
  let error: string | null = null;

  $: tmdbId = Number($page.params.id);
  $: seasonNumber = Number($page.params.n);
  $: if (tmdbId && !isNaN(seasonNumber)) {
    loadSeason(tmdbId, seasonNumber);
  }

  async function loadSeason(id: number, sNum: number) {
    loading = true;
    error = null;
    const { data, error: apiErr } = await api.GET('/api/v1/tv/{tmdb_id}/season/{season_number}', {
      params: {
        path: {
          tmdb_id: id,
          season_number: sNum
        }
      }
    });
    if (apiErr || !data) {
      error = 'Season details not found.';
      season = null;
    } else {
      season = data;
    }
    loading = false;
  }
</script>

<svelte:head>
  <title>{season ? `${season.show_name} — ${season.name} — Monidio Media` : 'Season Details — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <a
    href="/tv/{tmdbId}"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-neutral-400 hover:text-neutral-200 transition-colors"
  >
    <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7" />
    </svg>
    Back to {season ? season.show_name : 'Series'}
  </a>
</div>

{#if loading}
  <div class="p-8 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-sm text-neutral-400">
    Loading season episodes...
  </div>
{:else if error || !season}
  <div class="p-8 rounded-xl bg-rose-950/20 border border-rose-900/40 text-center text-sm text-rose-300">
    {error ?? 'Season not found.'}
  </div>
{:else}
  <article class="space-y-8">
    <!-- Season Header -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 flex flex-col md:flex-row gap-6">
      {#if season.poster_path}
        <img
          src="https://image.tmdb.org/t/p/w300{season.poster_path}"
          alt={season.name}
          class="w-36 md:w-44 rounded-xl object-cover self-center md:self-start border border-neutral-800 shadow-lg"
        />
      {:else}
        <div class="w-36 md:w-44 aspect-[2/3] rounded-xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 self-center md:self-start">
          S{season.season_number}
        </div>
      {/if}

      <div class="flex-1 space-y-3">
        <div>
          <a
            href="/tv/{season.tmdb_id}"
            class="text-sm font-semibold text-indigo-400 hover:text-indigo-300 transition-colors"
          >
            {season.show_name}
          </a>
          <h1 class="text-2xl md:text-3xl font-bold text-neutral-100 mt-0.5">
            {season.name || `Season ${season.season_number}`}
          </h1>
          <p class="text-xs text-neutral-400 mt-1">
            {#if season.air_date}Premiered {season.air_date} · {/if}
            {season.episodes?.length ?? 0} Episodes
          </p>
        </div>
      </div>
    </div>

    <!-- Episodes List -->
    <div class="space-y-4">
      <h2 class="text-lg font-semibold text-neutral-100">Episodes</h2>

      {#if season.episodes && season.episodes.length > 0}
        <div class="space-y-3">
          {#each season.episodes as ep (ep.episode_number)}
            <div class="p-4 rounded-xl bg-neutral-900 border border-neutral-800 flex flex-col sm:flex-row gap-4 hover:border-neutral-700 transition-colors">
              {#if ep.still_path}
                <img
                  src="https://image.tmdb.org/t/p/w300{ep.still_path}"
                  alt={ep.name}
                  loading="lazy"
                  class="w-full sm:w-48 aspect-video rounded-lg object-cover border border-neutral-800 shrink-0 self-start"
                />
              {:else}
                <div class="w-full sm:w-48 aspect-video rounded-lg bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 shrink-0 self-start">
                  Episode {ep.episode_number}
                </div>
              {/if}

              <div class="flex-1 min-w-0 space-y-2">
                <div class="flex flex-col sm:flex-row sm:items-baseline justify-between gap-1">
                  <h3 class="text-sm font-semibold text-neutral-100">
                    <span class="text-indigo-400 mr-1.5">{ep.episode_number}.</span>
                    {ep.name || `Episode ${ep.episode_number}`}
                  </h3>
                  <div class="text-[11px] text-neutral-400">
                    {#if ep.air_date}{ep.air_date}{/if}
                    {#if ep.runtime} · {ep.runtime}m{/if}
                  </div>
                </div>

                <!-- Episode Ratings: TMDB & IMDb (T-13) -->
                <div class="flex flex-wrap items-center gap-3 text-xs">
                  <span class="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-neutral-950 border border-neutral-800" title="TMDB Vote Average">
                    <span class="text-emerald-400 font-semibold text-[11px]">TMDB</span>
                    <span class="text-neutral-200">{ep.tmdb_vote_average != null ? ep.tmdb_vote_average.toFixed(1) : '—'}</span>
                  </span>

                  {#if ep.imdb_rating != null}
                    {#if ep.imdb_tconst}
                      <a
                        href="https://www.imdb.com/title/{ep.imdb_tconst}/"
                        target="_blank"
                        rel="noopener noreferrer"
                        class="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-neutral-950 border border-neutral-800 hover:border-amber-500/50 transition-colors"
                        title="IMDb Episode Rating"
                      >
                        <span class="text-amber-400 font-semibold text-[11px]">IMDb</span>
                        <span class="text-neutral-200 font-medium">{ep.imdb_rating.toFixed(1)}</span>
                        {#if ep.imdb_votes != null}
                          <span class="text-neutral-500 text-[10px]">({ep.imdb_votes.toLocaleString()})</span>
                        {/if}
                      </a>
                    {:else}
                      <span class="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-neutral-950 border border-neutral-800" title="IMDb Episode Rating">
                        <span class="text-amber-400 font-semibold text-[11px]">IMDb</span>
                        <span class="text-neutral-200 font-medium">{ep.imdb_rating.toFixed(1)}</span>
                        {#if ep.imdb_votes != null}
                          <span class="text-neutral-500 text-[10px]">({ep.imdb_votes.toLocaleString()})</span>
                        {/if}
                      </span>
                    {/if}
                  {:else}
                    <span class="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-neutral-950 border border-neutral-800 text-neutral-500" title="No IMDb Episode Rating">
                      <span class="text-amber-400/50 font-semibold text-[11px]">IMDb</span>
                      <span>—</span>
                    </span>
                  {/if}
                </div>

                {#if ep.overview}
                  <p class="text-xs text-neutral-300 leading-relaxed pt-1 line-clamp-3">
                    {ep.overview}
                  </p>
                {/if}
              </div>
            </div>
          {/each}
        </div>
      {:else}
        <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-xs text-neutral-500">
          No episodes recorded for this season.
        </div>
      {/if}
    </div>

    <!-- TMDB Attribution Footer -->
    <footer class="pt-6 border-t border-neutral-900 text-center text-[11px] text-neutral-500 space-y-1">
      <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
      <p>Ratings and vote counts are enriched with IMDb datasets.</p>
    </footer>
  </article>
{/if}
