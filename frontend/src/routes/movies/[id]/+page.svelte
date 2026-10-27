<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type MovieDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import { tilt } from '$lib/actions/tilt';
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
  <div class="glass-card p-8 border-rose-400/30 text-center text-sm text-rose-300">
    {error ?? 'Movie not found.'}
  </div>
{:else}
  <article class="space-y-7">
    <!-- Hero Card -->
    <div class="glass-card relative z-20 overflow-visible p-6 md:p-7">
      {#if movie.backdrop_path}
        <div class="absolute inset-0 rounded-[20px] overflow-hidden pointer-events-none z-0">
          <img
            src="https://image.tmdb.org/t/p/original{movie.backdrop_path}"
            alt=""
            class="absolute right-0 top-0 w-full md:w-[72%] h-full object-cover object-center opacity-45"
          />
          <div
            class="absolute inset-0"
            style="background: linear-gradient(90deg, #0b0e18 0%, #0b0e18 26%, rgba(11, 14, 24, 0.72) 58%, rgba(11, 14, 24, 0.25) 100%);"
          ></div>
          <div
            class="absolute inset-0"
            style="background: linear-gradient(0deg, #0b0e18 0%, rgba(11, 14, 24, 0.45) 40%, transparent 100%);"
          ></div>
        </div>
      {/if}

      <div class="relative z-10 flex flex-col md:flex-row gap-7">
        <!-- Interactive 3D Tilt Poster (2:3, no overlay buttons) -->
        <div
          use:tilt
          class="w-48 md:w-[230px] aspect-[2/3] rounded-[16px] overflow-hidden border border-white/15 shadow-2xl shrink-0 relative self-center md:self-start bg-[#080a12]"
        >
          {#if movie.poster_path}
            <img
              src="https://image.tmdb.org/t/p/w500{movie.poster_path}"
              alt={movie.title}
              class="w-full h-full object-cover select-none"
            />
          {:else}
            <div class="w-full h-full flex items-center justify-center text-xs text-slate-500">
              No Poster
            </div>
          {/if}
        </div>

        <div class="flex-1 min-w-0 space-y-5">
          <div>
            <div class="flex items-center gap-2.5 flex-wrap">
              <h1 class="text-3xl md:text-4xl font-extrabold text-white tracking-tight">
                {movie.title}
              </h1>
              {#if movie.status}
                <span class="meta-chip">
                  {movie.status}
                </span>
              {/if}
            </div>

            {#if movie.tagline}
              <p class="text-sm italic text-indigo-300/85 mt-1 font-medium">"{movie.tagline}"</p>
            {/if}

            <p class="text-xs text-slate-400 mt-2 font-mono flex items-center gap-2 flex-wrap">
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
                <span class="meta-chip !border-amber-400/35 !bg-amber-500/15 !text-amber-200">
                  <span>🎬</span> Mid-Credits Scene
                </span>
              {/if}
              {#if movie.has_after_credits}
                <span class="meta-chip !border-indigo-400/35 !bg-indigo-500/15 !text-indigo-200">
                  <span>✨</span> Post-Credits Scene
                </span>
              {/if}
            </div>
          {/if}

          <!-- Inset Tracker Control Bar -->
          <div class="relative z-30 p-2.5 glass-inset flex flex-wrap items-center gap-2.5">
            <StatusPicker
              mediaId={movie.media_id}
              tmdbId={movie.tmdb_id}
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
              <div class="flex items-center gap-2 sm:ml-auto">
                <button
                  type="button"
                  disabled={loggingWatch}
                  on:click={logMovieWatch}
                  class={watchCount > 0 ? 'glass-control' : 'btn-primary-action'}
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

          <!-- Community Ratings Consensus Row (hidden while unreleased) -->
          {#if isUnreleased}
            <div class="relative z-10 flex flex-wrap gap-2.5 items-center">
              <span class="meta-chip">Unreleased</span>
            </div>
          {:else}
          <div class="relative z-10 flex flex-wrap gap-2.5 items-center">
            <a
              href={movie.tmdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="glass-control hover:!border-cyan-400/50"
            >
              <Icon name="tmdb" className="w-11 h-5 shrink-0" />
              <span class="font-mono font-bold text-white">
                {movie.tmdb_vote_average != null ? `${movie.tmdb_vote_average.toFixed(1)} / 10` : 'N/A'}
              </span>
              {#if movie.tmdb_vote_count != null}
                <span class="font-mono text-slate-400 text-[11px]">({movie.tmdb_vote_count.toLocaleString()})</span>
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
                <span class="font-mono font-bold text-white">
                  {movie.imdb_rating != null ? `${movie.imdb_rating.toFixed(1)} / 10` : 'N/A'}
                </span>
                {#if movie.imdb_votes != null}
                  <span class="font-mono text-slate-400 text-[11px]">({movie.imdb_votes.toLocaleString()})</span>
                {/if}
              </a>
            {/if}
          </div>
          {/if}

          <!-- Genres -->
          {#if movie.genres && movie.genres.length > 0}
            <div class="flex flex-wrap gap-1.5">
              {#each movie.genres as g (g)}
                <span class="meta-chip">{g}</span>
              {/each}
            </div>
          {/if}

          {#if movie.overview}
            <p class="text-sm text-slate-300 leading-relaxed pt-1 max-w-4xl">
              {movie.overview}
            </p>
          {/if}

          {#if movie.directors && movie.directors.length > 0}
            <p class="text-xs text-slate-400">
              <span class="font-semibold text-slate-300">Directed by:</span>
              {#each movie.directors as d, i (d.name + i)}
                {#if i > 0}, {/if}
                {#if d.id}
                  <a
                    href="/actors/{d.id}"
                    class="text-slate-200 hover:text-indigo-300 underline decoration-white/20 hover:decoration-indigo-400 transition-colors"
                  >
                    {d.name}
                  </a>
                {:else}
                  <span>{d.name}</span>
                {/if}
              {/each}
            </p>
          {/if}
        </div>
      </div>
    </div>

    <!-- Tightened, Top-Aligned 3-Column Bento Metadata Row -->
    <div class="grid grid-cols-1 md:grid-cols-3 gap-5 items-stretch">
      <!-- Card 1: Box Office -->
      <div class="glass-card p-6 flex flex-col justify-start">
        <h2 class="bento-label mb-3.5">Box Office</h2>
        <div class="space-y-1.5">
          <div class="flex items-center justify-between text-xs py-1">
            <span class="text-slate-400">Budget</span>
            <span class="font-mono font-semibold text-slate-200">
              {formatCurrency(movie.budget) ?? 'Unreported'}
            </span>
          </div>
          <div class="flex items-center justify-between text-xs py-1">
            <span class="text-slate-400">Revenue</span>
            <span class="font-mono font-semibold {movie.revenue && movie.revenue > 0 ? 'text-emerald-400' : 'text-slate-400'}">
              {formatCurrency(movie.revenue) ?? 'Unreported'}
            </span>
          </div>
        </div>

        {#if roiRatio != null}
          <div class="pt-3 mt-2 border-t border-white/[0.07] space-y-2">
            <div class="flex items-center justify-between text-xs">
              <span class="text-slate-400">Theatrical Return</span>
              <span
                class="px-2 py-0.5 rounded-[6px] font-mono text-[11px] font-bold {roiRatio >= 1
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
      </div>

      <!-- Card 2: Production -->
      <div class="glass-card p-6 flex flex-col justify-start">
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
      </div>

      <!-- Card 3: Audio & Languages + Watch & Discuss -->
      <div class="glass-card p-6 flex flex-col justify-start">
        <div>
          <h2 class="bento-label mb-3.5">Audio & Languages</h2>
          {#if movie.spoken_languages && movie.spoken_languages.length > 0}
            <div class="flex flex-wrap gap-1.5">
              {#each movie.spoken_languages as lang (lang)}
                <span class="meta-chip">{lang}</span>
              {/each}
            </div>
          {:else if movie.original_language}
            <div class="flex flex-wrap gap-1.5">
              <span class="meta-chip">{movie.original_language.toUpperCase()}</span>
            </div>
          {:else}
            <p class="text-xs text-slate-500">No language metadata reported.</p>
          {/if}
        </div>

        <div class="pt-4 mt-4 border-t border-white/[0.07]">
          <span class="bento-label block mb-2.5">Watch & Discuss</span>
          <div class="flex flex-wrap items-center gap-2.5">
            {#if movie.trailer_url}
              <a
                href={movie.trailer_url}
                target="_blank"
                rel="noopener noreferrer"
                class="glass-control hover:!border-rose-400/50"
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
              class="glass-control hover:!border-orange-400/50"
            >
              <Icon name="reddit" className="w-4 h-4 text-[#FF4500]" />
              <span>Reddit</span>
            </a>
          </div>
        </div>
      </div>
    </div>

    <!-- Collection / Franchise Section (if part of a collection) -->
    {#if movie.collection && movie.collection.parts && movie.collection.parts.length > 0}
      <div class="glass-card p-6 space-y-5">
        <div class="flex items-center justify-between">
          <div>
            <span class="bento-label !text-indigo-300">Part of the Franchise</span>
            <h2 class="text-xl font-bold text-white mt-0.5">{movie.collection.name}</h2>
          </div>
          <span class="text-xs text-slate-400 font-mono">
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
                {#if part.poster_path}
                  <img
                    src="https://image.tmdb.org/t/p/w300{part.poster_path}"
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
                <div class="flex items-center justify-between text-[10px] font-mono text-slate-400 mt-1">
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
    <div class="glass-card p-6">
      <NotesEditor
        mediaId={movie.media_id}
        notes={tracking?.library_entry?.notes ?? null}
        on:saved={() => movie && loadTracking(movie.media_id)}
      />
    </div>

    <!-- Cast Section -->
    {#if movie.cast && movie.cast.length > 0}
      <div class="space-y-4">
        <h2 class="text-lg font-semibold text-white">Cast</h2>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each movie.cast as c, i (c.id ?? c.name + i)}
            <svelte:element
              this={c.id ? 'a' : 'div'}
              href={c.id ? `/actors/${c.id}` : undefined}
              class="glass-card-interactive !rounded-[16px] overflow-hidden flex flex-col group hover:-translate-y-1"
            >
              <div class="aspect-[3/4] bg-[#080a12] relative overflow-hidden">
                {#if c.profile_path}
                  <img
                    src="https://image.tmdb.org/t/p/w300{c.profile_path}"
                    alt={c.name}
                    loading="lazy"
                    class="w-full h-full object-cover group-hover:scale-[1.04] transition-transform duration-500 ease-out"
                  />
                {:else}
                  <div class="w-full h-full flex items-center justify-center text-xs text-slate-600">
                    No Photo
                  </div>
                {/if}
                <div class="absolute inset-0 bg-gradient-to-t from-[#05060b]/80 via-transparent to-transparent pointer-events-none"></div>
              </div>
              <div class="p-3 flex-1 flex flex-col justify-between">
                <p class="text-xs sm:text-sm font-bold text-slate-100 group-hover:text-indigo-300 transition-colors line-clamp-1">
                  {c.name}
                </p>
                {#if c.character}
                  <p class="text-xs text-indigo-300/90 font-medium line-clamp-1 mt-0.5">{c.character}</p>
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
          <h2 class="text-lg font-semibold text-white">More Like This</h2>
          <span class="text-xs text-slate-400 font-mono">{movie.similar.length} movies</span>
        </div>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each movie.similar as item (item.tmdb_id)}
            <MediaCard
              kind="movie"
              tmdbId={item.tmdb_id}
              title={item.title}
              releaseYear={item.release_year ?? null}
              releaseDate={item.release_date ?? null}
              isUnreleasedOverride={item.is_unreleased ?? null}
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
