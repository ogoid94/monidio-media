<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type ShowDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import StatusPicker from '$lib/components/tracking/StatusPicker.svelte';
  import FollowToggle from '$lib/components/tracking/FollowToggle.svelte';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import NotesEditor from '$lib/components/tracking/NotesEditor.svelte';
  import ListPicker from '$lib/components/tracking/ListPicker.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import MediaDetailHero from '$lib/components/tracking/MediaDetailHero.svelte';
  import ExternalRatingsRow from '$lib/components/tracking/ExternalRatingsRow.svelte';
  import MediaBentoMeta from '$lib/components/tracking/MediaBentoMeta.svelte';
  import CastStrip from '$lib/components/tracking/CastStrip.svelte';
  import SimilarMediaGrid from '$lib/components/tracking/SimilarMediaGrid.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';
  import { tmdbImageUrl } from '$lib/utils/media';

  let show: ShowDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let resolvingImdb = false;
  let error: string | null = null;
  let markingShow = false;
  let unwatchingShow = false;
  type TvTab = 'details' | 'cast' | 'similar';
  let activeTab: TvTab = 'details';

  $: todayStr = new Date().toISOString().slice(0, 10);
  $: isUnreleased = (!show?.first_air_date || show.first_air_date > todayStr) && (totalEpisodes ?? 0) === 0;

  $: rawId = $page.params.id;
  $: if (rawId) {
    activeTab = 'details';
    if (rawId.startsWith('tt')) {
      resolveImdbAndLoad(rawId);
    } else {
      const num = Number(rawId);
      if (!isNaN(num) && num > 0) {
        loadShow(num);
      } else {
        error = 'Invalid TV show identifier.';
        loading = false;
      }
    }
  }

  async function resolveImdbAndLoad(tconst: string) {
    loading = true;
    resolvingImdb = true;
    error = null;
    const { data } = await api.GET('/api/v1/imdb/posters', {
      params: {
        query: {
          tconst: [tconst],
          section: 'tv'
        }
      }
    });
    const resolved = data?.posters?.[tconst];
    if (resolved && resolved.tmdb_id) {
      goto(`/tv/${resolved.tmdb_id}`, { replaceState: true });
      await loadShow(resolved.tmdb_id);
    } else {
      error = `IMDb title ${tconst} could not be matched with a TMDB TV entry.`;
      loading = false;
    }
    resolvingImdb = false;
  }

  async function loadShow(id: number) {
    loading = true;
    error = null;
    const { data, error: apiErr, response } = await api.GET('/api/v1/tv/{tmdb_id}', {
      params: { path: { tmdb_id: id } }
    });
    const redirectedAnilistId =
      response?.headers?.get('x-anilist-id') ||
      (data as any)?.anilist_id ||
      response?.url?.match(/\/anime\/(\d+)/)?.[1];
    if (redirectedAnilistId) {
      goto(`/anime/${redirectedAnilistId}`, { replaceState: true });
      return;
    }

    if (apiErr || !data) {
      error = 'TV show entry not found.';
      show = null;
      loading = false;
    } else {
      show = data;
      loading = false;
      syncMediaStatusInDiscoverState({
        mediaId: show.media_id,
        tmdbId: show.tmdb_id,
        imdbRating: show.imdb_rating,
        tmdbRating: show.tmdb_vote_average
      });
      await loadTracking(show.media_id);
      syncMediaStatusInDiscoverState({
        mediaId: show.media_id,
        tmdbId: show.tmdb_id,
        status: tracking?.library_entry?.status ?? null,
        imdbRating: show.imdb_rating,
        tmdbRating: show.tmdb_vote_average
      });
    }
  }

  async function loadTracking(mediaId: string) {
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: mediaId } }
    });
    if (data) {
      tracking = data;
    }
  }

  $: episodesWatched = tracking?.library_entry?.episodes_watched ?? 0;
  $: totalEpisodes = tracking?.library_entry?.total_episodes ?? show?.number_of_episodes ?? null;
  $: watchedCountsBySeason = (tracking?.watched_counts ?? []).reduce<Record<number, number>>((acc, c) => {
    if (c.season_number != null && c.episode_number != null && c.count > 0) {
      acc[c.season_number] = (acc[c.season_number] ?? 0) + 1;
    }
    return acc;
  }, {});

  async function markWholeShowWatched() {
    if (!show) return;
    markingShow = true;
    await api.POST('/api/v1/watch-events/pass', {
      body: { media_id: show.media_id }
    });
    await loadTracking(show.media_id);
    syncMediaStatusInDiscoverState({
      mediaId: show.media_id,
      tmdbId: show.tmdb_id,
      status: tracking?.library_entry?.status ?? null
    });
    markingShow = false;
  }

  async function unwatchWholeShow() {
    if (!show) return;
    unwatchingShow = true;
    await api.POST('/api/v1/watch-events/unwatch', {
      body: { media_id: show.media_id }
    });
    await loadTracking(show.media_id);
    syncMediaStatusInDiscoverState({
      mediaId: show.media_id,
      tmdbId: show.tmdb_id,
      status: tracking?.library_entry?.status ?? null
    });
    unwatchingShow = false;
  }
