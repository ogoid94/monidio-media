<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type ScreenCardItem, type AnimeCardItem } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';

  let q = '';
  let activeTab: 'all' | 'movie' | 'tv' | 'anime' = 'all';

  let movieItems: ScreenCardItem[] = [];
  let tvItems: ScreenCardItem[] = [];
  let animeItems: AnimeCardItem[] = [];

  let loading = false;
  let error: string | null = null;
  let activeRequestId = 0;

  async function performSearch(queryText: string) {
    const trimmed = queryText.trim();
    if (!trimmed) {
      movieItems = [];
      tvItems = [];
      animeItems = [];
      loading = false;
      return;
    }

    const reqId = ++activeRequestId;
    loading = true;
    error = null;

    try {
      const [movRes, tvRes, aniRes] = await Promise.all([
        api.GET('/api/v1/movies', { params: { query: { mode: 'search', q: trimmed } } }),
        api.GET('/api/v1/tv', { params: { query: { mode: 'search', q: trimmed } } }),
        api.GET('/api/v1/anime', { params: { query: { q: trimmed, limit: 36 } } })
      ]);

      if (reqId !== activeRequestId) return;

      if (movRes.error && tvRes.error && aniRes.error) {
        error = 'Failed to execute search across catalogs.';
      } else {
        movieItems = movRes.data?.items || [];
        tvItems = tvRes.data?.items || [];
        animeItems = aniRes.data?.items || [];
      }
    } catch {
      if (reqId === activeRequestId) {
        error = 'An unexpected error occurred during search.';
      }
    } finally {
      if (reqId === activeRequestId) {
        loading = false;
      }
    }
  }

  function handleSearchSubmit() {
    const params = new URLSearchParams();
    if (q.trim()) params.set('q', q.trim());
    goto(`?${params.toString()}`, { replaceState: true, noScroll: true, keepFocus: true });
    performSearch(q);
  }

  $: totalResultsCount = movieItems.length + tvItems.length + animeItems.length;

  let lastUrlQ: string | null = null;
  $: {
    const currentUrlQ = $page.url.searchParams.get('q') || '';
    if (currentUrlQ !== lastUrlQ) {
      lastUrlQ = currentUrlQ;
      q = currentUrlQ;
      if (currentUrlQ.trim()) {
        performSearch(currentUrlQ);
      } else {
        movieItems = [];
        tvItems = [];
        animeItems = [];
      }
    }
  }

  onMount(() => {
    const initialQ = $page.url.searchParams.get('q') || '';
    lastUrlQ = initialQ;
    q = initialQ;
    if (q.trim()) {
      performSearch(q);
    }
  });
</script>

