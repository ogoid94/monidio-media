<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type SeasonDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import EpisodeScoreHeatmap from '$lib/components/tracking/EpisodeScoreHeatmap.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import MediaDetailHero from '$lib/components/tracking/MediaDetailHero.svelte';
  import EpisodeRowCard from '$lib/components/tracking/EpisodeRowCard.svelte';
  import LoadingCard from '$lib/components/ui/LoadingCard.svelte';
  import RedditLink from '$lib/components/tracking/RedditLink.svelte';
  import SeasonNav from '$lib/components/tracking/SeasonNav.svelte';
  import MarkSeasonButton from '$lib/components/tracking/MarkSeasonButton.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ConfirmButton from '$lib/components/ui/ConfirmButton.svelte';
  import BackLink from '$lib/components/ui/BackLink.svelte';
  import { errorDetail, runAction } from '$lib/utils/action';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';
  import { redirectedAnimeId } from '$lib/utils/titleLookup';
  import { offerEarlierEpisodes, scrollToEpisode } from '$lib/utils/episodes';
  import { formatShortDate, isAirDateReleased, getDaysUntilAirDate } from '$lib/utils/dates';

  let season: SeasonDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let showSeasons: Array<{ season_number: number; name: string }> = [];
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

  $: releasedEpisodes = (season?.episodes ?? []).filter((ep) =>
    isAirDateReleased(ep.air_date)
  );
  $: unwatchedReleased = releasedEpisodes.filter(
    (ep) => (watchedCounts[ep.episode_number] ?? 0) === 0
  );
  $: unwatchedReleasedCount = unwatchedReleased.length;
  $: nextEpisode = watchedEpisodeCount > 0 ? unwatchedReleased[0] : undefined;
  $: hasUnreleasedEpisodes =
    (season?.episodes?.length ?? 0) > releasedEpisodes.length;
  $: isAllWatched =
    Boolean(season?.episodes && season.episodes.length > 0) &&
    !hasUnreleasedEpisodes &&
    watchedEpisodeCount >= (season?.episodes?.length ?? 0);

  $: firstUnreleasedEpNum = (season?.episodes ?? []).find(
    (ep) => !isAirDateReleased(ep.air_date)
  )?.episode_number ?? null;

  async function loadSeason(id: number, sNum: number) {
    loading = true;
    error = null;
    const [seasonRes, showRes] = await Promise.all([
      api.GET('/api/v1/tv/{tmdb_id}/season/{season_number}', {
        params: {
          path: {
            tmdb_id: id,
            season_number: sNum
          }
        }
      }),
      api
        .GET('/api/v1/tv/{tmdb_id}', {
          params: { path: { tmdb_id: id } }
        })
        .catch(() => ({ data: null }))
    ]);

    // Another season was opened meanwhile
    const isStale = () => id !== tmdbId || sNum !== seasonNumber;
    if (isStale()) return;
    const { data, error: apiErr, response } = seasonRes;
    const anilistId = redirectedAnimeId(response);
    if (anilistId) {
      goto(`/anime/${anilistId}/season/${sNum}`, { replaceState: true });
      return;
    }

    if (showRes?.data?.seasons) {
      showSeasons = showRes.data.seasons.map((s) => ({
        season_number: s.season_number,
        name: s.name
      }));
    }

    if (apiErr || !data) {
      error = errorDetail(apiErr) ?? 'Season details not found.';
      season = null;
    } else {
      season = data;
      await loadTracking(season.media_id);
      if (isStale()) return;
    }
    loading = false;
  }

  async function loadTracking(mediaId: string) {
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: mediaId } }
    });
    if (data && data.media_id === season?.media_id) {
      tracking = data;
      syncMediaStatusInDiscoverState({
        mediaId,
        tmdbId,
        status: data.library_entry?.status ?? null
      });
    }
  }

  let unwatchingSeason = false;

  /** Marks the unwatched episodes, or logs a rewatch when there are none. */
  async function markEpisodes(
    toMark = unwatchedReleased.length > 0 ? unwatchedReleased : releasedEpisodes
  ) {
    if (!season?.media_id) return;
    markingSeason = true;
    try {
      if (toMark.length > 0) {
        await runAction(api.POST('/api/v1/watch-events/bulk', {
          body: {
            items: toMark.map((ep) => ({
              media_id: season!.media_id,
              season_number: season!.season_number,
              episode_number: ep.episode_number
            }))
          }
        }), 'Could not mark the season as watched');
      }
      await loadTracking(season.media_id);
    } finally {
      markingSeason = false;
    }
  }

  async function unwatchSeason() {
    if (!season?.episodes || !season.media_id) return;
    unwatchingSeason = true;
    try {
      await runAction(api.POST('/api/v1/watch-events/unwatch', {
        body: {
          media_id: season.media_id,
          season_number: season.season_number,
          episode_numbers: season.episodes.map((ep) => ep.episode_number)
        }
      }), 'Could not remove the watches');
      await loadTracking(season.media_id);
    } finally {
      unwatchingSeason = false;
    }
  }

  async function unwatchEpisode(epNum: number) {
    if (!season?.media_id) return;
    busyEps = { ...busyEps, [epNum]: true };
    try {
      await runAction(api.POST('/api/v1/watch-events/unwatch', {
        body: {
          media_id: season.media_id,
          season_number: season.season_number,
          episode_number: epNum
        }
      }), 'Could not remove the watches');
      await loadTracking(season.media_id);
    } finally {
      busyEps = { ...busyEps, [epNum]: false };
    }
  }

  async function logEpisodeWatch(epNum: number) {
    if (!season?.media_id) return;
    const earlier = unwatchedReleased.filter((ep) => ep.episode_number < epNum);
    busyEps = { ...busyEps, [epNum]: true };
    try {
      const ok = await runAction(api.POST('/api/v1/watch-events', {
        body: {
          media_id: season.media_id,
          season_number: season.season_number,
          episode_number: epNum
        }
      }), 'Could not mark the episode as watched');
      await loadTracking(season.media_id);
      if (ok) {
        offerEarlierEpisodes(earlier.length, () =>
          markEpisodes(earlier.filter((ep) => !watchedCounts[ep.episode_number]))
        );
      }
    } finally {
      busyEps = { ...busyEps, [epNum]: false };
    }
  }

