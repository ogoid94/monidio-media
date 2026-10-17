<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type MovieDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import StatusPicker from '$lib/components/tracking/StatusPicker.svelte';
  import FollowToggle from '$lib/components/tracking/FollowToggle.svelte';
  import FavouriteButton from '$lib/components/tracking/FavouriteButton.svelte';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import NotesEditor from '$lib/components/tracking/NotesEditor.svelte';
  import ListPicker from '$lib/components/tracking/ListPicker.svelte';

  let movie: MovieDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let resolvingImdb = false;
  let error: string | null = null;
  let loggingWatch = false;

  $: rawId = $page.params.id;
  $: if (rawId) {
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
    } else if (resolved?.is_anime) {
      error = `IMDb title ${tconst} is an anime and tracked in the Anime catalog.`;
      loading = false;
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
    } else {
      movie = data;
      await loadTracking(movie.media_id);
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

  async function logMovieWatch() {
    if (!movie) return;
    loggingWatch = true;
    await api.POST('/api/v1/watch-events', {
      body: { media_id: movie.media_id }
    });
    await loadTracking(movie.media_id);
    loggingWatch = false;
  }
</script>

<svelte:head>
  <title>{movie ? `${movie.title} — Monidio Media` : 'Movie Details — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <a
    href="/movies"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-neutral-400 hover:text-neutral-200 transition-colors"
  >
    <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7" />
    </svg>
    Back to Movies
  </a>
</div>

{#if loading}
  <div class="p-8 rounded-2xl bg-neutral-900/90 border border-neutral-800 text-center text-sm text-neutral-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin"></div>
    <span>{resolvingImdb ? 'Resolving title from IMDb catalog...' : 'Loading movie details...'}</span>
  </div>
{:else if error || !movie}
  <div class="p-8 rounded-xl bg-rose-950/20 border border-rose-900/40 text-center text-sm text-rose-300">
    {error ?? 'Movie not found.'}
  </div>
{:else}
  <article class="space-y-8">
    <!-- Header Card -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 flex flex-col md:flex-row gap-6">
      {#if movie.poster_path}
        <img
          src="https://image.tmdb.org/t/p/w500{movie.poster_path}"
          alt={movie.title}
          class="w-44 md:w-56 rounded-xl object-cover self-center md:self-start border border-neutral-800 shadow-lg"
        />
      {:else}
        <div class="w-44 md:w-56 aspect-[2/3] rounded-xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 self-center md:self-start">
          No Poster
        </div>
      {/if}

      <div class="flex-1 space-y-4">
        <div>
          <h1 class="text-2xl md:text-3xl font-bold text-neutral-100">{movie.title}</h1>
          <p class="text-sm text-neutral-400 mt-1">
            {#if movie.release_year}{movie.release_year}{/if}
            {#if movie.runtime} · {movie.runtime} min{/if}
            {#if movie.original_language} · {movie.original_language.toUpperCase()}{/if}
          </p>
        </div>

        <!-- Tracking Controls -->
        <div class="p-4 rounded-xl bg-neutral-950 border border-neutral-800 flex flex-wrap items-center gap-4">
          <StatusPicker
            mediaId={movie.media_id}
            status={tracking?.library_entry?.status ?? null}
            on:change={() => movie && loadTracking(movie.media_id)}
          />
          <FollowToggle
            mediaId={movie.media_id}
            isFollowed={tracking?.library_entry?.is_followed ?? false}
            on:change={() => movie && loadTracking(movie.media_id)}
          />
          <FavouriteButton
            mediaId={movie.media_id}
            isFavourite={tracking?.is_favourite ?? false}
            on:change={() => movie && loadTracking(movie.media_id)}
          />
          <RatingInput
            mediaId={movie.media_id}
            rating={tracking?.title_rating ?? null}
            label="Score"
            on:change={() => movie && loadTracking(movie.media_id)}
          />
          <ListPicker
            mediaId={movie.media_id}
            listIds={tracking?.list_ids ?? []}
            on:change={() => movie && loadTracking(movie.media_id)}
          />
          <button
            type="button"
            disabled={loggingWatch}
            on:click={logMovieWatch}
            class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors disabled:opacity-50 {watchCount > 0
              ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200'
              : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
          >
            {loggingWatch ? '...' : watchCount > 0 ? `+ Rewatch (${watchCount}×)` : 'Mark Watched'}
          </button>
        </div>

        <!-- Community Ratings & External Links (T-13) -->
        <div class="flex flex-wrap gap-3">
          <a
            href={movie.tmdb_url}
            target="_blank"
            rel="noopener noreferrer"
            class="px-3.5 py-2 rounded-lg bg-neutral-950 border border-neutral-800 hover:border-emerald-500/50 text-xs flex items-center gap-2 transition-colors"
          >
            <span class="font-semibold text-emerald-400">TMDB</span>
            <span class="text-neutral-200">
              {movie.tmdb_vote_average != null ? `${movie.tmdb_vote_average.toFixed(1)} / 10` : 'N/A'}
            </span>
            {#if movie.tmdb_vote_count != null}
              <span class="text-neutral-400">({movie.tmdb_vote_count.toLocaleString()} votes)</span>
            {/if}
          </a>

          {#if movie.imdb_url}
            <a
              href={movie.imdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="px-3.5 py-2 rounded-lg bg-neutral-950 border border-neutral-800 hover:border-amber-500/50 text-xs flex items-center gap-2 transition-colors"
            >
              <span class="font-semibold text-amber-400">IMDb</span>
              <span class="text-neutral-200">
                {movie.imdb_rating != null ? `${movie.imdb_rating.toFixed(1)} / 10` : 'N/A'}
              </span>
              {#if movie.imdb_votes != null}
                <span class="text-neutral-400">({movie.imdb_votes.toLocaleString()} votes)</span>
              {/if}
            </a>
          {/if}
        </div>

        <!-- Genres & Details -->
        {#if movie.genres && movie.genres.length > 0}
          <div class="flex flex-wrap gap-1.5">
            {#each movie.genres as g}
              <span class="px-2.5 py-0.5 rounded-full bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 text-xs">
                {g}
              </span>
            {/each}
          </div>
        {/if}

        {#if movie.overview}
          <p class="text-sm text-neutral-300 leading-relaxed pt-2">
            {movie.overview}
          </p>
        {/if}

        {#if movie.directors && movie.directors.length > 0}
          <p class="text-xs text-neutral-400">
            <span class="font-semibold text-neutral-300">Directed by:</span> {movie.directors.map(d => d.name).join(', ')}
          </p>
        {/if}
      </div>
    </div>

    <!-- Personal Notes Editor -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800">
      <NotesEditor
        mediaId={movie.media_id}
        notes={tracking?.library_entry?.notes ?? null}
        on:saved={() => movie && loadTracking(movie.media_id)}
      />
    </div>

    <!-- Cast Section -->
    {#if movie.cast && movie.cast.length > 0}
      <div class="space-y-4">
        <h2 class="text-lg font-semibold text-neutral-100">Cast</h2>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-3">
          {#each movie.cast as c}
            <div class="p-3 rounded-xl bg-neutral-900 border border-neutral-800 flex flex-col items-center text-center gap-2">
              {#if c.profile_path}
                <img
                  src="https://image.tmdb.org/t/p/w185{c.profile_path}"
                  alt={c.name}
                  class="w-20 h-20 rounded-full object-cover border border-neutral-800"
                />
              {:else}
                <div class="w-20 h-20 rounded-full bg-neutral-800 flex items-center justify-center text-xs text-neutral-500">
                  No Pic
                </div>
              {/if}
              <div>
                <p class="text-xs font-semibold text-neutral-200 line-clamp-1">{c.name}</p>
                {#if c.character}
                  <p class="text-[11px] text-neutral-400 line-clamp-1">{c.character}</p>
                {/if}
              </div>
            </div>
          {/each}
        </div>
      </div>
    {/if}
  </article>
{/if}