<svelte:head>
  <title>Search — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <!-- Search Control Header -->
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Search Catalog</h1>
    <p class="text-sm text-neutral-400 mt-1">
      Find titles across Movies, TV Series, and Anime with synchronized statuses.
    </p>
  </div>

  <!-- Search Input Bar -->
  <form on:submit|preventDefault={handleSearchSubmit} class="relative">
    <input
      type="text"
      bind:value={q}
      placeholder="Search movies, TV shows, and anime..."
      class="w-full px-5 py-3.5 rounded-2xl bg-neutral-900/90 border border-neutral-800 text-sm text-neutral-100 placeholder-neutral-500 focus:outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 shadow-lg pr-28 transition-all"
    />
    <button
      type="submit"
      class="absolute right-2.5 top-2.5 px-4 py-1.5 rounded-xl text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white shadow-md transition-all active:scale-[0.98]"
    >
      Search
    </button>
  </form>

  <!-- Filter Tabs -->
  {#if totalResultsCount > 0}
    <div class="flex items-center gap-2">
      <span class="text-xs text-neutral-400 font-medium">Filter Kind:</span>
      <div class="inline-flex rounded-lg bg-neutral-900 p-0.5 border border-neutral-800 text-xs">
        <button
          type="button"
          on:click={() => (activeTab = 'all')}
          class="px-3 py-1 rounded-md font-medium transition-colors {activeTab === 'all'
            ? 'bg-neutral-800 text-white'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          All ({totalResultsCount})
        </button>
        <button
          type="button"
          on:click={() => (activeTab = 'movie')}
          class="px-3 py-1 rounded-md font-medium transition-colors {activeTab === 'movie'
            ? 'bg-neutral-800 text-white'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          Movies ({movieItems.length})
        </button>
        <button
          type="button"
          on:click={() => (activeTab = 'tv')}
          class="px-3 py-1 rounded-md font-medium transition-colors {activeTab === 'tv'
            ? 'bg-neutral-800 text-white'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          TV Shows ({tvItems.length})
        </button>
        <button
          type="button"
          on:click={() => (activeTab = 'anime')}
          class="px-3 py-1 rounded-md font-medium transition-colors {activeTab === 'anime'
            ? 'bg-neutral-800 text-white'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          Anime ({animeItems.length})
        </button>
      </div>
    </div>
  {/if}

  <!-- Results View -->
  {#if loading}
    <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4 animate-pulse">
      {#each Array(12) as _}
        <div class="aspect-[2/3] rounded-2xl bg-neutral-900 border border-neutral-800"></div>
      {/each}
    </div>
  {:else if error}
    <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center">
      <p class="text-sm text-rose-400">{error}</p>
      <button
        type="button"
        on:click={() => performSearch(q)}
        class="mt-3 px-4 py-2 rounded-xl text-xs font-semibold bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
      >
        Try Again
      </button>
    </div>
  {:else if !q.trim()}
    <div class="p-16 rounded-2xl bg-neutral-900/60 border border-neutral-800/80 text-center text-neutral-400 space-y-2">
      <div class="text-3xl mb-2">🔍</div>
      <h3 class="text-base font-semibold text-neutral-200">Start typing to search</h3>
      <p class="text-xs text-neutral-500 max-w-sm mx-auto">
        Search for movies, television series, and anime entries across all configured data providers.
      </p>
    </div>
  {:else if totalResultsCount === 0}
    <div class="p-16 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400 space-y-2">
      <div class="text-3xl mb-2">🎬</div>
      <h3 class="text-base font-semibold text-neutral-200">No matching titles found</h3>
      <p class="text-xs text-neutral-500 max-w-md mx-auto">
        We couldn't find any titles matching "{q}". Try checking your spelling.
      </p>
    </div>
  {:else}
    <!-- Results Grid -->
    <div class="space-y-8">
      {#if activeTab === 'all' || activeTab === 'movie'}
        {#if movieItems.length > 0}
          <div class="space-y-3">
            {#if activeTab === 'all'}
              <h3 class="text-sm font-semibold text-neutral-300 uppercase tracking-wider">Movies ({movieItems.length})</h3>
            {/if}
            <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
              {#each movieItems as item (item.tmdb_id)}
                <MediaCard
                  kind="movie"
                  title={item.title}
                  releaseYear={item.release_year ?? null}
                  posterPath={item.poster_path ?? null}
                  tmdbId={item.tmdb_id}
                  tmdbRating={item.tmdb_vote_average ?? null}
                  imdbRating={item.imdb_rating ?? null}
                  status={item.library_status || null}
                />
              {/each}
            </div>
          </div>
        {/if}
      {/if}

      {#if activeTab === 'all' || activeTab === 'tv'}
        {#if tvItems.length > 0}
          <div class="space-y-3">
            {#if activeTab === 'all'}
              <h3 class="text-sm font-semibold text-neutral-300 uppercase tracking-wider">TV Shows ({tvItems.length})</h3>
            {/if}
            <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
              {#each tvItems as item (item.tmdb_id)}
                <MediaCard
                  kind="tv"
                  title={item.title}
                  releaseYear={item.release_year ?? null}
                  posterPath={item.poster_path ?? null}
                  tmdbId={item.tmdb_id}
                  tmdbRating={item.tmdb_vote_average ?? null}
                  imdbRating={item.imdb_rating ?? null}
                  status={item.library_status || null}
                />
              {/each}
            </div>
          </div>
        {/if}
      {/if}

      {#if activeTab === 'all' || activeTab === 'anime'}
        {#if animeItems.length > 0}
          <div class="space-y-3">
            {#if activeTab === 'all'}
              <h3 class="text-sm font-semibold text-neutral-300 uppercase tracking-wider">Anime ({animeItems.length})</h3>
            {/if}
            <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
              {#each animeItems as item (item.anilist_id)}
                <MediaCard
                  mediaId={item.media_id}
                  kind="anime"
                  title={item.display_title}
                  releaseYear={item.season_year ?? null}
                  posterPath={item.cover_image ?? null}
                  anilistId={item.anilist_id}
                  malScore={item.mal_score}
                  anilistScore={item.anilist_average_score}
                  status={item.library_status || null}
                  isAdult={item.is_adult}
                  airingStatus={item.status || null}
                />
              {/each}
            </div>
          </div>
        {/if}
      {/if}
    </div>
  {/if}
</section>
