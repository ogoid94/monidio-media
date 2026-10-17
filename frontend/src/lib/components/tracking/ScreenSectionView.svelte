<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type ScreenCardItem,
    type LibraryEntryResponse,
    type ImdbDiscoverCardItem,
    type ImdbPosterItem
  } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';

  export let section: 'movie' | 'tv';

  const sectionTitle = section === 'movie' ? 'Movies' : 'TV Shows';
  const sectionDesc =
    section === 'movie'
      ? 'Browse, track, and discover movies with dual TMDB live and IMDb local catalogs.'
      : 'Browse, track, and discover television series with dual TMDB live and IMDb local catalogs.';

  // Modes: library | trending | discover
  let mode: 'library' | 'trending' | 'discover' = 'discover';

  // Discover Source: tmdb (Live) | imdb (Local Catalog)
  let discoverSource: 'tmdb' | 'imdb' = 'tmdb';

  // Library state
  let libraryStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | '' = '';
  let libraryItems: LibraryEntryResponse[] = [];

  // TMDB state
  let tmdbItems: ScreenCardItem[] = [];
  let tmdbGenre = '';
  let tmdbYearFrom = '';
  let tmdbYearTo = '';
  let tmdbMinRating = '';
  let tmdbMinVotes = '';
  let tmdbSortBy = 'popularity.desc';
  let tmdbSearchQuery = '';

  // IMDb state
  let imdbItems: ImdbDiscoverCardItem[] = [];
  let imdbSearchQuery = '';
  let imdbTitleType = '';
  let imdbYearFrom = '';
  let imdbYearTo = '';
  let imdbGenre = '';
  let imdbMinRating = '';
  let imdbMinVotes = '';
  let imdbRuntimeMin = '';
  let imdbRuntimeMax = '';
  let imdbHideTracked = false;
  let imdbSort: 'wr' | 'votes' | 'rating' | 'year' | 'title' | 'runtime' = 'wr';
  let imdbSortDir: 'desc' | 'asc' = 'desc';

  // Pagination & Loading
  let nextCursor: string | null = null;
  let loading = false;
  let loadingMore = false;
  let error: string | null = null;
  let actionMessage: { text: string; type: 'success' | 'error' } | null = null;
  let addingTconst: string | null = null;
  let activeRequestId = 0;
  let restoredFromSnapshot = false;

  export const snapshot = {
    capture: () => ({
      mode,
      discoverSource,
      libraryStatus,
      libraryItems,
      tmdbItems,
      imdbItems,
      nextCursor,
      tmdbGenre,
      tmdbYearFrom,
      tmdbYearTo,
      tmdbMinRating,
      tmdbMinVotes,
      tmdbSortBy,
      tmdbSearchQuery,
      imdbSearchQuery,
      imdbTitleType,
      imdbYearFrom,
      imdbYearTo,
      imdbGenre,
      imdbMinRating,
      imdbMinVotes,
      imdbRuntimeMin,
      imdbRuntimeMax,
      imdbHideTracked,
      imdbSort,
      imdbSortDir
    }),
    restore: (val: any) => {
      restoredFromSnapshot = true;
      mode = val.mode;
      discoverSource = val.discoverSource;
      libraryStatus = val.libraryStatus;
      libraryItems = val.libraryItems;
      tmdbItems = val.tmdbItems;
      imdbItems = val.imdbItems;
      nextCursor = val.nextCursor;
      tmdbGenre = val.tmdbGenre;
      tmdbYearFrom = val.tmdbYearFrom;
      tmdbYearTo = val.tmdbYearTo;
      tmdbMinRating = val.tmdbMinRating;
      tmdbMinVotes = val.tmdbMinVotes;
      tmdbSortBy = val.tmdbSortBy;
      tmdbSearchQuery = val.tmdbSearchQuery;
      imdbSearchQuery = val.imdbSearchQuery;
      imdbTitleType = val.imdbTitleType;
      imdbYearFrom = val.imdbYearFrom;
      imdbYearTo = val.imdbYearTo;
      imdbGenre = val.imdbGenre;
      imdbMinRating = val.imdbMinRating;
      imdbMinVotes = val.imdbMinVotes;
      imdbRuntimeMin = val.imdbRuntimeMin;
      imdbRuntimeMax = val.imdbRuntimeMax;
      imdbHideTracked = val.imdbHideTracked;
      imdbSort = val.imdbSort;
      imdbSortDir = val.imdbSortDir;
    }
  };

  function syncUrl() {
    const params = new URLSearchParams();
    if (mode !== 'discover') params.set('tab', mode);
    if (mode === 'discover' && discoverSource !== 'tmdb') params.set('source', discoverSource);
    if (mode === 'library' && libraryStatus) params.set('status', libraryStatus);
    const qs = params.toString();
    const newUrl = qs ? `?${qs}` : window.location.pathname;
    if (window.location.search !== (qs ? `?${qs}` : '')) {
      goto(newUrl, { replaceState: true, noScroll: true, keepFocus: true });
    }
  }

  // Compute active filters count
  $: tmdbActiveFiltersCount =
    (tmdbGenre ? 1 : 0) +
    (tmdbYearFrom ? 1 : 0) +
    (tmdbYearTo ? 1 : 0) +
    (tmdbMinRating ? 1 : 0) +
    (tmdbMinVotes ? 1 : 0) +
    (tmdbSortBy !== 'popularity.desc' ? 1 : 0);

  $: imdbActiveFiltersCount =
    (imdbTitleType ? 1 : 0) +
    (imdbYearFrom ? 1 : 0) +
    (imdbYearTo ? 1 : 0) +
    (imdbGenre ? 1 : 0) +
    (imdbMinRating ? 1 : 0) +
    (imdbMinVotes ? 1 : 0) +
    (imdbRuntimeMin ? 1 : 0) +
    (imdbRuntimeMax ? 1 : 0) +
    (imdbHideTracked ? 1 : 0) +
    (imdbSort !== 'wr' || imdbSortDir !== 'desc' ? 1 : 0);

  async function fetchLibrary(reset = false) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset) {
      libraryItems = [];
      nextCursor = null;
    }

    const { data, error: apiErr } = await api.GET('/api/v1/library', {
      params: {
        query: {
          kind: section,
          status: libraryStatus || undefined,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;

    if (apiErr || !data) {
      error = 'Failed to load library items.';
    } else {
      libraryItems = reset ? data.items : [...libraryItems, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
  }

  async function fetchTmdb(reset = false) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset) {
      tmdbItems = [];
      nextCursor = null;
    }

    const trimmedQuery = tmdbSearchQuery.trim();
    const effectiveMode =
      mode === 'trending' ? 'trending' : trimmedQuery ? 'search' : 'discover';

    const path = section === 'movie' ? '/api/v1/movies' : '/api/v1/tv';
    const queryParams: Record<string, any> = {
      mode: effectiveMode,
      cursor: reset ? undefined : (nextCursor ?? undefined),
      q: effectiveMode === 'search' ? trimmedQuery : undefined
    };

    if (effectiveMode === 'discover') {
      if (tmdbGenre) queryParams.genre = tmdbGenre;
      if (tmdbYearFrom) queryParams.year_from = Number(tmdbYearFrom);
      if (tmdbYearTo) queryParams.year_to = Number(tmdbYearTo);
      if (tmdbMinRating) queryParams.min_rating = Number(tmdbMinRating);
      if (tmdbMinVotes) queryParams.min_votes = Number(tmdbMinVotes);
      if (tmdbSortBy) queryParams.sort_by = tmdbSortBy;
    }

    const { data, error: apiErr } = await (section === 'movie'
      ? api.GET('/api/v1/movies', { params: { query: queryParams as any } })
      : api.GET('/api/v1/tv', { params: { query: queryParams as any } }));

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;

    if (apiErr || !data) {
      error = `Failed to load ${sectionTitle.toLowerCase()}.`;
    } else {
      tmdbItems = reset ? data.items : [...tmdbItems, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
  }

  async function fetchImdb(reset = false) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset) {
      imdbItems = [];
      nextCursor = null;
    }

    const { data, error: apiErr } = await api.GET('/api/v1/imdb/{section}/discover', {
      params: {
        path: { section },
        query: {
          q: imdbSearchQuery.trim() || undefined,
          title_type: imdbTitleType || undefined,
          year_from: imdbYearFrom ? Number(imdbYearFrom) : undefined,
          year_to: imdbYearTo ? Number(imdbYearTo) : undefined,
          genre: imdbGenre ? [imdbGenre] : undefined,
          min_rating: imdbMinRating ? Number(imdbMinRating) : undefined,
          min_votes: imdbMinVotes ? Number(imdbMinVotes) : undefined,
          runtime_min: imdbRuntimeMin ? Number(imdbRuntimeMin) : undefined,
          runtime_max: imdbRuntimeMax ? Number(imdbRuntimeMax) : undefined,
          hide_tracked: imdbHideTracked || undefined,
          sort: imdbSort,
          sort_dir: imdbSortDir,
          limit: 24,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;

    if (apiErr || !data) {
      error = `Failed to load IMDb ${sectionTitle.toLowerCase()} catalog.`;
    } else {
      imdbItems = reset ? data.items : [...imdbItems, ...data.items];
      nextCursor = data.next_cursor ?? null;

      // Trigger lazy poster resolution for visible items missing posters
      resolveMissingPosters(data.items);
    }
  }

  async function resolveMissingPosters(itemsToCheck: ImdbDiscoverCardItem[]) {
    const missing = itemsToCheck
      .filter((item) => !item.poster_path || !item.tmdb_id)
      .map((i) => i.tconst);
    if (missing.length === 0) return;

    const { data } = await api.GET('/api/v1/imdb/posters', {
      params: {
        query: {
          tconst: missing.slice(0, 50),
          section
        }
      }
    });

    if (!data) return;

    // In-place reactive update of resolved posters and tmdb_ids
    imdbItems = imdbItems.map((item) => {
      const resolved = data.posters[item.tconst];
      if (resolved && (resolved.poster_path || resolved.tmdb_id)) {
        return {
          ...item,
          poster_path: resolved.poster_path ?? item.poster_path,
          tmdb_id: resolved.tmdb_id ?? item.tmdb_id
        };
      }
      return item;
    });
  }

  async function handleAddImdbToLibrary(tconst: string, status: 'plan_to_watch' | 'watching' | 'completed' = 'plan_to_watch') {
    addingTconst = tconst;
    actionMessage = null;

    const { data, error: apiErr } = await api.POST('/api/v1/imdb/{tconst}/library', {
      params: {
        path: { tconst },
        query: { section }
      },
      body: { status, section }
    });

    addingTconst = null;

    if (apiErr) {
      const detail = (apiErr as any)?.detail || 'Failed to add title to library.';
      actionMessage = { text: detail, type: 'error' };
    } else if (data) {
      actionMessage = {
        text: `Successfully added to library as "${status.replace(/_/g, ' ')}"`,
        type: 'success'
      };
      // Mark as tracked in place
      imdbItems = imdbItems.map((item) =>
        item.tconst === tconst
          ? { ...item, in_library: true, library_status: status }
          : item
      );
    }
  }

  function handleModeChange(newMode: 'library' | 'trending' | 'discover') {
    if (mode === newMode) return;
    mode = newMode;
    nextCursor = null;
    actionMessage = null;
    syncUrl();

    if (mode === 'library') {
      fetchLibrary(true);
    } else if (mode === 'trending') {
      fetchTmdb(true);
    } else {
      if (discoverSource === 'imdb') {
        fetchImdb(true);
      } else {
        fetchTmdb(true);
      }
    }
  }

  function handleSourceChange(newSource: 'tmdb' | 'imdb') {
    if (discoverSource === newSource) return;
    discoverSource = newSource;
    nextCursor = null;
    actionMessage = null;
    syncUrl();
    if (discoverSource === 'imdb') {
      fetchImdb(true);
    } else {
      fetchTmdb(true);
    }
  }

  function resetTmdbFilters() {
    tmdbGenre = '';
    tmdbYearFrom = '';
    tmdbYearTo = '';
    tmdbMinRating = '';
    tmdbMinVotes = '';
    tmdbSortBy = 'popularity.desc';
    fetchTmdb(true);
  }

  function resetImdbFilters() {
    imdbSearchQuery = '';
    imdbTitleType = '';
    imdbYearFrom = '';
    imdbYearTo = '';
    imdbGenre = '';
    imdbMinRating = '';
    imdbMinVotes = '';
    imdbRuntimeMin = '';
    imdbRuntimeMax = '';
    imdbHideTracked = false;
    imdbSort = 'wr';
    imdbSortDir = 'desc';
    fetchImdb(true);
  }

  onMount(() => {
    if (!restoredFromSnapshot) {
      const urlTab = $page.url.searchParams.get('tab');
      if (urlTab === 'library' || urlTab === 'trending' || urlTab === 'discover') {
        mode = urlTab;
      }
      const urlSource = $page.url.searchParams.get('source');
      if (urlSource === 'imdb' || urlSource === 'tmdb') {
        discoverSource = urlSource;
      }
      const urlStatus = $page.url.searchParams.get('status');
      if (urlStatus && ['watching', 'completed', 'plan_to_watch', 'dropped'].includes(urlStatus)) {
        libraryStatus = urlStatus as any;
      }

      if (mode === 'library') {
        fetchLibrary(true);
      } else if (mode === 'trending') {
        fetchTmdb(true);
      } else {
        if (discoverSource === 'imdb') {
          fetchImdb(true);
        } else {
          fetchTmdb(true);
        }
      }
    }
  });
</script>

<svelte:head>
  <title>{sectionTitle} — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <!-- Header & Mode Switcher -->
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-neutral-100">{sectionTitle}</h1>
      <p class="text-sm text-neutral-400 mt-1">{sectionDesc}</p>
    </div>

    <!-- Mode Selector Tabs -->
    <div class="flex items-center gap-1.5 p-1 rounded-xl bg-neutral-900 border border-neutral-800 self-start sm:self-auto">
      <button
        type="button"
        on:click={() => handleModeChange('library')}
        class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {mode === 'library'
          ? 'bg-indigo-600 text-white shadow'
          : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Library
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('trending')}
        class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {mode === 'trending'
          ? 'bg-indigo-600 text-white shadow'
          : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Weekly Trending
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('discover')}
        class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {mode === 'discover'
          ? 'bg-indigo-600 text-white shadow'
          : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Discover
      </button>
    </div>
  </div>

  <!-- Notification Banner -->
  {#if actionMessage}
    <div
      class="p-3.5 rounded-xl text-xs sm:text-sm font-medium flex items-center justify-between {actionMessage.type === 'success'
        ? 'bg-emerald-950/80 text-emerald-200 border border-emerald-800'
        : 'bg-rose-950/80 text-rose-200 border border-rose-800'}"
    >
      <span>{actionMessage.text}</span>
      <button
        type="button"
        on:click={() => (actionMessage = null)}
        class="text-neutral-400 hover:text-white ml-2 text-base leading-none"
      >
        &times;
      </button>
    </div>
  {/if}

  {#if mode === 'library'}
    <!-- Library Status Tabs -->
    <div class="flex flex-wrap items-center gap-2">
      {#each [
        { label: 'All', value: '' },
        { label: 'Watching', value: 'watching' },
        { label: 'Completed', value: 'completed' },
        { label: 'Plan to Watch', value: 'plan_to_watch' },
        { label: 'Dropped', value: 'dropped' }
      ] as opt}
        <button
          type="button"
          on:click={() => {
            libraryStatus = opt.value as any;
            fetchLibrary(true);
          }}
          class="px-3 py-1 rounded-lg text-xs font-medium transition-colors {libraryStatus === opt.value
            ? 'bg-neutral-800 text-white border border-neutral-700'
            : 'text-neutral-400 hover:text-neutral-200 bg-neutral-950 border border-neutral-900'}"
        >
          {opt.label}
        </button>
      {/each}
    </div>

    <!-- Library Grid -->
    {#if loading && libraryItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4 animate-pulse">
        {#each Array(12) as _}
          <div class="aspect-[2/3] rounded-xl bg-neutral-900 border border-neutral-800"></div>
        {/each}
      </div>
    {:else if error}
      <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 text-center">
        <p class="text-sm text-rose-400">{error}</p>
        <button
          type="button"
          on:click={() => fetchLibrary(true)}
          class="mt-3 px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
        >
          Try Again
        </button>
      </div>
    {:else if libraryItems.length === 0}
      <div class="p-12 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
        <p class="text-sm font-medium">No {sectionTitle.toLowerCase()} found in library.</p>
        <button
          type="button"
          on:click={() => handleModeChange('discover')}
          class="mt-4 px-4 py-2 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-500"
        >
          Explore Discover
        </button>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
        {#each libraryItems as item (item.media_id)}
          <MediaCard
            mediaId={item.media_id}
            kind={item.kind}
            title={item.title ?? 'Untitled'}
            releaseYear={item.release_year ?? null}
            posterPath={item.poster_path ?? null}
            tmdbId={item.tmdb_id ?? null}
            anilistId={item.anilist_id ?? null}
            status={item.status}
            rating={item.title_rating ?? null}
            isAdult={item.is_adult ?? false}
            episodesWatched={item.episodes_watched}
            totalEpisodes={item.total_episodes ?? null}
            nextEpisode={item.next_episode ?? null}
          />
        {/each}
      </div>

      {#if nextCursor}
        <div class="flex justify-center pt-4">
          <button
            type="button"
            on:click={() => fetchLibrary(false)}
            disabled={loadingMore}
            class="px-5 py-2.5 rounded-xl text-xs font-semibold bg-neutral-900 border border-neutral-800 hover:border-neutral-700 text-neutral-200 disabled:opacity-50"
          >
            {loadingMore ? 'Loading...' : 'Load More'}
          </button>
        </div>
      {/if}
    {/if}

  {:else if mode === 'trending'}
    <!-- Trending Subtitle -->
    <div class="flex items-center justify-between">
      <h2 class="text-sm font-semibold text-neutral-300">TMDB Weekly Trending</h2>
      <span class="text-xs text-neutral-500">Updated weekly</span>
    </div>

    <!-- TMDB Items Grid -->
    {#if loading && tmdbItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4 animate-pulse">
        {#each Array(12) as _}
          <div class="aspect-[2/3] rounded-xl bg-neutral-900 border border-neutral-800"></div>
        {/each}
      </div>
    {:else if error}
      <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 text-center">
        <p class="text-sm text-rose-400">{error}</p>
        <button
          type="button"
          on:click={() => fetchTmdb(true)}
          class="mt-3 px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
        >
          Try Again
        </button>
      </div>
    {:else if tmdbItems.length === 0}
      <div class="p-12 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
        <p class="text-sm">No trending items available.</p>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
        {#each tmdbItems as item (item.tmdb_id)}
          <MediaCard
            kind={section}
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

      {#if nextCursor}
        <div class="flex justify-center pt-4">
          <button
            type="button"
            on:click={() => fetchTmdb(false)}
            disabled={loadingMore}
            class="px-5 py-2.5 rounded-xl text-xs font-semibold bg-neutral-900 border border-neutral-800 hover:border-neutral-700 text-neutral-200 disabled:opacity-50"
          >
            {loadingMore ? 'Loading...' : 'Load More'}
          </button>
        </div>
      {/if}
    {/if}

  {:else if mode === 'discover'}
    <!-- Source Switcher (D-8, D-9) -->
    <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 p-3 rounded-xl bg-neutral-950 border border-neutral-800/80">
      <div class="flex items-center gap-2">
        <span class="text-xs font-medium text-neutral-400">Catalog Source:</span>
        <div class="inline-flex rounded-lg bg-neutral-900 p-0.5 border border-neutral-800">
          <button
            type="button"
            on:click={() => handleSourceChange('tmdb')}
            class="px-3 py-1 rounded-md text-xs font-semibold transition-colors {discoverSource === 'tmdb'
              ? 'bg-indigo-600 text-white'
              : 'text-neutral-400 hover:text-neutral-200'}"
          >
            TMDB (Live Discover)
          </button>
          <button
            type="button"
            on:click={() => handleSourceChange('imdb')}
            class="px-3 py-1 rounded-md text-xs font-semibold transition-colors {discoverSource === 'imdb'
              ? 'bg-amber-600 text-white'
              : 'text-neutral-400 hover:text-neutral-200'}"
          >
            IMDb (Local Catalog)
          </button>
        </div>
      </div>

      <span class="text-[11px] text-neutral-500">
        {#if discoverSource === 'tmdb'}
          Live upstream search & live filters with anime segregation
        {:else}
          Offline PostgreSQL catalog with weighted ratings & keyset pagination
        {/if}
      </span>
    </div>

    {#if discoverSource === 'tmdb'}
      <!-- TMDB Search Bar & Filters -->
      <div class="space-y-4">
        <div class="relative">
          <input
            type="text"
            bind:value={tmdbSearchQuery}
            on:keydown={(e) => e.key === 'Enter' && fetchTmdb(true)}
            placeholder="Search live TMDB {sectionTitle.toLowerCase()}..."
            class="w-full px-4 py-2.5 rounded-xl bg-neutral-900 border border-neutral-800 text-sm text-neutral-100 placeholder-neutral-500 focus:outline-none focus:border-indigo-500"
          />
          <button
            type="button"
            on:click={() => fetchTmdb(true)}
            class="absolute right-2.5 top-2.5 px-3 py-1 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-500"
          >
            Search
          </button>
        </div>

        <!-- TMDB Filter Panel -->
        <FilterPanel
          activeCount={tmdbActiveFiltersCount}
          on:apply={() => fetchTmdb(true)}
          on:reset={resetTmdbFilters}
        >
          <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
            <div>
              <label for="tmdb-genre" class="block text-[11px] font-medium text-neutral-400 mb-1">Genre</label>
              <input
                id="tmdb-genre"
                type="text"
                bind:value={tmdbGenre}
                placeholder="e.g. Drama, Sci-Fi"
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              />
            </div>
            <div>
              <label for="tmdb-year-from" class="block text-[11px] font-medium text-neutral-400 mb-1">Year From</label>
              <input
                id="tmdb-year-from"
                type="number"
                bind:value={tmdbYearFrom}
                placeholder="e.g. 2000"
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              />
            </div>
            <div>
              <label for="tmdb-year-to" class="block text-[11px] font-medium text-neutral-400 mb-1">Year To</label>
              <input
                id="tmdb-year-to"
                type="number"
                bind:value={tmdbYearTo}
                placeholder="e.g. 2026"
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              />
            </div>
            <div>
              <label for="tmdb-min-rating" class="block text-[11px] font-medium text-neutral-400 mb-1">Min Rating (0-10)</label>
              <input
                id="tmdb-min-rating"
                type="number"
                step="0.1"
                min="0"
                max="10"
                bind:value={tmdbMinRating}
                placeholder="e.g. 7.5"
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              />
            </div>
            <div>
              <label for="tmdb-min-votes" class="block text-[11px] font-medium text-neutral-400 mb-1">Min Votes</label>
              <input
                id="tmdb-min-votes"
                type="number"
                bind:value={tmdbMinVotes}
                placeholder="e.g. 500"
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              />
            </div>
            <div>
              <label for="tmdb-sort" class="block text-[11px] font-medium text-neutral-400 mb-1">Sort By</label>
              <select
                id="tmdb-sort"
                bind:value={tmdbSortBy}
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              >
                <option value="popularity.desc">Popularity</option>
                <option value="vote_average.desc">Rating</option>
                <option value={section === 'movie' ? 'primary_release_date.desc' : 'first_air_date.desc'}>
                  Release Date
                </option>
              </select>
            </div>
          </div>
        </FilterPanel>
      </div>

      <!-- TMDB Results Grid -->
      {#if loading && tmdbItems.length === 0}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4 animate-pulse">
          {#each Array(12) as _}
            <div class="aspect-[2/3] rounded-xl bg-neutral-900 border border-neutral-800"></div>
          {/each}
        </div>
      {:else if error}
        <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 text-center">
          <p class="text-sm text-rose-400">{error}</p>
          <button
            type="button"
            on:click={() => fetchTmdb(true)}
            class="mt-3 px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
          >
            Try Again
          </button>
        </div>
      {:else if tmdbItems.length === 0}
        <div class="p-12 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
          <p class="text-sm">No items match your query or filters.</p>
        </div>
      {:else}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each tmdbItems as item (item.tmdb_id)}
            <MediaCard
              kind={section}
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

        {#if nextCursor}
          <div class="flex justify-center pt-4">
            <button
              type="button"
              on:click={() => fetchTmdb(false)}
              disabled={loadingMore}
              class="px-5 py-2.5 rounded-xl text-xs font-semibold bg-neutral-900 border border-neutral-800 hover:border-neutral-700 text-neutral-200 disabled:opacity-50"
            >
              {loadingMore ? 'Loading...' : 'Load More'}
            </button>
          </div>
        {/if}
      {/if}

    {:else}
      <!-- IMDb Local Discover Search & Filters -->
      <div class="space-y-4">
        <div class="relative">
          <input
            type="text"
            bind:value={imdbSearchQuery}
            on:keydown={(e) => e.key === 'Enter' && fetchImdb(true)}
            placeholder="Search IMDb local catalog by title or keywords..."
            class="w-full px-4 py-2.5 rounded-xl bg-neutral-900 border border-neutral-800 text-sm text-neutral-100 placeholder-neutral-500 focus:outline-none focus:border-amber-500"
          />
          <button
            type="button"
            on:click={() => fetchImdb(true)}
            class="absolute right-2.5 top-2.5 px-3 py-1 rounded-lg text-xs font-semibold bg-amber-600 text-white hover:bg-amber-500"
          >
            Search
          </button>
        </div>

        <!-- IMDb Filter Panel -->
        <FilterPanel
          activeCount={imdbActiveFiltersCount}
          on:apply={() => fetchImdb(true)}
          on:reset={resetImdbFilters}
        >
          <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
            <div>
              <label for="imdb-sort" class="block text-[11px] font-medium text-neutral-400 mb-1">Sort Field</label>
              <select
                id="imdb-sort"
                bind:value={imdbSort}
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              >
                <option value="wr">Weighted Rating (WR)</option>
                <option value="votes">Votes Count</option>
                <option value="rating">Raw Rating</option>
                <option value="year">Release Year</option>
                <option value="title">Title</option>
                <option value="runtime">Runtime (min)</option>
              </select>
            </div>

            <div>
              <label for="imdb-sort-dir" class="block text-[11px] font-medium text-neutral-400 mb-1">Sort Direction</label>
              <select
                id="imdb-sort-dir"
                bind:value={imdbSortDir}
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              >
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </select>
            </div>

            <div>
              <label for="imdb-title-type" class="block text-[11px] font-medium text-neutral-400 mb-1">Title Type</label>
              <select
                id="imdb-title-type"
                bind:value={imdbTitleType}
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              >
                <option value="">All Types</option>
                {#if section === 'movie'}
                  <option value="movie">Movie</option>
                  <option value="tvMovie">TV Movie</option>
                  <option value="short">Short Film</option>
                  <option value="tvSpecial">TV Special</option>
                {:else}
                  <option value="tvSeries">TV Series</option>
                  <option value="tvMiniSeries">TV Mini-Series</option>
                {/if}
              </select>
            </div>

            <div>
              <label for="imdb-genre" class="block text-[11px] font-medium text-neutral-400 mb-1">Genre</label>
              <input
                id="imdb-genre"
                type="text"
                bind:value={imdbGenre}
                placeholder="e.g. Drama, Thriller"
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              />
            </div>

            <div>
              <label for="imdb-year-from" class="block text-[11px] font-medium text-neutral-400 mb-1">Year Range</label>
              <div class="flex items-center gap-1.5">
                <input
                  id="imdb-year-from"
                  type="number"
                  bind:value={imdbYearFrom}
                  placeholder="From"
                  class="w-1/2 px-2 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
                />
                <span class="text-neutral-500 text-xs">–</span>
                <input
                  id="imdb-year-to"
                  type="number"
                  bind:value={imdbYearTo}
                  placeholder="To"
                  class="w-1/2 px-2 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
                />
              </div>
            </div>

            <div>
              <label for="imdb-runtime-min" class="block text-[11px] font-medium text-neutral-400 mb-1">Runtime (min)</label>
              <div class="flex items-center gap-1.5">
                <input
                  id="imdb-runtime-min"
                  type="number"
                  bind:value={imdbRuntimeMin}
                  placeholder="Min"
                  class="w-1/2 px-2 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
                />
                <span class="text-neutral-500 text-xs">–</span>
                <input
                  id="imdb-runtime-max"
                  type="number"
                  bind:value={imdbRuntimeMax}
                  placeholder="Max"
                  class="w-1/2 px-2 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
                />
              </div>
            </div>

            <div>
              <label for="imdb-min-rating" class="block text-[11px] font-medium text-neutral-400 mb-1">Min Rating / Votes</label>
              <div class="flex items-center gap-1.5">
                <input
                  id="imdb-min-rating"
                  type="number"
                  step="0.1"
                  min="0"
                  max="10"
                  bind:value={imdbMinRating}
                  placeholder="★ 7.0"
                  class="w-1/2 px-2 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
                />
                <input
                  id="imdb-min-votes"
                  type="number"
                  bind:value={imdbMinVotes}
                  placeholder="Votes"
                  class="w-1/2 px-2 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
                />
              </div>
            </div>

            <div class="flex items-end pb-1.5">
              <label class="flex items-center gap-2 cursor-pointer text-xs text-neutral-300">
                <input
                  type="checkbox"
                  bind:checked={imdbHideTracked}
                  class="rounded bg-neutral-950 border-neutral-800 text-amber-600 focus:ring-0"
                />
                <span>Hide Tracked / Library</span>
              </label>
            </div>
          </div>
        </FilterPanel>
      </div>

      <!-- IMDb Results Grid -->
      {#if loading && imdbItems.length === 0}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4 animate-pulse">
          {#each Array(12) as _}
            <div class="aspect-[2/3] rounded-xl bg-neutral-900 border border-neutral-800"></div>
          {/each}
        </div>
      {:else if error}
        <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 text-center">
          <p class="text-sm text-rose-400">{error}</p>
          <button
            type="button"
            on:click={() => fetchImdb(true)}
            class="mt-3 px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
          >
            Try Again
          </button>
        </div>
      {:else if imdbItems.length === 0}
        <div class="p-12 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
          <p class="text-sm">No IMDb titles found matching your search criteria.</p>
        </div>
      {:else}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each imdbItems as item (item.tconst)}
            <div class="relative flex flex-col justify-between group">
              <MediaCard
                kind={section}
                title={item.primary_title}
                releaseYear={item.start_year ?? null}
                posterPath={item.poster_path ?? null}
                tmdbId={item.tmdb_id ?? null}
                imdbRating={item.rating}
                status={item.library_status || (item.in_library ? 'In Library' : null)}
                tconst={item.tconst}
                isAdult={item.is_adult}
              />
              <div class="mt-2 flex items-center gap-1.5">
                {#if !item.in_library}
                  <button
                    type="button"
                    on:click={() => handleAddImdbToLibrary(item.tconst, 'plan_to_watch')}
                    disabled={addingTconst === item.tconst}
                    class="w-full py-1.5 rounded-xl text-xs font-semibold bg-neutral-900 border border-neutral-800 hover:border-amber-500/50 hover:bg-neutral-800 text-neutral-200 transition-all flex items-center justify-center gap-1.5 shadow-sm active:scale-[0.98]"
                  >
                    {#if addingTconst === item.tconst}
                      <span class="animate-spin text-xs">⟳</span>
                      <span>Adding...</span>
                    {:else}
                      <span class="text-amber-400 font-bold">+</span>
                      <span>Plan to Watch</span>
                    {/if}
                  </button>
                {:else}
                  <div class="w-full text-center py-1 text-[11px] font-medium text-emerald-400 bg-emerald-950/40 rounded-xl border border-emerald-900/40">
                    Tracked ({item.library_status?.replace(/_/g, ' ') || 'Saved'})
                  </div>
                {/if}
              </div>
            </div>
          {/each}
        </div>

        {#if nextCursor}
          <div class="flex justify-center pt-4">
            <button
              type="button"
              on:click={() => fetchImdb(false)}
              disabled={loadingMore}
              class="px-5 py-2.5 rounded-xl text-xs font-semibold bg-neutral-900 border border-neutral-800 hover:border-neutral-700 text-neutral-200 disabled:opacity-50"
            >
              {loadingMore ? 'Loading...' : 'Load More IMDb Titles'}
            </button>
          </div>
        {/if}
      {/if}
    {/if}
  {/if}
</section>