</script>

<svelte:head>
  <title>{show ? `${show.name} — Monidio Media` : 'TV Show Details — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <a
    href="/tv"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-slate-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back to TV Shows
  </a>
</div>

{#if loading}
  <div class="glass-card p-8 text-center text-sm text-slate-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-400 border-t-transparent rounded-full animate-spin"></div>
    <span>{resolvingImdb ? 'Resolving title from IMDb catalog...' : 'Loading TV show details...'}</span>
  </div>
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
            <span>·</span><span>{show.number_of_seasons} Seasons</span>
          {/if}
          {#if show.number_of_episodes}
            <span>·</span><span>{show.number_of_episodes} Episodes</span>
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
      <div slot="actions" class="relative z-30 p-2.5 glass-inset flex flex-wrap items-center gap-2.5">
        <StatusPicker
          mediaId={show.media_id}
          tmdbId={show.tmdb_id}
          status={tracking?.library_entry?.status ?? null}
          {isUnreleased}
          on:change={() => show && loadTracking(show.media_id)}
        />
        <FollowToggle
          mediaId={show.media_id}
          isFollowed={tracking?.library_entry?.is_followed ?? false}
          on:change={() => show && loadTracking(show.media_id)}
        />
        <ListPicker
          mediaId={show.media_id}
          listIds={tracking?.list_ids ?? []}
          isFavourite={tracking?.is_favourite ?? false}
          on:change={() => show && loadTracking(show.media_id)}
        />
        {#if !isUnreleased}
          <div class="flex items-center gap-2 w-full sm:w-auto sm:ml-auto">
            <button
              type="button"
              disabled={markingShow}
              on:click={markWholeShowWatched}
              class="flex-1 sm:flex-initial {episodesWatched > 0 && totalEpisodes != null && episodesWatched >= totalEpisodes
                ? 'glass-control'
                : 'btn-primary-action'}"
            >
              {markingShow
                ? '...'
                : episodesWatched > 0 && totalEpisodes != null && episodesWatched >= totalEpisodes
                  ? '+ Rewatch All'
                  : 'Mark All Watched'}
            </button>
            {#if episodesWatched > 0}
              <button
                type="button"
                disabled={unwatchingShow}
                on:click={unwatchWholeShow}
                class="glass-control !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
                title="Remove all watches for this series"
              >
                {unwatchingShow ? '...' : 'Unwatch All'}
              </button>
            {/if}
          </div>
        {/if}
      </div>

      <!-- Up Next Episode Banner -->
      {#if tracking?.library_entry?.next_episode}
        {@const nextEp = tracking.library_entry.next_episode}
        <div class="glass-inset p-3.5 !border-indigo-400/35 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
          <div class="text-xs text-slate-200">
            <span class="font-semibold text-indigo-300">Next Up:</span>
            <span class="font-mono font-bold text-white ml-1">
              S{nextEp.season_number ?? 1}E{nextEp.episode_number}
            </span>
            <span class="font-mono text-slate-400 ml-2">
              ({episodesWatched} / {totalEpisodes ?? '—'} watched)
            </span>
          </div>
          <button
            type="button"
            on:click={async () => {
              if (!show) return;
              await api.POST('/api/v1/watch-events', {
                body: {
                  media_id: show.media_id,
                  season_number: nextEp.season_number ?? 1,
                  episode_number: nextEp.episode_number
                }
              });
              await loadTracking(show.media_id);
              syncMediaStatusInDiscoverState({
                mediaId: show.media_id,
                tmdbId: show.tmdb_id,
                status: tracking?.library_entry?.status ?? null
              });
            }}
            class="btn-primary-action !h-8"
          >
            Mark S{nextEp.season_number ?? 1}E{nextEp.episode_number} Watched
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
              on:change={() => show && loadTracking(show.media_id)}
            />

            <a
              href={show.tmdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="glass-control hover:!border-cyan-400/50"
            >
              <Icon name="tmdb" className="w-11 h-5 shrink-0" />
              <span class="font-bold text-white">
                {show.tmdb_vote_average != null ? `${show.tmdb_vote_average.toFixed(1)} / 10` : 'N/A'}
              </span>
              {#if show.tmdb_vote_count != null}
                <span class="text-slate-400 text-[11px]">({show.tmdb_vote_count.toLocaleString()})</span>
              {/if}
            </a>

            {#if show.imdb_url}
              <a
                href={show.imdb_url}
                target="_blank"
                rel="noopener noreferrer"
                class="glass-control hover:!border-amber-400/50"
              >
                <Icon name="imdb" className="w-11 h-5 shrink-0" />
                <span class="font-bold text-white">
                  {show.imdb_rating != null ? `${show.imdb_rating.toFixed(1)} / 10` : 'N/A'}
                </span>
                {#if show.imdb_votes != null}
                  <span class="text-slate-400 text-[11px]">({show.imdb_votes.toLocaleString()})</span>
                {/if}
              </a>
            {/if}

            <ExternalRatingsRow ratings={show.external_ratings ?? []} />
          </div>
        {/if}
      </svelte:fragment>
    </MediaDetailHero>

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

    <!-- Editorial Underline Tabs for Secondary Details -->
    <div class="flex items-center gap-6 border-b border-white/10 pt-2 overflow-x-auto" role="tablist">
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === 'details'}
        on:click={() => (activeTab = 'details')}
        class="pb-2.5 text-sm font-semibold border-b-2 transition-colors whitespace-nowrap -mb-px {activeTab === 'details'
          ? 'border-indigo-400 text-white'
          : 'border-transparent text-slate-400 hover:text-slate-200'}"
      >
        Details & Notes
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === 'cast'}
        on:click={() => (activeTab = 'cast')}
        class="pb-2.5 text-sm font-semibold border-b-2 transition-colors whitespace-nowrap -mb-px {activeTab === 'cast'
          ? 'border-indigo-400 text-white'
          : 'border-transparent text-slate-400 hover:text-slate-200'}"
      >
        Cast {#if show.cast && show.cast.length > 0}<span class="text-xs text-slate-500 ml-1">({show.cast.length})</span>{/if}
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === 'similar'}
        on:click={() => (activeTab = 'similar')}
        class="pb-2.5 text-sm font-semibold border-b-2 transition-colors whitespace-nowrap -mb-px {activeTab === 'similar'
          ? 'border-indigo-400 text-white'
          : 'border-transparent text-slate-400 hover:text-slate-200'}"
      >
        More Like This {#if show.similar && show.similar.length > 0}<span class="text-xs text-slate-500 ml-1">({show.similar.length})</span>{/if}
      </button>
    </div>

    {#if activeTab === 'details'}
      <!-- 3-Column Bento Metadata Row -->
      <MediaBentoMeta
        title={show.name}
        trailerUrl={show.trailer_url}
        languages={show.spoken_languages ?? (show.origin_country ?? [])}
      >
        <!-- Card 1: Broadcast & Format -->
        <svelte:fragment slot="card-1">
          <h2 class="bento-label mb-3.5">Broadcast & Format</h2>
          <div class="space-y-1.5">
            {#if show.status}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Status</span>
                <span class="font-semibold text-slate-200">{show.status}</span>
              </div>
            {/if}
            {#if show.type}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Type</span>
                <span class="font-semibold text-slate-200">{show.type}</span>
              </div>
            {/if}
            {#if show.number_of_seasons != null}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Seasons</span>
                <span class="font-semibold text-slate-200">{show.number_of_seasons}</span>
              </div>
            {/if}
            {#if show.number_of_episodes != null}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Episodes</span>
                <span class="font-semibold text-slate-200">{show.number_of_episodes}</span>
              </div>
            {/if}
            {#if show.episode_run_time && show.episode_run_time.length > 0}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Runtime</span>
                <span class="font-semibold text-slate-200">{show.episode_run_time[0]} min</span>
              </div>
            {/if}
            {#if show.first_air_date}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">First Aired</span>
                <span class="font-semibold text-slate-200">{show.first_air_date}</span>
              </div>
            {/if}
          </div>
        </svelte:fragment>

        <!-- Card 2: Production -->
        <svelte:fragment slot="card-2">
          <h2 class="bento-label mb-3.5">Production</h2>
          <div class="space-y-3 text-xs">
            {#if show.networks && show.networks.length > 0}
              <div>
                <span class="text-slate-400 block mb-1.5">Networks</span>
                <div class="flex flex-wrap gap-1.5">
                  {#each show.networks as net (net)}
                    <span class="meta-chip">{net}</span>
                  {/each}
                </div>
              </div>
            {/if}
            {#if show.production_companies && show.production_companies.length > 0}
              <div>
                <span class="text-slate-400 block mb-1.5">Companies</span>
                <div class="flex flex-wrap gap-1.5">
                  {#each show.production_companies as comp (comp.name)}
                    <span class="meta-chip">{comp.name}</span>
                  {/each}
                </div>
              </div>
            {/if}
            {#if show.production_countries && show.production_countries.length > 0}
              <div>
                <span class="text-slate-400 block mb-1.5">Countries</span>
                <div class="flex flex-wrap gap-1.5">
                  {#each show.production_countries as country (country)}
                    <span class="meta-chip">{country}</span>
                  {/each}
                </div>
              </div>
            {/if}
            {#if (!show.networks || show.networks.length === 0) && (!show.production_companies || show.production_companies.length === 0) && (!show.production_countries || show.production_countries.length === 0)}
              <p class="text-slate-500">No network or studio metadata reported.</p>
            {/if}
          </div>
        </svelte:fragment>
      </MediaBentoMeta>

      <!-- Personal Notes Editor -->
      <div class="glass-card p-6">
        <NotesEditor
          mediaId={show.media_id}
          notes={tracking?.library_entry?.notes ?? null}
          on:saved={() => show && loadTracking(show.media_id)}
        />
      </div>
    {:else if activeTab === 'cast'}
      {#if show.cast && show.cast.length > 0}
        <CastStrip cast={show.cast} />
      {:else}
        <div class="glass-card p-8 text-center text-sm text-slate-400">
          No cast information available for this series.
        </div>
      {/if}
    {:else if activeTab === 'similar'}
      {#if show.similar && show.similar.length > 0}
        <SimilarMediaGrid items={show.similar} kind="tv" />
      {:else}
        <div class="glass-card p-8 text-center text-sm text-slate-400">
          No similar series found yet.
        </div>
      {/if}
    {/if}
  </article>
{/if}
