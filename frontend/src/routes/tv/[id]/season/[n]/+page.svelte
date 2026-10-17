<script lang="ts">
  import { page } from '$app/stores';
  import {
    api,
    type SeasonDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import EpisodeScoreHeatmap from '$lib/components/tracking/EpisodeScoreHeatmap.svelte';

  let season: SeasonDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let error: string | null = null;
  let markingSeason = false;
  let busyEps: Record<number, boolean> = {};

  $: tmdbId = Number($page.params.id);
  $: seasonNumber = Number($page.params.n);
  $: if (tmdbId && !isNaN(seasonNumber)) {
    loadSeason(tmdbId, seasonNumber);
  }

  $: seasonRating = (tracking?.season_ratings ?? []).find(
    (r) => r.season_number === seasonNumber
  )?.rating ?? null;

  $: watchedCounts = (tracking?.watched_counts ?? []).reduce<Record<number, number>>((acc, c) => {
    if (c.season_number === seasonNumber && c.episode_number != null) {
      acc[c.episode_number] = c.count;
    }
    return acc;
  }, {});

  $: epRatings = (tracking?.episode_ratings ?? []).reduce<Record<number, number>>((acc, r) => {
    if (r.season_number === seasonNumber && r.episode_number != null) {
      acc[r.episode_number] = r.rating;
    }
    return acc;
  }, {});

  $: watchedEpisodeCount = season?.episodes?.filter(
    (ep) => (watchedCounts[ep.episode_number] ?? 0) > 0
  ).length ?? 0;

  $: isAllWatched = season?.episodes && season.episodes.length > 0 && watchedEpisodeCount === season.episodes.length;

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

  async function markSeasonWatched() {
    if (!season?.episodes || !season.media_id) return;
    markingSeason = true;
    try {
      const unwatched = season.episodes.filter(
        (ep) => (watchedCounts[ep.episode_number] ?? 0) === 0
      );
      const toMark = unwatched.length > 0 ? unwatched : season.episodes;
      await Promise.all(
        toMark.map((ep) =>
          api.POST('/api/v1/watch-events', {
            body: {
              media_id: season!.media_id,
              season_number: season!.season_number,
              episode_number: ep.episode_number
            }
          })
        )
      );
      await loadTracking(season.media_id);
    } finally {
      markingSeason = false;
    }
  }

  async function logEpisodeWatch(epNum: number) {
    if (!season?.media_id) return;
    busyEps = { ...busyEps, [epNum]: true };
    try {
      await api.POST('/api/v1/watch-events', {
        body: {
          media_id: season.media_id,
          season_number: season.season_number,
          episode_number: epNum
        }
      });
      await loadTracking(season.media_id);
    } finally {
      busyEps = { ...busyEps, [epNum]: false };
    }
  }

  function scrollToEpisode(epNum: number) {
    const el = document.getElementById(`episode-${epNum}`);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      el.classList.add('ring-2', 'ring-indigo-500');
      setTimeout(() => el.classList.remove('ring-2', 'ring-indigo-500'), 2000);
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
  <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-sm text-neutral-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin"></div>
    <span>Loading season episodes...</span>
  </div>
{:else if error || !season}
  <div class="p-8 rounded-2xl bg-rose-950/20 border border-rose-900/40 text-center text-sm text-rose-300">
    {error ?? 'Season not found.'}
  </div>
{:else}
  <article class="space-y-8">
    <!-- Season Header Card -->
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

      <div class="flex-1 space-y-4">
        <div>
          <a
            href="/tv/{season.tmdb_id}"
            class="text-xs font-semibold uppercase tracking-wider text-indigo-400 hover:text-indigo-300 transition-colors"
          >
            ← {season.show_name}
          </a>
          <h1 class="text-2xl md:text-3xl font-bold text-neutral-100 mt-1">
            {season.name || `Season ${season.season_number}`}
          </h1>
          <p class="text-xs text-neutral-400 mt-1">
            {#if season.air_date}Premiered {season.air_date} · {/if}
            {season.episodes?.length ?? 0} Episodes
            <span class="ml-2 font-medium {isAllWatched ? 'text-emerald-400' : 'text-neutral-300'}">
              ({watchedEpisodeCount} / {season.episodes?.length ?? 0} watched)
            </span>
          </p>
        </div>

        <!-- Controls: Mark Season as Watched + Season Rating -->
        <div class="p-4 rounded-xl bg-neutral-950 border border-neutral-800 flex flex-wrap items-center gap-4">
          <button
            type="button"
            disabled={markingSeason}
            on:click={markSeasonWatched}
            class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm flex items-center gap-2 disabled:opacity-50 {isAllWatched
              ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200 border border-neutral-700'
              : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
          >
            {#if markingSeason}
              <span class="animate-spin text-xs">⟳</span>
              <span>Marking...</span>
            {:else if isAllWatched}
              <span class="text-emerald-400 font-bold">✓</span>
              <span>Season Watched (+ Rewatch All)</span>
            {:else}
              <span class="font-bold">✓</span>
              <span>Mark Season as Watched ({season.episodes ? season.episodes.length - watchedEpisodeCount : 0} left)</span>
            {/if}
          </button>

          <RatingInput
            mediaId={season.media_id}
            seasonNumber={season.season_number}
            rating={seasonRating}
            label="Season Rating"
            on:change={() => season && loadTracking(season.media_id)}
          />
        </div>
      </div>
    </div>

    <!-- Episode Score Heatmap (Heatmap with source selection) -->
    {#if season.episodes && season.episodes.length > 0}
      <EpisodeScoreHeatmap
        episodes={season.episodes}
        on:select={(e) => scrollToEpisode(e.detail)}
      />
    {/if}

    <!-- Episodes Detailed List with Ratings & Status -->
    <div class="space-y-4">
      <div class="flex items-center justify-between">
        <div>
          <h2 class="text-lg font-semibold text-neutral-100">Episode Details</h2>
          <p class="text-xs text-neutral-400">
            Ratings, overview, and tracking status per episode
          </p>
        </div>
      </div>

      {#if season.episodes && season.episodes.length > 0}
        <div class="space-y-3">
          {#each season.episodes as ep}
            {@const count = watchedCounts[ep.episode_number] ?? 0}
            {@const isWatched = count > 0}
            <div
              id={`episode-${ep.episode_number}`}
              class="p-4 rounded-2xl bg-neutral-900 border transition-all duration-200 flex flex-col md:flex-row gap-5 {isWatched
                ? 'border-neutral-800/80 bg-neutral-900/95'
                : 'border-neutral-800 bg-neutral-900'}"
            >
              {#if ep.still_path}
                <img
                  src="https://image.tmdb.org/t/p/w300{ep.still_path}"
                  alt={ep.name}
                  class="w-full md:w-52 aspect-video rounded-xl object-cover border border-neutral-800 flex-shrink-0"
                />
              {:else}
                <div class="w-full md:w-52 aspect-video rounded-xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 flex-shrink-0">
                  Ep {ep.episode_number}
                </div>
              {/if}

              <div class="flex-1 flex flex-col justify-between space-y-3">
                <div class="space-y-1.5">
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <h3 class="text-sm font-semibold text-neutral-100">
                      <span class="text-indigo-400 font-mono">E{ep.episode_number}</span> · {ep.name}
                    </h3>
                    <!-- Episode Scores (TMDB & IMDb) -->
                    <div class="flex items-center gap-2">
                      {#if ep.tmdb_vote_average != null}
                        <span class="px-2 py-0.5 rounded-lg bg-emerald-950/70 border border-emerald-800/60 text-emerald-400 text-xs font-semibold" title="TMDB Score">
                          TMDB {ep.tmdb_vote_average.toFixed(1)}
                        </span>
                      {/if}
                      {#if ep.imdb_rating != null}
                        <span class="px-2 py-0.5 rounded-lg bg-amber-950/70 border border-amber-800/60 text-amber-400 text-xs font-semibold" title="IMDb Score">
                          IMDb {ep.imdb_rating.toFixed(1)}
                          {#if ep.imdb_votes}
                            <span class="text-[10px] text-amber-500/70">({ep.imdb_votes.toLocaleString()})</span>
                          {/if}
                        </span>
                      {/if}
                    </div>
                  </div>

                  <p class="text-[11px] text-neutral-400">
                    {#if ep.air_date}{ep.air_date}{/if}
                    {#if ep.runtime} · {ep.runtime} min{/if}
                  </p>

                  {#if ep.overview}
                    <p class="text-xs text-neutral-300 leading-relaxed line-clamp-3 md:line-clamp-none">
                      {ep.overview}
                    </p>
                  {/if}
                </div>

                <!-- Episode Tracking & Personal Rating Row -->
                <div class="pt-2 border-t border-neutral-800/70 flex flex-wrap items-center justify-between gap-3">
                  <div class="flex items-center gap-3">
                    <button
                      type="button"
                      disabled={busyEps[ep.episode_number]}
                      on:click={() => logEpisodeWatch(ep.episode_number)}
                      class="px-3.5 py-1.5 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 {isWatched
                        ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200 border border-neutral-700'
                        : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
                    >
                      {busyEps[ep.episode_number] ? '...' : isWatched ? `+ Rewatch (${count}×)` : 'Mark Watched'}
                    </button>

                    {#if isWatched}
                      <span class="px-2 py-0.5 rounded-full text-[11px] font-medium bg-emerald-950/60 border border-emerald-800/50 text-emerald-400">
                        Watched
                      </span>
                    {/if}
                  </div>

                  <RatingInput
                    mediaId={season.media_id}
                    seasonNumber={season.season_number}
                    episodeNumber={ep.episode_number}
                    rating={epRatings[ep.episode_number] ?? null}
                    label="Score"
                    on:change={() => season && loadTracking(season.media_id)}
                  />
                </div>
              </div>
            </div>
          {/each}
        </div>
      {:else}
        <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-xs text-neutral-500">
          No episode details available for this season.
        </div>
      {/if}
    </div>
  </article>
{/if}
