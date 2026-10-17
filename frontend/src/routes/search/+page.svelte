<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type ScreenCardItem, type AnimeCardItem } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';

  let q = '';
  let scope: 'screen' | 'anime' = 'screen';
  let screenKind: 'all' | 'movie' | 'tv' = 'all';

  let movieItems: ScreenCardItem[] = [];
  let tvItems: ScreenCardItem[] = [];
  let animeItems: AnimeCardItem[] = [];

  let loading = false;
  let error: string | null = null;
  let activeRequestId = 0;

  async function performSearch(queryText: string, currentScope: 'screen' | 'anime') {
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
      if (currentScope === 'screen') {
        const [movRes, tvRes] = await Promise.all([
          api.GET('/api/v1/movies', { params: { query: { mode: 'search', q: trimmed } } }),
          api.GET('/api/v1/tv', { params: { query: { mode: 'search', q: trimmed } } })
        ]);

        if (reqId !== activeRequestId) return;

        if (movRes.error && tvRes.error) {
          error = 'Failed to execute search across movies and TV shows.';
        } else {
          movieItems = movRes.data?.items || [];
          tvItems = tvRes.data?.items || [];
        }
      } else {
        const { data, error: apiErr } = await api.GET('/api/v1/anime', {
          params: { query: { q: trimmed, limit: 36 } }
        });

        if (reqId !== activeRequestId) return;

        if (apiErr || !data) {
          error = 'Failed to search anime catalog.';
        } else {
          animeItems = data.items;
        }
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
    params.set('scope', scope);
    goto(`?${params.toString()}`, { replaceState: true, noScroll: true, keepFocus: true });
    performSearch(q, scope);
  }

  function handleScopeChange(newScope: 'screen' | 'anime') {
    if (scope === newScope) return;
    scope = newScope;
    handleSearchSubmit();
  }

  $: displayedScreenItems = (() => {
    if (screenKind === 'movie') return movieItems;
    if (screenKind === 'tv') return tvItems;
    // Interleave movie and tv
    const combined: ScreenCardItem[] = [];
    const maxLen = Math.max(movieItems.length, tvItems.length);
    for (let i = 0; i < maxLen; i++) {
      if (i < movieItems.length) combined.push(movieItems[i]);
      if (i < tvItems.length) combined.push(tvItems[i]);
    }
    return combined;
  })();

  $: totalResultsCount =
    scope === 'screen'
      ? movieItems.length + tvItems.length
      : animeItems.length;

  onMount(() => {
    const initialQ = $page.url.searchParams.get('q') || '';
    const initialScope = $page.url.searchParams.get('scope');
    if (initialScope === 'anime' || initialScope === 'screen') {
      scope = initialScope;
    }
    q = initialQ;
    if (q.trim()) {
      performSearch(q, scope);
    }
  });
</script>

<svelte:head>
  <title>Search — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <!-- Search Control Header -->
  <div class="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Search Catalog</h1>
      <p class="text-sm text-neutral-400 mt-1">
        Find titles across Movies, TV Series, and Anime with synchronized statuses.
      </p>
    </div>

    <!-- Scope Switcher Pill -->
    <div class="inline-flex rounded-full bg-neutral-900 p-1 border border-neutral-800 shadow-sm self-start md:self-auto">
      <button
        type="button"
        on:click={() => handleScopeChange('screen')}
        class="px-4 py-1.5 rounded-full text-xs font-semibold transition-all {scope === 'screen'
          ? 'bg-indigo-600 text-white shadow-md'
          : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Movies & TV Shows
      </button>
      <button
        type="button"
        on:click={() => handleScopeChange('anime')}
        class="px-4 py-1.5 rounded-full text-xs font-semibold transition-all {scope === 'anime'
          ? 'bg-indigo-600 text-white shadow-md'
          : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Anime
      </button>
    </div>
  </div>

  <!-- Search Input Bar -->
  <form on:submit|preventDefault={handleSearchSubmit} class="relative">
    <input
      type="text"
      bind:value={q}
      placeholder={scope === 'screen' ? 'Search movies and TV shows by title...' : 'Search anime by English, Romaji, or Native title...'}
      class="w-full px-5 py-3.5 rounded-2xl bg-neutral-900/90 border border-neutral-800 text-sm text-neutral-100 placeholder-neutral-500 focus:outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 shadow-lg pr-28 transition-all"
    />
    <button
      type="submit"
      class="absolute right-2.5 top-2.5 px-4 py-1.5 rounded-xl text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white shadow-md transition-all active:scale-[0.98]"
    >
      Search
    </button>
  </form>

  <!-- Sub-filter for Screen scope (All vs Movies vs TV) -->
  {#if scope === 'screen' && totalResultsCount > 0}
    <div class="flex items-center gap-2">
      <span class="text-xs text-neutral-400 font-medium">Filter Kind:</span>
      <div class="inline-flex rounded-lg bg-neutral-900 p-0.5 border border-neutral-800 text-xs">
        <button
          type="button"
          on:click={() => (screenKind = 'all')}
          class="px-3 py-1 rounded-md font-medium transition-colors {screenKind === 'all'
            ? 'bg-neutral-800 text-white'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          All ({totalResultsCount})
        </button>
        <button
          type="button"
          on:click={() => (screenKind = 'movie')}
          class="px-3 py-1 rounded-md font-medium transition-colors {screenKind === 'movie'
            ? 'bg-neutral-800 text-white'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          Movies ({movieItems.length})
        </button>
        <button
          type="button"
          on:click={() => (screenKind = 'tv')}
          class="px-3 py-1 rounded-md font-medium transition-colors {screenKind === 'tv'
            ? 'bg-neutral-800 text-white'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          TV Shows ({tvItems.length})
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
        on:click={() => performSearch(q, scope)}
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
        We couldn't find any {scope === 'screen' ? 'movies or TV shows' : 'anime'} matching "{q}".
        Try checking for spelling or switching to the other catalog scope.
      </p>
    </div>
  {:else}
    <!-- Results Grid -->
    <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
      {#if scope === 'screen'}
        {#each displayedScreenItems as item (item.kind + '_' + item.tmdb_id)}
          <MediaCard
            kind={item.kind}
            title={item.title}
            releaseYear={item.release_year ?? null}
            posterPath={item.poster_path ?? null}
            tmdbId={item.tmdb_id}
            tmdbRating={item.tmdb_vote_average ?? null}
            imdbRating={item.imdb_rating ?? null}
            status={item.library_status || null}
          />
        {/each}
      {:else}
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
          />
        {/each}
      {/if}
    </div>
  {/if}
</section>
