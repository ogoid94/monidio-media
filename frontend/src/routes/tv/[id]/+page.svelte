<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type ShowDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import NotesEditor from '$lib/components/tracking/NotesEditor.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import CommunityRating from '$lib/components/tracking/CommunityRating.svelte';
  import TrackingBar from '$lib/components/tracking/TrackingBar.svelte';
  import MediaDetailHero from '$lib/components/tracking/MediaDetailHero.svelte';
  import ExternalRatingsRow from '$lib/components/tracking/ExternalRatingsRow.svelte';
  import MediaBentoMeta from '$lib/components/tracking/MediaBentoMeta.svelte';
  import CastStrip from '$lib/components/tracking/CastStrip.svelte';
  import SimilarMediaGrid from '$lib/components/tracking/SimilarMediaGrid.svelte';
  import WhereToWatch from '$lib/components/tracking/WhereToWatch.svelte';
  import LoadingCard from '$lib/components/ui/LoadingCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import BackLink from '$lib/components/ui/BackLink.svelte';
  import { errorDetail, runAction } from '$lib/utils/action';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';
  import { formatIsoDateLong, todayIso } from '$lib/utils/dates';
  import { epCode } from '$lib/utils/episodes';
  import { redirectedAnimeId, resolveTitleId } from '$lib/utils/titleLookup';
  import { tmdbImageUrl } from '$lib/utils/media';

  let show: ShowDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let error: string | null = null;

  const todayStr = todayIso();
  $: isUnreleased = (!show?.first_air_date || show.first_air_date > todayStr) && (totalEpisodes ?? 0) === 0;

  $: if ($page.params.id) load($page.params.id);

  async function load(rawId: string) {
    loading = true;
    error = null;
    tracking = null;
    const found = await resolveTitleId(rawId, 'tv');
    if (rawId !== $page.params.id) return; // another title was opened meanwhile
    if ('error' in found) {
      error = found.error;
      loading = false;
      return;
    }
    if (String(found.tmdbId) !== rawId) {
      await goto(`/tv/${found.tmdbId}`, { replaceState: true });
      return;
    }

    const { data, error: failure, response } = await api.GET('/api/v1/tv/{tmdb_id}', {
      params: { path: { tmdb_id: found.tmdbId } }
    });
    if (rawId !== $page.params.id) return;
    const anilistId = redirectedAnimeId(response);
    if (anilistId) {
      goto(`/anime/${anilistId}`, { replaceState: true });
      return;
    }
    show = data ?? null;
    if (!show) error = errorDetail(failure) ?? 'TV show entry not found.';
    loading = false;
    await loadTracking();
  }

  async function loadTracking() {
    if (!show) return;
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: show.media_id } }
    });
    if (data?.media_id !== show?.media_id) return;
    if (data) tracking = data;
    syncMediaStatusInDiscoverState({
      mediaId: show.media_id,
      tmdbId: show.tmdb_id,
      status: tracking?.library_entry?.status ?? null,
      imdbRating: show.imdb_rating,
      tmdbRating: show.tmdb_vote_average
    });
  }

  $: episodesWatched = tracking?.library_entry?.episodes_watched ?? 0;
  $: totalEpisodes = tracking?.library_entry?.total_episodes ?? show?.number_of_episodes ?? null;
  $: watchedCountsBySeason = (tracking?.watched_counts ?? []).reduce<Record<number, number>>((acc, c) => {
    if (c.season_number != null && c.episode_number != null && c.count > 0) {
      acc[c.season_number] = (acc[c.season_number] ?? 0) + 1;
    }
    return acc;
  }, {});

  $: nextEpisode = tracking?.library_entry?.next_episode ?? null;
  $: finished = episodesWatched > 0 && totalEpisodes != null && episodesWatched >= totalEpisodes;
  $: isUpToDate =
    episodesWatched > 0 && totalEpisodes != null && !finished && !nextEpisode;

  async function markNextEpisode() {
    if (!show || !nextEpisode) return;
    await runAction(
      api.POST('/api/v1/watch-events', {
        body: {
          media_id: show.media_id,
          season_number: nextEpisode.season_number ?? 1,
          episode_number: nextEpisode.episode_number
        }
      }),
      'Could not mark the episode as watched'
    );
    await loadTracking();
  }
</script>