</script>

<svelte:head>
  <title>{season ? `${season.show_name} - ${season.name} - Monidio Media` : 'Season Details - Monidio Media'}</title>
</svelte:head>

<div class="mb-4 flex flex-wrap items-center justify-between gap-3">
  <BackLink fallback="/tv/{tmdbId}" />

  {#if !loading}
    <SeasonNav seasons={showSeasons} current={seasonNumber} hrefFor={(n) => `/tv/${tmdbId}/season/${n}`} />
  {/if}
</div>

{#if loading}
  <LoadingCard message="Loading season episodes..." />
{:else if error || !season}
  <div class="glass-card p-8 border-rose-400/30 text-center text-sm text-rose-300">
    {error ?? 'Season not found.'}
  </div>
{:else}
  <article class="space-y-7">
    <!-- Season Hero Card -->
    <MediaDetailHero
      title={season.name || `Season ${season.season_number}`}
      posterPath={season.poster_path}
      backdropPath={season.backdrop_path}
      compactPoster={true}
      posterFallback={`S${season.season_number}`}
    >
      <svelte:fragment slot="breadcrumb">
        <a
          href="/tv/{season.tmdb_id}"
          class="bento-label !text-indigo-300 hover:!text-indigo-200 transition-colors"
        >
          ← {season.show_name}
        </a>
      </svelte:fragment>

      <svelte:fragment slot="meta-top">
        <p class="text-xs font-mono text-slate-400 mt-1">
          {#if season.air_date}Premiered {formatShortDate(season.air_date)} · {/if}
          {season.episodes?.length ?? 0} Episodes
        </p>
      </svelte:fragment>

      <svelte:fragment slot="progress">
        {#if season.episodes && season.episodes.length > 0}
          <div class="max-w-md glass-inset p-3">
            <ProgressBar
              current={watchedEpisodeCount}
              total={season.episodes.length}
              status={isAllWatched ? 'completed' : 'watching'}
              showText={true}
            />
          </div>
        {/if}
      </svelte:fragment>

      <svelte:fragment slot="actions">
        <div class="relative z-30 p-2.5 glass-inset flex flex-wrap items-center gap-2.5">
          <MarkSeasonButton
            total={season.episodes?.length ?? 0}
            released={releasedEpisodes.length}
            left={unwatchedReleasedCount}
            busy={markingSeason}
            on:click={() => markEpisodes()}
          />

          {#if watchedEpisodeCount > 0}
            <ConfirmButton
                label="Unwatch Season"
                confirmLabel="Remove season watches?"
                busy={unwatchingSeason}
                on:confirm={unwatchSeason}
              />
          {/if}

          <RatingInput
            mediaId={season.media_id}
            seasonNumber={season.season_number}
            rating={seasonRating}
            label="Season Rating"
            on:change={() => season && loadTracking(season.media_id)}
          />

          <RedditLink query={`${season.show_name} season ${season.season_number}`} className="sm:ml-auto" />
        </div>
      </svelte:fragment>
    </MediaDetailHero>

    <!-- Episode Score Heatmap -->
    {#if season.episodes && season.episodes.length > 0}
      <EpisodeScoreHeatmap
        episodes={season.episodes}
        on:select={(e) => scrollToEpisode(e.detail)}
      />
    {/if}

    <!-- Episodes Detailed List -->
    <div class="space-y-4">
      <div class="flex items-center justify-between gap-3">
        <div>
          <h2 class="text-lg font-semibold text-white">Episode Details</h2>
          <p class="text-xs text-slate-400">
            Ratings, overview, countdowns, and tracking status per episode
          </p>
        </div>
        {#if nextEpisode}
          <button
            type="button"
            on:click={() => nextEpisode && scrollToEpisode(nextEpisode.episode_number)}
            class="glass-control !h-8 shrink-0"
          >
            Go to E{nextEpisode.episode_number}
          </button>
        {/if}
      </div>

      {#if season.episodes && season.episodes.length > 0}
        <div class="space-y-3">
          {#each season.episodes as ep (ep.episode_number)}
            {@const count = watchedCounts[ep.episode_number] ?? 0}
            {@const isWatched = count > 0}
            {@const released = isAirDateReleased(ep.air_date)}
            {@const isFirstUnreleased = ep.episode_number === firstUnreleasedEpNum}
            {@const daysLeft = isFirstUnreleased ? getDaysUntilAirDate(ep.air_date) : null}

            <EpisodeRowCard
              episodeNumber={ep.episode_number}
              name={ep.name}
              stillPath={ep.still_path}
              airDate={ep.air_date}
              runtime={ep.runtime}
              overview={ep.overview}
              {isWatched}
              watchCount={count}
              isReleased={released}
              {isFirstUnreleased}
              {daysLeft}
              tmdbVoteAverage={ep.tmdb_vote_average}
              imdbRating={ep.imdb_rating}
              imdbVotes={ep.imdb_votes}
              busy={busyEps[ep.episode_number] ?? false}
              redditSearchQuery={`${season.show_name} season ${season.season_number} episode ${ep.episode_number}`}
              mediaId={season.media_id}
              seasonNumber={season.season_number}
              userRating={epRatings[ep.episode_number] ?? null}
              on:logWatch={() => logEpisodeWatch(ep.episode_number)}
              on:unwatch={() => unwatchEpisode(ep.episode_number)}
              on:ratingChange={() => season && loadTracking(season.media_id)}
            />
          {/each}
        </div>
      {:else}
        <div class="glass-card p-8 text-center text-xs text-slate-500">
          No episode details available for this season.
        </div>
      {/if}
    </div>
  </article>
{/if}
