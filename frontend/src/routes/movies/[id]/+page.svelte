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
  import MediaBentoMeta from '$lib/components/tracking/MediaBentoMeta.svelte';
  import CastStrip from '$lib/components/tracking/CastStrip.svelte';
  import SimilarMediaGrid from '$lib/components/tracking/SimilarMediaGrid.svelte';
  import WhereToWatch from '$lib/components/tracking/WhereToWatch.svelte';
  import LoadingCard from '$lib/components/ui/LoadingCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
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

  $: if ($page.params.id) load($page.params.id);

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

  $: roiRatio =
    movie?.budget && movie.budget > 0 && movie?.revenue && movie.revenue > 0
      ? movie.revenue / movie.budget
      : null;
  $: roiBarPercent = roiRatio != null ? Math.min(100, Math.round((roiRatio / 4) * 100)) : 0;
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
      tagline={movie.tagline}
      overview={movie.overview}
      genres={movie.genres ?? []}
      directorsOrCreators={movie.directors ?? []}
      directorsOrCreatorsLabel="Directed by:"
      blurOverview={$hideSpoilers && watchCount === 0}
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
              <span class="meta-chip !border-accent-400/35 !bg-accent-500/15 !text-accent-200">
                <Icon name="sparkles" className="w-3.5 h-3.5" />
                <span>Post-Credits Scene</span>
              </span>
            {/if}
          </div>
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

    <WhereToWatch kind="movie" tmdbId={movie.tmdb_id} />

    <!-- 3-Column Bento Metadata Row -->
    <MediaBentoMeta
      title={movie.title}
      trailerUrl={movie.trailer_url}
      languages={movie.spoken_languages ??
        (movie.original_language ? [movie.original_language.toUpperCase()] : [])}
      factsTitle="Box Office"
      facts={[
        { label: 'Budget', value: formatUsdCurrency(movie.budget) ?? 'Unreported' },
        {
          label: 'Revenue',
          value: formatUsdCurrency(movie.revenue) ?? 'Unreported',
          tone: movie.revenue ? 'text-emerald-400' : 'text-slate-400'
        }
      ]}
      production={[
        { label: 'Companies', items: (movie.production_companies ?? []).map((c) => c.name) },
        { label: 'Countries', items: movie.production_countries ?? [] }
      ]}
    >
      <svelte:fragment slot="facts-extra">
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
    </MediaBentoMeta>

    <!-- Collection / Franchise Section (if part of a collection) -->
    {#if movie.collection && movie.collection.parts && movie.collection.parts.length > 0}
      <div class="glass-card flat-section p-6 space-y-5">
        <div class="flex items-center justify-between">
          <div>
            <span class="bento-label !text-accent-300">Part of the Franchise</span>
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

        <div class="media-grid-compact pt-2">
          {#each movie.collection.parts as part (part.tmdb_id)}
            {@const isCurrent = part.tmdb_id === movie.tmdb_id}
            <a
              href="/movies/{part.tmdb_id}"
              aria-current={isCurrent ? 'page' : undefined}
              class="glass-card-interactive !rounded-[6px] overflow-hidden flex flex-col group {isCurrent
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
                  <div class="w-full h-full flex items-center justify-center text-[10px] text-slate-600">
                    No Poster
                  </div>
                {/if}
                {#if isCurrent}
                  <span class="hidden md:inline absolute top-2 left-2 px-2 py-0.5 rounded-[4px] bg-accent-600 border border-white/25 text-white font-bold text-[9px] uppercase">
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
          {/each}
        </div>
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

    <!-- Cast Section -->
    <CastStrip cast={movie.cast ?? []} />

    <!-- More Like This Section -->
    <SimilarMediaGrid items={movie.similar ?? []} kind="movie" />
  </article>
{/if}
