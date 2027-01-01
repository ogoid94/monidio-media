<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type MovieDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import NotesEditor from '$lib/components/tracking/NotesEditor.svelte';
  import CommunityRating from '$lib/components/tracking/CommunityRating.svelte';
  import TrackingBar from '$lib/components/tracking/TrackingBar.svelte';
  import MediaDetailHero from '$lib/components/tracking/MediaDetailHero.svelte';
  import ExternalRatingsRow from '$lib/components/tracking/ExternalRatingsRow.svelte';
  import FactTiles from '$lib/components/tracking/FactTiles.svelte';
  import CastStrip from '$lib/components/tracking/CastStrip.svelte';
  import SimilarMediaGrid from '$lib/components/tracking/SimilarMediaGrid.svelte';
  import LoadingCard from '$lib/components/ui/LoadingCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import FirstRowGrid from '$lib/components/ui/FirstRowGrid.svelte';
  import BackLink from '$lib/components/ui/BackLink.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';
  import { hideSpoilers } from '$lib/stores/preferences';
  import { formatIsoDateLong, formatUsdCurrency, todayIso } from '$lib/utils/dates';
  import { errorDetail } from '$lib/utils/action';
  import { resolveTitleId } from '$lib/utils/titleLookup';
  import { tmdbImageUrl } from '$lib/utils/media';

  let movie: MovieDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let error: string | null = null;

  const todayStr = todayIso();
  $: isUnreleased = !movie?.release_date || movie.release_date > todayStr;

  // Through a variable, so that only another title loads: closing a menu on phones also updates $page
  $: rawTitleId = $page.params.id;
  $: if (rawTitleId) load(rawTitleId);

  async function load(rawId: string) {
    loading = true;
    error = null;
    tracking = null;
    const found = await resolveTitleId(rawId, 'movie');
    if (rawId !== $page.params.id) return; // another title was opened meanwhile
    if ('error' in found) {
      error = found.error;
      loading = false;
      return;
    }
    if (String(found.tmdbId) !== rawId) {
      await goto(`/movies/${found.tmdbId}`, { replaceState: true });
      return;
    }

    const { data, error: failure } = await api.GET('/api/v1/movies/{tmdb_id}', {
      params: { path: { tmdb_id: found.tmdbId } }
    });
    if (rawId !== $page.params.id) return;
    movie = data ?? null;
    if (!movie) error = errorDetail(failure) ?? 'Movie entry not found.';
    loading = false;
    await loadTracking();
  }

  async function loadTracking() {
    if (!movie) return;
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: movie.media_id } }
    });
    if (data?.media_id !== movie?.media_id) return;
    if (data) tracking = data;
    syncMediaStatusInDiscoverState({
      mediaId: movie.media_id,
      tmdbId: movie.tmdb_id,
      status: tracking?.library_entry?.status ?? null,
      imdbRating: movie.imdb_rating,
      tmdbRating: movie.tmdb_vote_average
    });
  }

  $: watchCount = (tracking?.watched_counts ?? []).reduce(
    (sum, c) => (c.season_number == null && c.episode_number == null ? sum + c.count : sum),
    0
  );

  $: creditScenes =
    movie?.has_during_credits && movie.has_after_credits
      ? 'Scenes during and after the credits'
      : movie?.has_during_credits
        ? 'Scene during the credits'
        : movie?.has_after_credits
          ? 'Scene after the credits'
          : null;

  $: roiRatio =
    movie?.budget && movie.budget > 0 && movie?.revenue && movie.revenue > 0
      ? movie.revenue / movie.budget
      : null;
</script>

