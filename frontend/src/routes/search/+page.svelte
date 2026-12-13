<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type ScreenCardItem, type AnimeCardItem } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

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
    <h1 class="text-2xl font-bold tracking-tight text-white">Search</h1>
  </div>

  <!-- Search Input Bar -->
  <form on:submit|preventDefault={handleSearchSubmit} class="glass-card p-2 flex items-center gap-2">
    <div class="pl-3 text-indigo-400 shrink-0">
      <Icon name="search" className="w-4 h-4" />
    </div>
    <input
      type="text"
      bind:value={q}
      placeholder="Search movies, TV shows, and anime..."
      aria-label="Search query"
      class="w-full bg-transparent px-2 py-2 text-base sm:text-sm text-slate-100 placeholder-slate-500 focus:outline-none"
    />
    <button
      type="submit"
      class="btn-primary-action shrink-0"
    >
      Search
    </button>
  </form>

  <!-- Filter Tabs -->
  {#if totalResultsCount > 0}
    <div class="flex items-center gap-3 flex-wrap">
      <span class="bento-label">Filter Kind</span>
      <div class="glass-inset p-1 inline-flex items-center gap-1 overflow-x-auto no-scrollbar max-w-full">
        <button
          type="button"
          on:click={() => (activeTab = 'all')}
          class="shrink-0 whitespace-nowrap px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all {activeTab === 'all'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          All ({totalResultsCount})
        </button>
        <button
          type="button"
          on:click={() => (activeTab = 'movie')}
          class="shrink-0 whitespace-nowrap px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all {activeTab === 'movie'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          Movies ({movieItems.length})
        </button>
        <button
          type="button"
          on:click={() => (activeTab = 'tv')}
          class="shrink-0 whitespace-nowrap px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all {activeTab === 'tv'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          TV Shows ({tvItems.length})
        </button>
        <button
          type="button"
          on:click={() => (activeTab = 'anime')}
          class="shrink-0 whitespace-nowrap px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all {activeTab === 'anime'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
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
        <div class="aspect-[2/3] glass-card"></div>
      {/each}
    </div>
  {:else if error}
    <div class="glass-card p-8 text-center">
      <p class="text-sm text-rose-400">{error}</p>
      <button
        type="button"
        on:click={() => performSearch(q)}
        class="mt-3 glass-control"
      >
        Try Again
      </button>
    </div>
  {:else if !q.trim()}
    <div class="glass-card p-16 text-center text-slate-400 space-y-2.5">
      <div class="w-10 h-10 mx-auto rounded-[10px] bg-white/[0.05] border border-white/10 flex items-center justify-center text-slate-400">
        <Icon name="search" className="w-5 h-5" />
      </div>
      <h3 class="text-base font-semibold text-white">Start typing to search</h3>
      <p class="text-xs text-slate-400 max-w-sm mx-auto">
        Search movies, TV shows, and anime.
      </p>
    </div>
  {:else if totalResultsCount === 0}
    <div class="glass-card p-16 text-center text-slate-400 space-y-2.5">
      <div class="w-10 h-10 mx-auto rounded-[10px] bg-white/[0.05] border border-white/10 flex items-center justify-center text-slate-400">
        <Icon name="film" className="w-5 h-5" />
      </div>
      <h3 class="text-base font-semibold text-white">No matching titles found</h3>
      <p class="text-xs text-slate-400 max-w-md mx-auto">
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
              <h3 class="bento-label">Movies ({movieItems.length})</h3>
            {/if}
            <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
              {#each movieItems as item (item.tmdb_id)}
                <MediaCard
                  kind="movie"
                  title={item.title}
                  releaseYear={item.release_year ?? null}
                  releaseDate={item.release_date ?? null}
                  isUnreleasedOverride={item.is_unreleased ?? null}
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
              <h3 class="bento-label">TV Shows ({tvItems.length})</h3>
            {/if}
            <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
              {#each tvItems as item (item.tmdb_id)}
                <MediaCard
                  kind="tv"
                  title={item.title}
                  releaseYear={item.release_year ?? null}
                  releaseDate={item.release_date ?? null}
                  isUnreleasedOverride={item.is_unreleased ?? null}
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
              <h3 class="bento-label">Anime ({animeItems.length})</h3>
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
