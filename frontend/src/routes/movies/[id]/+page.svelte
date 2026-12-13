<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type MovieDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import StatusPicker from '$lib/components/tracking/StatusPicker.svelte';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import NotesEditor from '$lib/components/tracking/NotesEditor.svelte';
  import ListPicker from '$lib/components/tracking/ListPicker.svelte';
  import MediaDetailHero from '$lib/components/tracking/MediaDetailHero.svelte';
  import ExternalRatingsRow from '$lib/components/tracking/ExternalRatingsRow.svelte';
  import MediaBentoMeta from '$lib/components/tracking/MediaBentoMeta.svelte';
  import CastStrip from '$lib/components/tracking/CastStrip.svelte';
  import SimilarMediaGrid from '$lib/components/tracking/SimilarMediaGrid.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';
  import { formatIsoDateLong, formatUsdCurrency } from '$lib/utils/dates';
  import { tmdbImageUrl } from '$lib/utils/media';

  let movie: MovieDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let resolvingImdb = false;
  let error: string | null = null;
  let loggingWatch = false;
  let unwatchingMovie = false;
  type MovieTab = 'overview' | 'cast' | 'similar';
  let activeTab: MovieTab = 'overview';

  $: todayStr = new Date().toISOString().slice(0, 10);
  $: isUnreleased = !movie?.release_date || movie.release_date > todayStr;

  $: rawId = $page.params.id;
  $: if (rawId) {
    activeTab = 'overview';
    if (rawId.startsWith('tt')) {
      resolveImdbAndLoad(rawId);
    } else {
      const num = Number(rawId);
      if (!isNaN(num) && num > 0) {
        loadMovie(num);
      } else {
        error = 'Invalid movie identifier.';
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
          section: 'movie'
        }
      }
    });
    const resolved = data?.posters?.[tconst];
    if (resolved && resolved.tmdb_id) {
      goto(`/movies/${resolved.tmdb_id}`, { replaceState: true });
      await loadMovie(resolved.tmdb_id);
    } else {
      error = `IMDb title ${tconst} could not be matched with a TMDB movie entry.`;
      loading = false;
    }
    resolvingImdb = false;
  }

  $: watchCount = (tracking?.watched_counts ?? []).reduce(
    (sum, c) => (c.season_number == null && c.episode_number == null ? sum + c.count : sum),
    0
  );

  async function loadMovie(id: number) {
    loading = true;
    error = null;
    const { data, error: apiErr } = await api.GET('/api/v1/movies/{tmdb_id}', {
      params: { path: { tmdb_id: id } }
    });
    if (apiErr || !data) {
      error = 'Movie entry not found.';
      movie = null;
      loading = false;
    } else {
      movie = data;
      loading = false;
      syncMediaStatusInDiscoverState({
        mediaId: movie.media_id,
        tmdbId: movie.tmdb_id,
        imdbRating: movie.imdb_rating,
        tmdbRating: movie.tmdb_vote_average
      });
      await loadTracking(movie.media_id);
      syncMediaStatusInDiscoverState({
        mediaId: movie.media_id,
        tmdbId: movie.tmdb_id,
        status: tracking?.library_entry?.status ?? null,
        imdbRating: movie.imdb_rating,
        tmdbRating: movie.tmdb_vote_average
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

  async function logMovieWatch() {
    if (!movie) return;
    loggingWatch = true;
    await api.POST('/api/v1/watch-events', {
      body: { media_id: movie.media_id }
    });
    await loadTracking(movie.media_id);
    syncMediaStatusInDiscoverState({
      mediaId: movie.media_id,
      tmdbId: movie.tmdb_id,
      status: tracking?.library_entry?.status ?? null
    });
    loggingWatch = false;
  }

  async function unwatchMovie() {
    if (!movie) return;
    unwatchingMovie = true;
    await api.POST('/api/v1/watch-events/unwatch', {
      body: { media_id: movie.media_id }
    });
    await loadTracking(movie.media_id);
    syncMediaStatusInDiscoverState({
      mediaId: movie.media_id,
      tmdbId: movie.tmdb_id,
      status: tracking?.library_entry?.status ?? null
    });
    unwatchingMovie = false;
  }

  $: roiRatio =
    movie?.budget && movie.budget > 0 && movie?.revenue && movie.revenue > 0
      ? movie.revenue / movie.budget
      : null;
  $: roiBarPercent = roiRatio != null ? Math.min(100, Math.round((roiRatio / 4) * 100)) : 0;
</script>

<svelte:head>
  <title>{movie ? `${movie.title} — Monidio Media` : 'Movie Details — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <a
    href="/movies"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-slate-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back to Movies
  </a>
</div>

{#if loading}
  <div class="glass-card p-8 text-center text-sm text-slate-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-400 border-t-transparent rounded-full animate-spin"></div>
    <span>{resolvingImdb ? 'Resolving title from IMDb catalog...' : 'Loading movie details...'}</span>
  </div>
{:else if error || !movie}
  <div class="glass-card p-8 border-rose-400/30 text-center space-y-4">
    <p class="text-sm text-rose-300">{error ?? 'Movie not found.'}</p>
    <div class="flex flex-wrap items-center justify-center gap-2.5">
      <a href="/movies" class="glass-control">Back to Movies</a>
      <a href="/search" class="btn-primary-action">Search Catalog</a>
    </div>
  </div>
{:else}
  <article class="space-y-7">
    <!-- Hero Card -->
    <MediaDetailHero
      title={movie.title}
      posterPath={movie.poster_path}
      backdropPath={movie.backdrop_path}
      status={movie.status}
      tagline={movie.tagline}
      overview={movie.overview}
      genres={movie.genres ?? []}
      directorsOrCreators={movie.directors ?? []}
      directorsOrCreatorsLabel="Directed by:"
    >
      <svelte:fragment slot="meta-top">
        <p class="text-xs text-slate-400 mt-2 flex items-center gap-2 flex-wrap">
          {#if movie.release_date}
            <span>Released {formatIsoDateLong(movie.release_date)}</span>
          {:else if movie.release_year}
            <span>{movie.release_year}</span>
          {/if}
          {#if movie.runtime}<span>·</span><span>{movie.runtime} min</span>{/if}
          {#if movie.original_language}<span>·</span><span>{movie.original_language.toUpperCase()}</span>{/if}
        </p>
      </svelte:fragment>

      <!-- Stinger / Post-Credits Badges -->
      <svelte:fragment slot="badges">
        {#if movie.has_during_credits || movie.has_after_credits}
          <div class="flex items-center gap-2 flex-wrap">
            {#if movie.has_during_credits}
              <span class="meta-chip !border-amber-400/35 !bg-amber-500/15 !text-amber-200">
                <Icon name="film" className="w-3.5 h-3.5" />
                <span>Mid-Credits Scene</span>
              </span>
            {/if}
            {#if movie.has_after_credits}
              <span class="meta-chip !border-indigo-400/35 !bg-indigo-500/15 !text-indigo-200">
                <Icon name="sparkles" className="w-3.5 h-3.5" />
                <span>Post-Credits Scene</span>
              </span>
            {/if}
          </div>
        {/if}
      </svelte:fragment>

      <!-- Inset Tracker Control Bar -->
      <div slot="actions" class="relative z-30 p-2.5 glass-inset flex flex-wrap items-center gap-2.5">
        <StatusPicker
          mediaId={movie.media_id}
          tmdbId={movie.tmdb_id}
          status={tracking?.library_entry?.status ?? null}
          {isUnreleased}
          on:change={() => movie && loadTracking(movie.media_id)}
        />
        <ListPicker
          mediaId={movie.media_id}
          listIds={tracking?.list_ids ?? []}
          isFavourite={tracking?.is_favourite ?? false}
          on:change={() => movie && loadTracking(movie.media_id)}
        />
        {#if !isUnreleased}
          <div class="flex items-center gap-2 w-full sm:w-auto sm:ml-auto">
            <button
              type="button"
              disabled={loggingWatch}
              on:click={logMovieWatch}
              class="flex-1 sm:flex-initial {watchCount > 0 ? 'glass-control' : 'btn-primary-action'}"
            >
              {loggingWatch ? '...' : watchCount > 0 ? `+ Rewatch (${watchCount}×)` : 'Mark Watched'}
            </button>
            {#if watchCount > 0}
              <button
                type="button"
                disabled={unwatchingMovie}
                on:click={unwatchMovie}
                class="glass-control !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
                title="Remove all watches for this movie"
              >
                {unwatchingMovie ? '...' : 'Unwatch'}
              </button>
            {/if}
          </div>
        {/if}
      </div>

      <!-- Community Ratings Consensus + User Score Row -->
      <svelte:fragment slot="ratings">
        {#if isUnreleased}
          <div class="relative z-20 flex flex-wrap gap-2.5 items-center">
            <span class="meta-chip">Unreleased</span>
          </div>
        {:else}
          <div class="relative z-20 flex flex-wrap gap-2.5 items-center">
            <RatingInput
              mediaId={movie.media_id}
              rating={tracking?.title_rating ?? null}
              label="Your Score"
              on:change={() => movie && loadTracking(movie.media_id)}
            />

            <a
              href={movie.tmdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="glass-control hover:!border-cyan-400/50"
            >
              <Icon name="tmdb" className="w-11 h-5 shrink-0" />
              <span class="font-bold text-white">
                {movie.tmdb_vote_average != null ? `${movie.tmdb_vote_average.toFixed(1)} / 10` : 'N/A'}
              </span>
              {#if movie.tmdb_vote_count != null}
                <span class="text-slate-400 text-[11px]">({movie.tmdb_vote_count.toLocaleString()})</span>
              {/if}
            </a>

            {#if movie.imdb_url}
              <a
                href={movie.imdb_url}
                target="_blank"
                rel="noopener noreferrer"
                class="glass-control hover:!border-amber-400/50"
              >
                <Icon name="imdb" className="w-11 h-5 shrink-0" />
                <span class="font-bold text-white">
                  {movie.imdb_rating != null ? `${movie.imdb_rating.toFixed(1)} / 10` : 'N/A'}
                </span>
                {#if movie.imdb_votes != null}
                  <span class="text-slate-400 text-[11px]">({movie.imdb_votes.toLocaleString()})</span>
                {/if}
              </a>
            {/if}

            <ExternalRatingsRow ratings={movie.external_ratings ?? []} />
          </div>
        {/if}
      </svelte:fragment>
    </MediaDetailHero>

    <!-- Editorial Underline Tabs -->
    <div class="flex items-center gap-6 border-b border-white/10 pt-2 overflow-x-auto" role="tablist">
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === 'overview'}
        on:click={() => (activeTab = 'overview')}
        class="pb-2.5 text-sm font-semibold border-b-2 transition-colors whitespace-nowrap -mb-px {activeTab === 'overview'
          ? 'border-indigo-400 text-white'
          : 'border-transparent text-slate-400 hover:text-slate-200'}"
      >
        Overview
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
        Cast {#if movie.cast && movie.cast.length > 0}<span class="text-xs text-slate-500 ml-1">({movie.cast.length})</span>{/if}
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
        More Like This {#if movie.similar && movie.similar.length > 0}<span class="text-xs text-slate-500 ml-1">({movie.similar.length})</span>{/if}
      </button>
    </div>

    {#if activeTab === 'overview'}
      <!-- 3-Column Bento Metadata Row -->
      <MediaBentoMeta
        title={movie.title}
        trailerUrl={movie.trailer_url}
        languages={movie.spoken_languages ?? (movie.original_language ? [movie.original_language.toUpperCase()] : [])}
      >
        <!-- Card 1: Box Office -->
        <svelte:fragment slot="card-1">
          <h2 class="bento-label mb-3.5">Box Office</h2>
          <div class="space-y-1.5">
            <div class="flex items-center justify-between text-xs py-1">
              <span class="text-slate-400">Budget</span>
              <span class="font-semibold text-slate-200">
                {formatUsdCurrency(movie.budget) ?? 'Unreported'}
              </span>
            </div>
            <div class="flex items-center justify-between text-xs py-1">
              <span class="text-slate-400">Revenue</span>
              <span class="font-semibold {movie.revenue && movie.revenue > 0 ? 'text-emerald-400' : 'text-slate-400'}">
                {formatUsdCurrency(movie.revenue) ?? 'Unreported'}
              </span>
            </div>
          </div>

          {#if roiRatio != null}
            <div class="pt-3 mt-2 border-t border-white/[0.07] space-y-2">
              <div class="flex items-center justify-between text-xs">
                <span class="text-slate-400">Theatrical Return</span>
                <span
                  class="px-2 py-0.5 rounded-[6px] text-[11px] font-bold {roiRatio >= 1
                    ? 'bg-emerald-500/15 border border-emerald-400/35 text-emerald-300'
                    : 'bg-amber-500/15 border border-amber-400/35 text-amber-300'}"
                >
                  {roiRatio.toFixed(2)}x ROI
                </span>
              </div>
              <div class="w-full h-1.5 rounded-full bg-white/[0.08] overflow-hidden">
                <div
                  class="h-full rounded-full {roiRatio >= 1
                    ? 'bg-gradient-to-r from-emerald-500 to-teal-400'
                    : 'bg-amber-400'}"
                  style="width: {roiBarPercent}%;"
                ></div>
              </div>
            </div>
          {/if}
        </svelte:fragment>

        <!-- Card 2: Production -->
        <svelte:fragment slot="card-2">
          <h2 class="bento-label mb-3.5">Production</h2>
          <div class="space-y-3 text-xs">
            {#if movie.production_companies && movie.production_companies.length > 0}
              <div>
                <span class="text-slate-400 block mb-1.5">Companies</span>
                <div class="flex flex-wrap gap-1.5">
                  {#each movie.production_companies as comp (comp.name)}
                    <span class="meta-chip">{comp.name}</span>
                  {/each}
                </div>
              </div>
            {/if}
            {#if movie.production_countries && movie.production_countries.length > 0}
              <div>
                <span class="text-slate-400 block mb-1.5">Countries</span>
                <div class="flex flex-wrap gap-1.5">
                  {#each movie.production_countries as country (country)}
                    <span class="meta-chip">{country}</span>
                  {/each}
                </div>
              </div>
            {/if}
            {#if (!movie.production_companies || movie.production_companies.length === 0) && (!movie.production_countries || movie.production_countries.length === 0)}
              <p class="text-slate-500">No studio or country metadata reported.</p>
            {/if}
          </div>
        </svelte:fragment>
      </MediaBentoMeta>

      <!-- Collection / Franchise Section (if part of a collection) -->
      {#if movie.collection && movie.collection.parts && movie.collection.parts.length > 0}
        <div class="glass-card p-6 space-y-5">
          <div class="flex items-center justify-between">
            <div>
              <span class="bento-label !text-indigo-300">Part of the Franchise</span>
              <h2 class="text-xl font-bold text-white mt-0.5">{movie.collection.name}</h2>
            </div>
            <span class="text-xs text-slate-400">
              {movie.collection.parts.length} movies
            </span>
          </div>

          {#if movie.collection.overview}
            <p class="text-xs text-slate-400 leading-relaxed max-w-3xl">
              {movie.collection.overview}
            </p>
          {/if}

          <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4 pt-2">
            {#each movie.collection.parts as part (part.tmdb_id)}
              {@const isCurrent = part.tmdb_id === movie.tmdb_id}
              <a
                href="/movies/{part.tmdb_id}"
                class="glass-card-interactive !rounded-[16px] overflow-hidden flex flex-col group {isCurrent
                  ? '!border-indigo-400/60 ring-1 ring-indigo-500/40'
                  : 'hover:-translate-y-1'}"
              >
                <div class="aspect-[2/3] bg-[#080a12] relative overflow-hidden">
                  {#if tmdbImageUrl(part.poster_path, 'w300')}
                    <img
                      src={tmdbImageUrl(part.poster_path, 'w300')}
                      alt={part.title}
                      class="w-full h-full object-cover group-hover:scale-[1.04] transition-transform duration-500"
                    />
                  {:else}
                    <div class="w-full h-full flex items-center justify-center text-[10px] text-slate-600">
                      No Poster
                    </div>
                  {/if}
                  {#if isCurrent}
                    <span class="absolute top-2 left-2 px-2 py-0.5 rounded-full bg-indigo-500/90 border border-white/25 text-white font-bold text-[9px] uppercase">
                      Current
                    </span>
                  {/if}
                </div>
                <div class="p-2.5 flex-1 flex flex-col justify-between">
                  <p class="text-xs font-semibold text-slate-100 line-clamp-1 group-hover:text-indigo-300">
                    {part.title}
                  </p>
                  <div class="flex items-center justify-between text-[10px] text-slate-400 mt-1 pt-1.5 border-t border-white/[0.07]">
                    <span>{part.release_year ?? 'TBA'}</span>
                    <div class="flex items-center gap-2">
                      {#if part.tmdb_vote_average != null}
                        <span class="flex items-center gap-1 text-cyan-300 font-semibold" title="TMDB Rating">
                          <Icon name="tmdb" className="w-5 h-3 shrink-0" />
                          <span>{part.tmdb_vote_average.toFixed(1)}</span>
                        </span>
                      {/if}
                      {#if part.imdb_rating != null}
                        <span class="flex items-center gap-1 text-amber-400 font-semibold" title="IMDb Rating">
                          <Icon name="imdb" className="w-5 h-3 shrink-0" />
                          <span>{part.imdb_rating.toFixed(1)}</span>
                        </span>
                      {/if}
                    </div>
                  </div>
                </div>
              </a>
            {/each}
          </div>
        </div>
      {/if}

      <!-- Personal Notes Editor -->
      <div class="glass-card p-6">
        <NotesEditor
          mediaId={movie.media_id}
          notes={tracking?.library_entry?.notes ?? null}
          on:saved={() => movie && loadTracking(movie.media_id)}
        />
      </div>
    {:else if activeTab === 'cast'}
      {#if movie.cast && movie.cast.length > 0}
        <CastStrip cast={movie.cast} />
      {:else}
        <div class="glass-card p-8 text-center text-sm text-slate-400">
          No cast information available for this movie.
        </div>
      {/if}
    {:else if activeTab === 'similar'}
      {#if movie.similar && movie.similar.length > 0}
        <SimilarMediaGrid items={movie.similar} kind="movie" />
      {:else}
        <div class="glass-card p-8 text-center text-sm text-slate-400">
          No similar titles found yet.
        </div>
      {/if}
    {/if}
  </article>
{/if}