<svelte:head>
  <title>{movie ? `${movie.title} - Monidio Media` : 'Movie Details - Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <BackLink fallback="/movies" />
</div>

{#if loading}
  <LoadingCard message="Loading movie details..." />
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
      overview={movie.overview}
      genres={movie.genres ?? []}
      directorsOrCreators={movie.directors ?? []}
      directorsOrCreatorsLabel="Directed by:"
      blurOverview={$hideSpoilers && watchCount === 0}
    >
      <svelte:fragment slot="meta-top">
        <p class="text-xs text-slate-400 mt-2">
          {[
            movie.release_date ? formatIsoDateLong(movie.release_date) : movie.release_year,
            movie.runtime ? `${movie.runtime} min` : null,
            movie.original_language?.toUpperCase()
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
      </svelte:fragment>

      <svelte:fragment slot="meta-bottom">
        {#if creditScenes}
          <p class="mt-1.5 flex items-start gap-1.5 text-xs font-medium text-amber-400">
            <Icon name="film" className="w-4 h-4 shrink-0" />
            <span>{creditScenes}</span>
          </p>
        {/if}
      </svelte:fragment>

      <!-- Inset Tracker Control Bar -->
      <TrackingBar
        slot="actions"
        mediaId={movie.media_id}
        tmdbId={movie.tmdb_id}
        {tracking}
        {isUnreleased}
        kind="movie"
        single
        {watchCount}
        on:change={loadTracking}
      />

      <!-- Community Ratings Consensus + User Score Row -->
      <svelte:fragment slot="ratings">
        {#if isUnreleased}
          <div class="relative z-20 score-row">
            <span class="meta-chip">Unreleased</span>
          </div>
        {:else}
          <div class="relative z-20 score-row">
            <RatingInput
              mediaId={movie.media_id}
              rating={tracking?.title_rating ?? null}
              label="Your Score"
              on:change={loadTracking}
            />

            <CommunityRating
              provider="tmdb"
              url={movie.tmdb_url}
              score={movie.tmdb_vote_average}
              votes={movie.tmdb_vote_count}
            />
            <CommunityRating
              provider="imdb"
              url={movie.imdb_url}
              score={movie.imdb_rating}
              votes={movie.imdb_votes}
            />

            <ExternalRatingsRow ratings={movie.external_ratings ?? []} />
          </div>
        {/if}
      </svelte:fragment>
    </MediaDetailHero>

    <CastStrip cast={movie.cast ?? []} />

    <FactTiles
      title={movie.title}
      trailerUrl={movie.trailer_url}
      facts={[
        {
          label: 'Box office',
          value: formatUsdCurrency(movie.revenue),
          sub: roiRatio != null ? `${roiRatio.toFixed(1)}× its budget` : null,
          tone: roiRatio == null ? undefined : roiRatio >= 1 ? 'text-emerald-400' : 'text-amber-400'
        },
        { label: 'Budget', value: formatUsdCurrency(movie.budget) },
        {
          label: 'Made by',
          value: (movie.production_companies ?? []).map((c) => c.name).join(', '),
          sub: (movie.production_countries ?? []).join(', ')
        },
        {
          label: 'Languages',
          value: (movie.spoken_languages ?? []).join(', ') || movie.original_language?.toUpperCase()
        }
      ]}
    />

    <!-- Collection / Franchise Section (if part of a collection) -->
    {#if movie.collection && movie.collection.parts && movie.collection.parts.length > 0}
      <div class="glass-card flat-section p-6 space-y-5">
        {#key movie.tmdb_id}
          <FirstRowGrid
            items={movie.collection.parts}
            key={(part) => part.tmdb_id}
            count="{movie.collection.parts.length} movies"
            label="All movies of {movie.collection.name}"
            let:item={part}
          >
            <div slot="title">
              <span class="bento-label !text-accent-300">Part of the Franchise</span>
              <h2 class="text-xl font-bold text-white mt-0.5">{movie.collection.name}</h2>
            </div>
            <svelte:fragment slot="intro">
              {#if movie.collection.overview}
                <p class="text-xs text-slate-400 leading-relaxed max-w-3xl">
                  {movie.collection.overview}
                </p>
              {/if}
            </svelte:fragment>
            {@const isCurrent = part.tmdb_id === movie.tmdb_id}
            <a
              href="/movies/{part.tmdb_id}"
              aria-current={isCurrent ? 'page' : undefined}
              class="glass-card-interactive  overflow-hidden flex flex-col group {isCurrent
                ? '!border-accent-400/60 ring-1 ring-accent-500/40'
                : 'hover:-translate-y-1'}"
            >
              <div class="aspect-[2/3] bg-[#181213] relative overflow-hidden">
                {#if tmdbImageUrl(part.poster_path, 'w300')}
                  <img
                    src={tmdbImageUrl(part.poster_path, 'w300')}
                    alt={part.title}
                    class="w-full h-full object-cover group-hover:scale-[1.04] transition-transform duration-500"
                  />
                {:else}
                  <div class="w-full h-full flex items-center justify-center text-[10px] text-slate-400">
                    No Poster
                  </div>
                {/if}
                {#if isCurrent}
                  <span class="hidden md:inline absolute top-2 left-2 px-2 py-0.5 squircle-sm bg-accent-600 border border-white/25 text-white font-bold text-[9px] uppercase">
                    Current
                  </span>
                {/if}
              </div>
              <div class="p-2 md:p-2.5 flex-1 flex flex-col justify-between">
                <p class="text-xs font-semibold text-slate-100 line-clamp-2 md:line-clamp-1 group-hover:text-accent-300">
                  {part.title}
                </p>
                <div class="flex items-center justify-between text-[10px] text-slate-400 mt-1 pt-1.5 border-t border-white/[0.07] max-md:flex-wrap">
                  <span>{part.release_year ?? 'TBA'}</span>
                  <div class="flex items-center gap-2">
                    {#if part.tmdb_vote_average != null}
                      <span class="flex items-center gap-1 text-cyan-300 font-semibold" title="TMDB Rating">
                        <Icon name="tmdb" className="w-[17px] h-3 shrink-0" />
                        <span>{part.tmdb_vote_average.toFixed(1)}</span>
                      </span>
                    {/if}
                    {#if part.imdb_rating != null}
                      <span class="flex items-center gap-1 text-amber-400 font-semibold" title="IMDb Rating">
                        <Icon name="imdb" className="w-6 h-3 shrink-0" />
                        <span>{part.imdb_rating.toFixed(1)}</span>
                      </span>
                    {/if}
                  </div>
                </div>
              </div>
            </a>
          </FirstRowGrid>
        {/key}
      </div>
    {/if}

    <!-- Personal Notes Editor -->
    <div class="glass-card flat-section p-6">
      <NotesEditor
        mediaId={movie.media_id}
        notes={tracking?.library_entry?.notes ?? null}
        on:saved={loadTracking}
      />
    </div>

    <!-- More Like This Section -->
    <SimilarMediaGrid items={movie.similar ?? []} kind="movie" />
  </article>
{/if}
