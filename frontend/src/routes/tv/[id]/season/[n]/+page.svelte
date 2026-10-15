<script lang="ts">
  import { page } from '$app/stores';
  import {
    api,
    type SeasonDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import EpisodeGrid from '$lib/components/tracking/EpisodeGrid.svelte';

  let season: SeasonDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let error: string | null = null;

  $: tmdbId = Number($page.params.id);
  $: seasonNumber = Number($page.params.n);
  $: if (tmdbId && !isNaN(seasonNumber)) {
    loadSeason(tmdbId, seasonNumber);
  }

  $: seasonRating = (tracking?.season_ratings ?? []).find(
    (r) => r.season_number === seasonNumber
  )?.rating ?? null;

  $: watchedCounts = (tracking?.watch_events ?? []).reduce<Record<number, number>>((acc, ev) => {
    if (ev.season_number === seasonNumber && ev.episode_number != null) {
      acc[ev.episode_number] = (acc[ev.episode_number] || 0) + 1;
    }
    return acc;
  }, {});

  $: epRatings = (tracking?.episode_ratings ?? []).reduce<Record<number, number>>((acc, r) => {
    if (r.season_number === seasonNumber && r.episode_number != null) {
      acc[r.episode_number] = r.rating;
    }
    return acc;
  }, {});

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
      await loadTracking(season.media_id);
    }
    loading = false;
  }

  async function loadTracking(mediaId: string) {
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: mediaId } }
    });
    if (data) {
      tracking = data;
    }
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

        <!-- Season Rating Control -->
        <div class="pt-2">
          <RatingInput
            mediaId={season.media_id}
            seasonNumber={season.season_number}
            rating={seasonRating}
            label="Rate Season"
            on:change={() => season && loadTracking(season.media_id)}
          />
        </div>
      </div>
    </div>

    <!-- Episode Progress Grid -->
    {#if season.episodes && season.episodes.length > 0}
      <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 space-y-4">
        <h2 class="text-lg font-semibold text-neutral-100">Progress Grid</h2>
        <EpisodeGrid
          mediaId={season.media_id}
          seasonNumber={season.season_number}
          totalEpisodes={season.episodes.length}
          {watchedCounts}
          episodeRatings={epRatings}
          on:updated={() => season && loadTracking(season.media_id)}
        />
      </div>
    {/if}

    <!-- Episodes Detailed List with IMDb and TMDB scores -->
    <div class="space-y-4">
      <h2 class="text-lg font-semibold text-neutral-100">Episode Details</h2>

      {#if season.episodes && season.episodes.length > 0}
        <div class="space-y-3">
          {#each season.episodes as ep}
            <div class="p-4 rounded-xl bg-neutral-900 border border-neutral-800 flex flex-col md:flex-row gap-4">
              {#if ep.still_path}
                <img
                  src="https://image.tmdb.org/t/p/w300{ep.still_path}"
                  alt={ep.name}
                  class="w-full md:w-48 aspect-video rounded-lg object-cover border border-neutral-800"
                />
              {/if}

              <div class="flex-1 space-y-2">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <h3 class="text-sm font-semibold text-neutral-100">
                    <span class="text-indigo-400 font-mono">E{ep.episode_number}</span> · {ep.name}
                  </h3>
                  <div class="flex items-center gap-2">
                    {#if ep.tmdb_vote_average != null}
                      <span class="px-2 py-0.5 rounded bg-emerald-950/60 border border-emerald-800/50 text-emerald-300 text-[11px] font-medium">
                        TMDB {ep.tmdb_vote_average.toFixed(1)}
                      </span>
                    {/if}
                    {#if ep.imdb_rating != null}
                      <span class="px-2 py-0.5 rounded bg-amber-950/60 border border-amber-800/50 text-amber-300 text-[11px] font-medium">
                        IMDb {ep.imdb_rating.toFixed(1)} ({ep.imdb_votes?.toLocaleString()})
                      </span>
                    {/if}
                  </div>
                </div>

                <p class="text-xs text-neutral-400">
                  {#if ep.air_date}{ep.air_date}{/if}
                  {#if ep.runtime} · {ep.runtime} min{/if}
                </p>

                {#if ep.overview}
                  <p class="text-xs text-neutral-300 leading-relaxed line-clamp-2 md:line-clamp-none">
                    {ep.overview}
                  </p>
                {/if}
              </div>
            </div>
          {/each}
        </div>
      {:else}
        <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-xs text-neutral-500">
          No episode details available for this season.
        </div>
      {/if}
    </div>
  </article>
{/if}
