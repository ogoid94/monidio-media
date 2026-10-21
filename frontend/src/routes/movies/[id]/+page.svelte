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
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';

  let movie: MovieDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let resolvingImdb = false;
  let error: string | null = null;
  let loggingWatch = false;
  let unwatchingMovie = false;

  $: todayStr = new Date().toISOString().slice(0, 10);
  $: isUnreleased = !movie?.release_date || movie.release_date > todayStr;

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

  function formatCurrency(amount: number | null | undefined): string | null {
    if (!amount || amount <= 0) return null;
    return `$${amount.toLocaleString('en-US')}`;
  }

  function formatDate(d: string | null | undefined): string | null {
    if (!d) return null;
    try {
      const dt = new Date(d + 'T00:00:00');
      return dt.toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
    } catch {
      return d;
    }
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
    <Icon name="chevron-left" className="w-4 h-4" />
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
    <!-- Hero Header with Wide Epic Landscape Backdrop & Bottom Blur -->
    <div class="relative -mx-4 md:-mx-4 rounded-none sm:rounded-3xl border-y sm:border border-neutral-800/80 bg-neutral-900 shadow-2xl">
      {#if movie.backdrop_path}
        <div class="absolute inset-0 z-0 overflow-hidden sm:rounded-3xl pointer-events-none">
          <img
            src="https://image.tmdb.org/t/p/original{movie.backdrop_path}"
            alt=""
            class="w-full h-full object-cover object-center opacity-45 scale-105"
          />
          <div class="absolute inset-0 bg-gradient-to-r from-neutral-950/90 via-neutral-900/65 to-neutral-900/40"></div>
          <div class="absolute inset-x-0 bottom-0 h-2/5 bg-gradient-to-t from-neutral-900 via-neutral-900/90 to-transparent backdrop-blur-md"></div>
        </div>
      {/if}

      <div class="relative z-10 p-6 md:p-8 flex flex-col md:flex-row gap-8">
        {#if movie.poster_path}
          <img
            src="https://image.tmdb.org/t/p/w500{movie.poster_path}"
            alt={movie.title}
            class="w-48 md:w-64 rounded-2xl object-cover self-center md:self-start border border-neutral-700/60 shadow-2xl flex-shrink-0"
          />
        {:else}
          <div class="w-48 md:w-64 aspect-[2/3] rounded-2xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 self-center md:self-start flex-shrink-0">
            No Poster
          </div>
        {/if}

        <div class="flex-1 space-y-5">
          <div>
            <div class="flex items-center gap-2 flex-wrap">
              <h1 class="text-3xl md:text-4xl font-extrabold text-neutral-100 tracking-tight">{movie.title}</h1>
              {#if movie.status}
                <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-neutral-800/80 border border-neutral-700 text-neutral-300">
                  {movie.status}
                </span>
              {/if}
            </div>

            {#if movie.tagline}
              <p class="text-sm italic text-indigo-300/80 mt-1 font-medium">"{movie.tagline}"</p>
            {/if}

            <p class="text-xs text-neutral-400 mt-2 font-medium flex items-center gap-2 flex-wrap">
              {#if movie.release_date}
                <span>Released: {formatDate(movie.release_date)}</span>
              {:else if movie.release_year}
                <span>{movie.release_year}</span>
              {/if}
              {#if movie.runtime}<span>·</span><span>{movie.runtime} min</span>{/if}
              {#if movie.original_language}<span>·</span><span>{movie.original_language.toUpperCase()}</span>{/if}
            </p>
          </div>

          <!-- Stinger / Post-Credits Badges -->
          {#if movie.has_during_credits || movie.has_after_credits}
            <div class="flex items-center gap-2 flex-wrap">
              {#if movie.has_during_credits}
                <span class="px-2.5 py-1 rounded-lg bg-amber-500/15 border border-amber-500/40 text-amber-300 text-xs font-semibold flex items-center gap-1.5 shadow-sm">
                  <span>🎬</span> Mid-Credits Scene
                </span>
              {/if}
              {#if movie.has_after_credits}
                <span class="px-2.5 py-1 rounded-lg bg-indigo-500/15 border border-indigo-500/40 text-indigo-300 text-xs font-semibold flex items-center gap-1.5 shadow-sm">
                  <span>✨</span> Post-Credits Scene
                </span>
              {/if}
            </div>
          {/if}

          <!-- Tracking Controls Row -->
          <div class="relative z-30 p-4 rounded-2xl bg-neutral-950/80 border border-neutral-800 flex flex-wrap items-center gap-4">
            <StatusPicker
              mediaId={movie.media_id}
              status={tracking?.library_entry?.status ?? null}
              {isUnreleased}
              on:change={() => movie && loadTracking(movie.media_id)}
            />
            {#if !isUnreleased}
              <RatingInput
                mediaId={movie.media_id}
                rating={tracking?.title_rating ?? null}
                label="Score"
                on:change={() => movie && loadTracking(movie.media_id)}
              />
            {/if}
            <ListPicker
              mediaId={movie.media_id}
              listIds={tracking?.list_ids ?? []}
              isFavourite={tracking?.is_favourite ?? false}
              on:change={() => movie && loadTracking(movie.media_id)}
            />
            {#if !isUnreleased}
              <button
                type="button"
                disabled={loggingWatch}
                on:click={logMovieWatch}
                class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 {watchCount > 0
                  ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200 border border-neutral-700'
                  : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
              >
                {loggingWatch ? '...' : watchCount > 0 ? `+ Rewatch (${watchCount}×)` : 'Mark Watched'}
              </button>
              {#if watchCount > 0}
                <button
                  type="button"
                  disabled={unwatchingMovie}
                  on:click={unwatchMovie}
                  class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 bg-rose-950/40 hover:bg-rose-900/60 text-rose-300 border border-rose-800/60"
                  title="Remove all watches for this movie"
                >
                  {unwatchingMovie ? '...' : 'Unwatch'}
                </button>
              {/if}
            {/if}
          </div>

          <!-- Official Community Ratings, Trailer & Reddit Links -->
          <div class="relative z-10 flex flex-wrap gap-3 items-center">
            <a
              href={movie.tmdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-cyan-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
            >
              <Icon name="tmdb" className="w-12 h-6 shrink-0" />
              <span class="font-bold text-neutral-100">
                {movie.tmdb_vote_average != null ? `${movie.tmdb_vote_average.toFixed(1)} / 10` : 'N/A'}
              </span>
              {#if movie.tmdb_vote_count != null}
                <span class="text-neutral-400 text-[11px]">({movie.tmdb_vote_count.toLocaleString()} votes)</span>
              {/if}
            </a>

            {#if movie.imdb_url}
              <a
                href={movie.imdb_url}
                target="_blank"
                rel="noopener noreferrer"
                class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-amber-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
              >
                <Icon name="imdb" className="w-12 h-6 shrink-0" />
                <span class="font-bold text-neutral-100">
                  {movie.imdb_rating != null ? `${movie.imdb_rating.toFixed(1)} / 10` : 'N/A'}
                </span>
                {#if movie.imdb_votes != null}
                  <span class="text-neutral-400 text-[11px]">({movie.imdb_votes.toLocaleString()} votes)</span>
                {/if}
              </a>
            {/if}

            {#if movie.trailer_url}
              <a
                href={movie.trailer_url}
                target="_blank"
                rel="noopener noreferrer"
                class="px-3.5 py-2 rounded-xl bg-rose-600/20 hover:bg-rose-600/30 border border-rose-500/40 text-rose-200 text-xs font-semibold flex items-center gap-2 transition-colors shadow-sm"
              >
                <Icon name="play" className="w-4 h-4 text-rose-400" />
                <span>Watch Trailer</span>
              </a>
            {/if}

            <a
              href={`https://www.google.com/search?q=${encodeURIComponent(`${movie.title} reddit`)}`}
              target="_blank"
              rel="noopener noreferrer"
              title="Search Reddit discussions on Google"
              class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-orange-500/50 text-xs flex items-center gap-2 text-neutral-200 hover:text-orange-300 transition-colors shadow-sm"
            >
              <Icon name="reddit" className="w-4 h-4 text-orange-500" />
              <span class="font-semibold">Reddit</span>
            </a>
          </div>

          <!-- Genres -->
          {#if movie.genres && movie.genres.length > 0}
            <div class="flex flex-wrap gap-1.5">
              {#each movie.genres as g}
                <span class="px-3 py-1 rounded-full bg-neutral-800/80 text-neutral-200 border border-neutral-700/60 text-xs font-medium">
                  {g}
                </span>
              {/each}
            </div>
          {/if}

          {#if movie.overview}
            <p class="text-sm text-neutral-300 leading-relaxed pt-1 max-w-4xl">
              {movie.overview}
            </p>
          {/if}

          {#if movie.directors && movie.directors.length > 0}
            <p class="text-xs text-neutral-400">
              <span class="font-semibold text-neutral-300">Directed by:</span>
              {#each movie.directors as d, i}
                {#if i > 0}, {/if}
                {#if d.id}
                  <a href="/actors/{d.id}" class="text-neutral-200 hover:text-indigo-400 underline decoration-neutral-700 hover:decoration-indigo-400 transition-colors">{d.name}</a>
                {:else}
                  <span>{d.name}</span>
                {/if}
              {/each}
            </p>
          {/if}
        </div>
      </div>
    </div>

    <!-- Metadata Subsections Grid (Box Office, Production, Languages) -->
    <div class="grid grid-cols-1 md:grid-cols-3 gap-5">
      <!-- Box Office (Hidden if both budget and revenue are 0/null) -->
      {#if (movie.budget && movie.budget > 0) || (movie.revenue && movie.revenue > 0)}
        <div class="p-5 rounded-2xl bg-neutral-900 border border-neutral-800 space-y-3">
          <h2 class="text-xs font-semibold uppercase tracking-wider text-neutral-400">Box Office</h2>
          <div class="space-y-2 text-sm">
            {#if movie.budget && movie.budget > 0}
              <div class="flex justify-between items-center">
                <span class="text-neutral-400 text-xs">Budget</span>
                <span class="font-mono font-semibold text-neutral-200">{formatCurrency(movie.budget)}</span>
              </div>
            {/if}
            {#if movie.revenue && movie.revenue > 0}
              <div class="flex justify-between items-center">
                <span class="text-neutral-400 text-xs">Revenue</span>
                <span class="font-mono font-semibold text-emerald-400">{formatCurrency(movie.revenue)}</span>
              </div>
            {/if}
          </div>
        </div>
      {/if}

      <!-- Production Details -->
      {#if (movie.production_companies && movie.production_companies.length > 0) || (movie.production_countries && movie.production_countries.length > 0)}
        <div class="p-5 rounded-2xl bg-neutral-900 border border-neutral-800 space-y-3">
          <h2 class="text-xs font-semibold uppercase tracking-wider text-neutral-400">Production</h2>
          <div class="space-y-2 text-xs">
            {#if movie.production_companies && movie.production_companies.length > 0}
              <div>
                <span class="text-neutral-500 block mb-1">Companies</span>
                <div class="flex flex-wrap gap-1.5">
                  {#each movie.production_companies as comp}
                    <span class="px-2 py-0.5 rounded bg-neutral-950 border border-neutral-800 text-neutral-300">
                      {comp.name}
                    </span>
                  {/each}
                </div>
              </div>
            {/if}
            {#if movie.production_countries && movie.production_countries.length > 0}
              <div>
                <span class="text-neutral-500 block mb-1">Countries</span>
                <span class="text-neutral-300">{movie.production_countries.join(', ')}</span>
              </div>
            {/if}
          </div>
        </div>
      {/if}

      <!-- Spoken Languages & Details -->
      {#if movie.spoken_languages && movie.spoken_languages.length > 0}
        <div class="p-5 rounded-2xl bg-neutral-900 border border-neutral-800 space-y-3">
          <h2 class="text-xs font-semibold uppercase tracking-wider text-neutral-400">Audio & Languages</h2>
          <div class="space-y-1 text-xs">
            <span class="text-neutral-500 block mb-1">Spoken Languages</span>
            <div class="flex flex-wrap gap-1.5">
              {#each movie.spoken_languages as lang}
                <span class="px-2 py-0.5 rounded bg-neutral-950 border border-neutral-800 text-neutral-300">
                  {lang}
                </span>
              {/each}
            </div>
          </div>
        </div>
      {/if}
    </div>

    <!-- Collection / Franchise Section (if part of a collection) -->
    {#if movie.collection && movie.collection.parts && movie.collection.parts.length > 0}
      <div class="p-6 rounded-3xl bg-neutral-900 border border-neutral-800 space-y-5">
        <div class="flex items-center justify-between">
          <div>
            <span class="text-xs font-semibold uppercase tracking-wider text-indigo-400">Part of the Franchise</span>
            <h2 class="text-xl font-bold text-neutral-100 mt-0.5">{movie.collection.name}</h2>
          </div>
          <span class="text-xs text-neutral-400 font-mono">
            {movie.collection.parts.length} movies
          </span>
        </div>

        {#if movie.collection.overview}
          <p class="text-xs text-neutral-400 leading-relaxed max-w-3xl">
            {movie.collection.overview}
          </p>
        {/if}

        <!-- Collection Movies Grid -->
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4 pt-2">
          {#each movie.collection.parts as part}
            {@const isCurrent = part.tmdb_id === movie.tmdb_id}
            <a
              href="/movies/{part.tmdb_id}"
              class="group relative rounded-xl overflow-hidden border transition-all duration-200 flex flex-col bg-neutral-950 {isCurrent
                ? 'border-indigo-500 shadow-md shadow-indigo-950/40 ring-1 ring-indigo-500'
                : 'border-neutral-800 hover:border-neutral-700 hover:-translate-y-1'}"
            >
              <div class="aspect-[2/3] bg-neutral-900 relative">
                {#if part.poster_path}
                  <img
                    src="https://image.tmdb.org/t/p/w300{part.poster_path}"
                    alt={part.title}
                    class="w-full h-full object-cover"
                  />
                {:else}
                  <div class="w-full h-full flex items-center justify-center text-[10px] text-neutral-600">
                    No Poster
                  </div>
                {/if}
                {#if isCurrent}
                  <span class="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded bg-indigo-600 text-white font-bold text-[9px]">
                    Current
                  </span>
                {/if}
              </div>
              <div class="p-2 flex-1 flex flex-col justify-between">
                <p class="text-[11px] font-semibold text-neutral-200 line-clamp-1 group-hover:text-indigo-400">
                  {part.title}
                </p>
                <div class="flex items-center justify-between text-[10px] text-neutral-400 mt-1">
                  <span>{part.release_year ?? 'TBA'}</span>
                  {#if part.tmdb_vote_average != null}
                    <span class="text-amber-400 font-semibold">★ {part.tmdb_vote_average.toFixed(1)}</span>
                  {/if}
                </div>
              </div>
            </a>
          {/each}
        </div>
      </div>
    {/if}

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
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each movie.cast as c}
            <svelte:element
              this={c.id ? 'a' : 'div'}
              href={c.id ? `/actors/${c.id}` : undefined}
              class="group rounded-2xl bg-neutral-900/90 border border-neutral-800/80 hover:border-neutral-700 hover:shadow-xl hover:-translate-y-1 transition-all duration-300 overflow-hidden flex flex-col"
            >
              <div class="aspect-[3/4] bg-neutral-950 relative overflow-hidden">
                {#if c.profile_path}
                  <img
                    src="https://image.tmdb.org/t/p/w300{c.profile_path}"
                    alt={c.name}
                    loading="lazy"
                    class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500 ease-out"
                  />
                {:else}
                  <div class="w-full h-full flex items-center justify-center text-xs text-neutral-600">
                    No Photo
                  </div>
                {/if}
                <div class="absolute inset-0 bg-gradient-to-t from-neutral-950/80 via-transparent to-transparent pointer-events-none"></div>
              </div>
              <div class="p-3 flex-1 flex flex-col justify-between">
                <p class="text-xs sm:text-sm font-bold text-neutral-100 group-hover:text-indigo-400 transition-colors line-clamp-1">{c.name}</p>
                {#if c.character}
                  <p class="text-xs text-indigo-400/90 font-medium line-clamp-1 mt-0.5">{c.character}</p>
                {/if}
              </div>
            </svelte:element>
          {/each}
        </div>
      </div>
    {/if}

    <!-- More Like This Section -->
    {#if movie.similar && movie.similar.length > 0}
      <div class="space-y-4">
        <div class="flex items-center justify-between">
          <h2 class="text-lg font-semibold text-neutral-100">More Like This</h2>
          <span class="text-xs text-neutral-400 font-mono">{movie.similar.length} movies</span>
        </div>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each movie.similar as item (item.tmdb_id)}
            <MediaCard
              kind="movie"
              tmdbId={item.tmdb_id}
              title={item.title}
              releaseYear={item.release_year ?? null}
              posterPath={item.poster_path ?? null}
              tmdbRating={item.tmdb_vote_average ?? null}
              imdbRating={item.imdb_rating ?? null}
              status={item.library_status ?? null}
            />
          {/each}
        </div>
      </div>
    {/if}
  </article>
{/if}