<svelte:head>
  <title>{show ? `${show.name} - Monidio Media` : 'TV Show Details - Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <BackLink fallback="/tv" />
</div>

{#if loading}
  <LoadingCard message="Loading TV show details..." />
{:else if error || !show}
  <div class="glass-card p-8 border-rose-400/30 text-center space-y-4">
    <p class="text-sm text-rose-300">{error ?? 'TV show not found.'}</p>
    <div class="flex flex-wrap items-center justify-center gap-2.5">
      <a href="/tv" class="glass-control">Back to TV Shows</a>
      <a href="/search" class="btn-primary-action">Search Catalog</a>
    </div>
  </div>
{:else}
  <article class="space-y-7">
    <!-- Hero Card -->
    <MediaDetailHero
      title={show.name}
      posterPath={show.poster_path}
      backdropPath={show.backdrop_path}
      status={show.status}
      type={show.type}
      tagline={show.tagline}
      overview={show.overview}
      genres={show.genres ?? []}
      directorsOrCreators={show.creators ?? []}
      directorsOrCreatorsLabel="Created by:"
    >
      <svelte:fragment slot="meta-top">
        <p class="text-xs text-slate-400 mt-2 flex items-center gap-2 flex-wrap">
          {#if show.first_air_date}
            <span>First aired {show.first_air_date.slice(0, 4)}</span>
          {:else if show.release_year}
            <span>{show.release_year}</span>
          {/if}
          {#if show.number_of_seasons}
            <span>·</span><span>{show.number_of_seasons} {show.number_of_seasons === 1 ? 'Season' : 'Seasons'}</span>
          {/if}
          {#if show.number_of_episodes}
            <span>·</span><span>{show.number_of_episodes} {show.number_of_episodes === 1 ? 'Episode' : 'Episodes'}</span>
          {/if}
          {#if show.networks && show.networks.length > 0}
            <span>·</span><span>{show.networks.join(', ')}</span>
          {/if}
        </p>
      </svelte:fragment>

      <!-- Overall Series Progress Bar -->
      <svelte:fragment slot="progress">
        {#if tracking?.library_entry && totalEpisodes}
          <div class="max-w-md glass-inset p-3.5">
            <ProgressBar
              current={episodesWatched}
              total={totalEpisodes}
              status={tracking.library_entry.status ?? 'watching'}
              showText={true}
            />
          </div>
        {/if}
      </svelte:fragment>

      <!-- Inset Tracker Control Bar -->
      <TrackingBar
        slot="actions"
        mediaId={show.media_id}
        tmdbId={show.tmdb_id}
        {tracking}
        {isUnreleased}
        kind="tv"
        canFollow
        watchCount={episodesWatched}
        {finished}
        canMark={!isUpToDate}
        on:change={loadTracking}
      />

      <!-- Up Next Episode Banner -->
      {#if nextEpisode}
        {@const code = epCode(nextEpisode.season_number ?? 1, nextEpisode.episode_number)}
        <div
          class="glass-inset p-3.5 !border-indigo-400/35 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3"
        >
          <div class="text-xs text-slate-200">
            <span class="font-semibold text-indigo-300">Next Up:</span>
            <span class="font-mono font-bold text-white ml-1">{code}</span>
            <span class="font-mono text-slate-400 ml-2">
              ({episodesWatched} / {totalEpisodes ?? '—'} watched)
            </span>
          </div>
          <button type="button" on:click={markNextEpisode} class="btn-primary-action !h-8">
            Mark {code} Watched
          </button>
        </div>
      {/if}

      <!-- Community Ratings Consensus + User Score Row -->
      <svelte:fragment slot="ratings">
        {#if isUnreleased}
          <div class="relative z-20 flex flex-wrap gap-2.5 items-center">
            <span class="meta-chip">Unreleased</span>
          </div>
        {:else}
          <div class="relative z-20 flex flex-wrap gap-2.5 items-center">
            <RatingInput
              mediaId={show.media_id}
              rating={tracking?.title_rating ?? null}
              label="Your Score"
              on:change={loadTracking}
            />

            <CommunityRating
              provider="tmdb"
              url={show.tmdb_url}
              score={show.tmdb_vote_average}
              votes={show.tmdb_vote_count}
            />
            <CommunityRating
              provider="imdb"
              url={show.imdb_url}
              score={show.imdb_rating}
              votes={show.imdb_votes}
            />

            <ExternalRatingsRow ratings={show.external_ratings ?? []} />
          </div>
        {/if}
      </svelte:fragment>
    </MediaDetailHero>

    <WhereToWatch kind="tv" tmdbId={show.tmdb_id} />

    <!-- 3-Column Bento Metadata Row -->
    <MediaBentoMeta
      title={show.name}
      trailerUrl={show.trailer_url}
      languages={show.spoken_languages ?? show.origin_country ?? []}
      factsTitle="Broadcast & Format"
      facts={[
        { label: 'Status', value: show.status },
        { label: 'Type', value: show.type },
        { label: 'Seasons', value: show.number_of_seasons },
        { label: 'Episodes', value: show.number_of_episodes },
        {
          label: 'Runtime',
          value: show.episode_run_time?.[0] ? `${show.episode_run_time[0]} min` : null
        },
        {
          label: 'First Aired',
          value: show.first_air_date ? formatIsoDateLong(show.first_air_date) : null
        }
      ]}
      production={[
        { label: 'Networks', items: show.networks ?? [] },
        { label: 'Companies', items: (show.production_companies ?? []).map((c) => c.name) },
        { label: 'Countries', items: show.production_countries ?? [] }
      ]}
    />

    <!-- Personal Notes Editor -->
    <div class="glass-card p-6">
      <NotesEditor
        mediaId={show.media_id}
        notes={tracking?.library_entry?.notes ?? null}
        on:saved={loadTracking}
      />
    </div>

    <!-- Seasons List (always visible on TV show page) -->
    {#if show.seasons && show.seasons.length > 0}
      <div class="space-y-4">
        <div class="flex items-center justify-between">
          <h2 class="text-lg font-semibold text-white">Seasons</h2>
          <span class="text-xs text-slate-400">
            {show.seasons.length} seasons
          </span>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {#each show.seasons as s (s.season_number)}
            {@const watchedInSeason = watchedCountsBySeason[s.season_number] ?? 0}
            {@const isCompleted = s.episode_count > 0 && watchedInSeason >= s.episode_count}
            <a
              href="/tv/{show.tmdb_id}/season/{s.season_number}"
              class="glass-card-interactive p-3.5 flex gap-4 group hover:-translate-y-1"
            >
              {#if s.poster_path || show.poster_path}
                <img
                  src={tmdbImageUrl(s.poster_path || show.poster_path, 'w300')}
                  alt={s.name}
                  class="w-20 sm:w-24 aspect-[2/3] rounded-[12px] object-cover border border-white/10 shrink-0 shadow-sm"
                  loading="lazy"
                />
              {:else}
                <div class="w-20 sm:w-24 aspect-[2/3] rounded-[12px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
                  No Poster
                </div>
              {/if}

              <div class="flex-1 flex flex-col justify-between min-w-0">
                <div class="space-y-1.5">
                  <div class="flex items-start justify-between gap-2">
                    <h3 class="text-sm font-bold text-slate-100 group-hover:text-indigo-300 transition-colors truncate">
                      {s.name}
                    </h3>
                    <span class="text-xs text-indigo-300 font-semibold shrink-0">View →</span>
                  </div>
                  <p class="text-[11px] text-slate-400">
                    {s.episode_count} episodes {s.air_date ? `· ${s.air_date.slice(0, 4)}` : ''}
                  </p>

                  <!-- Season Community Ratings -->
                  <div class="flex flex-wrap items-center gap-2 pt-1">
                    {#if s.tmdb_vote_average != null && s.tmdb_vote_average > 0}
                      <div class="meta-chip" title="TMDB Season Score">
                        <Icon name="tmdb" className="w-10 h-4 shrink-0" />
                        <span class="font-bold text-slate-100">{s.tmdb_vote_average.toFixed(1)}</span>
                      </div>
                    {/if}
                    {#if s.imdb_rating != null && s.imdb_rating > 0}
                      <div class="meta-chip" title="IMDb Average Episode Score">
                        <Icon name="imdb" className="w-10 h-4 shrink-0" />
                        <span class="font-bold text-slate-100">{s.imdb_rating.toFixed(1)}</span>
                      </div>
                    {/if}
                  </div>
                </div>

                {#if s.episode_count > 0 && watchedInSeason > 0}
                  <div class="pt-2 border-t border-white/[0.07]">
                    <ProgressBar
                      current={watchedInSeason}
                      total={s.episode_count}
                      status={isCompleted ? 'completed' : 'watching'}
                      showText={true}
                      compact={true}
                    />
                  </div>
                {/if}
              </div>
            </a>
          {/each}
        </div>
      </div>
    {/if}

    <!-- Cast Section with Portrait Cards -->
    <CastStrip cast={show.cast ?? []} />

    <!-- More Like This Section -->
    <SimilarMediaGrid items={show.similar ?? []} kind="tv" />
  </article>
{/if}
