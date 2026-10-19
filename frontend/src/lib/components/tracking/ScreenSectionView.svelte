<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type ScreenCardItem,
    type LibraryEntryResponse,
    type ImdbDiscoverCardItem,
    type ImdbPosterItem,
    type ForYouItem
  } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import NotInterestedButton from '$lib/components/tracking/NotInterestedButton.svelte';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';
  import RangeSlider from '$lib/components/tracking/RangeSlider.svelte';
  import { getDiscoverState, saveDiscoverState, clearOtherSections } from '$lib/stores/discoverState';

  export let section: 'movie' | 'tv';

  const sectionTitle = section === 'movie' ? 'Movies' : 'TV Shows';
  const sectionDesc =
    section === 'movie'
      ? 'Browse, track, and discover movies with dual TMDB live and IMDb local catalogs.'
      : 'Browse, track, and discover television series with dual TMDB live and IMDb local catalogs.';

  // Modes: library | for-you | trending | discover
  let mode: 'library' | 'for-you' | 'trending' | 'discover' = 'discover';

  // For You state (M6)
  let forYouItems: ForYouItem[] = [];
  let forYouMode: 'personal' | 'starter' = 'personal';
  let forYouDegraded = false;
  let forYouSeedsUsed = 0;
  let forYouLoading = false;
  let forYouError: string | null = null;

  // Discover Source: tmdb (Live) | imdb (Local Catalog)
  let discoverSource: 'tmdb' | 'imdb' = 'tmdb';

  // Library state
  let libraryStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | '' = '';
  let libraryItems: LibraryEntryResponse[] = [];

  // Hide Statuses filter
  let hiddenStatuses: string[] = [];

  const STATUS_PILLS = [
    { id: 'watching', label: 'Watching' },
    { id: 'completed', label: 'Completed' },
    { id: 'plan_to_watch', label: 'Plan to Watch' },
    { id: 'dropped', label: 'Dropped' }
  ];

  const MOVIE_GENRES = [
    'Action',
    'Adventure',
    'Animation',
    'Comedy',
    'Crime',
    'Documentary',
    'Drama',
    'Family',
    'Fantasy',
    'History',
    'Horror',
    'Music',
    'Mystery',
    'Romance',
    'Science Fiction',
    'Thriller',
    'War',
    'Western'
  ];

  const TV_GENRES = [
    'Action & Adventure',
    'Animation',
    'Comedy',
    'Crime',
    'Documentary',
    'Drama',
    'Family',
    'Kids',
    'Mystery',
    'News',
    'Reality',
    'Sci-Fi & Fantasy',
    'Soap',
    'Talk',
    'War & Politics',
    'Western'
  ];

  $: availableGenres = section === 'movie' ? MOVIE_GENRES : TV_GENRES;

  // TMDB state
  let tmdbItems: ScreenCardItem[] = [];
  let tmdbSelectedGenres: string[] = [];
  let tmdbYearFrom: number = 1900;
  let tmdbYearTo: number = 2027;
  let tmdbRuntimeMin: number = 0;
  let tmdbRuntimeMax: number = 300;
  let tmdbMinRating = '';
  let tmdbMinVotes = '';
  let tmdbSortBy = 'popularity.desc';
  let tmdbSearchQuery = '';

  // IMDb state
  let imdbItems: ImdbDiscoverCardItem[] = [];
  let imdbSearchQuery = '';
  let imdbTitleType = '';
  let imdbSelectedGenres: string[] = [];
  let imdbYearFrom: number = 1900;
  let imdbYearTo: number = 2027;
  let imdbRuntimeMin: number = 0;
  let imdbRuntimeMax: number = 300;
  let imdbMinRating = '';
  let imdbMinVotes = '';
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
  let restoredFromStorage = false;

  function toggleTmdbGenre(g: string) {
    if (tmdbSelectedGenres.includes(g)) {
      tmdbSelectedGenres = tmdbSelectedGenres.filter((item) => item !== g);
    } else {
      tmdbSelectedGenres = [...tmdbSelectedGenres, g];
    }
  }

  function toggleImdbGenre(g: string) {
    if (imdbSelectedGenres.includes(g)) {
      imdbSelectedGenres = imdbSelectedGenres.filter((item) => item !== g);
    } else {
      imdbSelectedGenres = [...imdbSelectedGenres, g];
    }
  }

  function toggleHideStatus(s: string) {
    if (hiddenStatuses.includes(s)) {
      hiddenStatuses = hiddenStatuses.filter((item) => item !== s);
    } else {
      hiddenStatuses = [...hiddenStatuses, s];
    }
    if (mode === 'trending') {
      fetchTmdb(true);
    } else if (mode === 'discover') {
      if (discoverSource === 'imdb') {
        fetchImdb(true);
      } else {
        fetchTmdb(true);
      }
    }
  }

  function persistCurrentState() {
    saveDiscoverState(section, {
      mode,
      discoverSource,
      libraryStatus,
      query: discoverSource === 'tmdb' ? tmdbSearchQuery : imdbSearchQuery,
      selectedGenres: discoverSource === 'tmdb' ? tmdbSelectedGenres : imdbSelectedGenres,
      yearFrom: discoverSource === 'tmdb' ? tmdbYearFrom : imdbYearFrom,
      yearTo: discoverSource === 'tmdb' ? tmdbYearTo : imdbYearTo,
      runtimeMin: discoverSource === 'tmdb' ? tmdbRuntimeMin : imdbRuntimeMin,
      runtimeMax: discoverSource === 'tmdb' ? tmdbRuntimeMax : imdbRuntimeMax,
      minRating: discoverSource === 'tmdb' ? (tmdbMinRating ? Number(tmdbMinRating) : null) : (imdbMinRating ? Number(imdbMinRating) : null),
      minVotes: discoverSource === 'tmdb' ? (tmdbMinVotes ? Number(tmdbMinVotes) : null) : (imdbMinVotes ? Number(imdbMinVotes) : null),
      hiddenStatuses,
      sortBy: discoverSource === 'tmdb' ? tmdbSortBy : imdbSort,
      sortDir: discoverSource === 'tmdb' ? 'desc' : imdbSortDir,
      items: mode === 'trending' ? tmdbItems : discoverSource === 'tmdb' ? tmdbItems : imdbItems,
      tmdbItems,
      imdbItems,
      cursor: nextCursor
    });
  }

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

  $: tmdbActiveFiltersCount =
    tmdbSelectedGenres.length +
    (tmdbYearFrom !== 1900 || tmdbYearTo !== 2027 ? 1 : 0) +
    (tmdbRuntimeMin !== 0 || tmdbRuntimeMax !== 300 ? 1 : 0) +
    (tmdbMinRating ? 1 : 0) +
    (tmdbMinVotes ? 1 : 0) +
    (hiddenStatuses.length > 0 ? 1 : 0) +
    (tmdbSortBy !== 'popularity.desc' ? 1 : 0);

  $: imdbActiveFiltersCount =
    (imdbTitleType ? 1 : 0) +
    (imdbYearFrom !== 1900 || imdbYearTo !== 2027 ? 1 : 0) +
    imdbSelectedGenres.length +
    (imdbMinRating ? 1 : 0) +
    (imdbMinVotes ? 1 : 0) +
    (imdbRuntimeMin !== 0 || imdbRuntimeMax !== 300 ? 1 : 0) +
    (imdbHideTracked || hiddenStatuses.length > 0 ? 1 : 0) +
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

    const queryParams: Record<string, any> = {
      mode: effectiveMode,
      cursor: reset ? undefined : (nextCursor ?? undefined),
      q: effectiveMode === 'search' ? trimmedQuery : undefined,
      exclude_status: hiddenStatuses.length > 0 ? hiddenStatuses : undefined
    };

    if (effectiveMode === 'discover') {
      if (tmdbSelectedGenres.length > 0) queryParams.genre = tmdbSelectedGenres;
      if (tmdbYearFrom !== 1900) queryParams.year_from = tmdbYearFrom;
      if (tmdbYearTo !== 2027) queryParams.year_to = tmdbYearTo;
      if (tmdbRuntimeMin !== 0) queryParams.runtime_min = tmdbRuntimeMin;
      if (tmdbRuntimeMax !== 300) queryParams.runtime_max = tmdbRuntimeMax;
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
      persistCurrentState();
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
          year_from: imdbYearFrom !== 1900 ? imdbYearFrom : undefined,
          year_to: imdbYearTo !== 2027 ? imdbYearTo : undefined,
          genre: imdbSelectedGenres.length > 0 ? imdbSelectedGenres : undefined,
          min_rating: imdbMinRating ? Number(imdbMinRating) : undefined,
          min_votes: imdbMinVotes ? Number(imdbMinVotes) : undefined,
          runtime_min: imdbRuntimeMin !== 0 ? imdbRuntimeMin : undefined,
          runtime_max: imdbRuntimeMax !== 300 ? imdbRuntimeMax : undefined,
          hide_tracked: imdbHideTracked || undefined,
          exclude_status: hiddenStatuses.length > 0 ? hiddenStatuses : undefined,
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
      persistCurrentState();

      // Resolve posters for unmapped items
      const missingTconsts = (reset ? data.items : data.items)
        .filter((it) => !it.poster_path)
        .map((it) => it.tconst)
        .slice(0, 50);

      if (missingTconsts.length > 0) {
        resolvePostersBatch(missingTconsts);
      }
    }
  }

  async function resolvePostersBatch(tconsts: string[]) {
    try {
      const { data } = await api.GET('/api/v1/imdb/posters', {
        params: { query: { tconst: tconsts, section } }
      });
      if (data && data.posters) {
        const pMap = data.posters as Record<string, ImdbPosterItem>;
        imdbItems = imdbItems.map((item) => {
          if (pMap[item.tconst]?.poster_path) {
            return {
              ...item,
              poster_path: pMap[item.tconst].poster_path,
              tmdb_id: pMap[item.tconst].tmdb_id ?? item.tmdb_id
            };
          }
          return item;
        });
        persistCurrentState();
      }
    } catch {
      // Non-blocking poster resolution
    }
  }

  async function handleAddImdbToLibrary(tconst: string) {
    addingTconst = tconst;
    actionMessage = null;
    try {
      const { data, response } = await api.POST('/api/v1/imdb/{tconst}/library', {
        params: { path: { tconst } },
        body: { status: 'plan_to_watch' }
      });
      if (response.ok && data) {
        actionMessage = { text: 'Title added to library (Plan to Watch).', type: 'success' };
        imdbItems = imdbItems.map((it) =>
          it.tconst === tconst ? { ...it, in_library: true, library_status: 'plan_to_watch' } : it
        );
      } else {
        actionMessage = { text: 'Could not add title to library.', type: 'error' };
      }
    } catch {
      actionMessage = { text: 'Network error while adding title.', type: 'error' };
    } finally {
      addingTconst = null;
    }
  }

  async function fetchForYou() {
    const reqId = ++activeRequestId;
    forYouLoading = true;
    forYouError = null;

    try {
      const res = await api.GET('/api/v1/{section}/for-you', {
        params: { path: { section } }
      });

      if (reqId !== activeRequestId) return;

      if (res.error || !res.data) {
        forYouError = 'Failed to load recommendations.';
        forYouItems = [];
      } else {
        forYouItems = res.data.items ?? [];
        forYouMode = res.data.mode;
        forYouDegraded = res.data.degraded;
        forYouSeedsUsed = res.data.seeds_used;
      }
    } catch {
      if (reqId === activeRequestId) {
        forYouError = 'An unexpected error occurred while fetching recommendations.';
        forYouItems = [];
      }
    } finally {
      if (reqId === activeRequestId) {
        forYouLoading = false;
      }
    }
  }

  function handleDismissForYou(item: ForYouItem) {
    forYouItems = forYouItems.filter((i) => {
      if (item.media_id && i.media_id === item.media_id) return false;
      if (item.tmdb_id && i.tmdb_id === item.tmdb_id) return false;
      return true;
    });
  }

  function handleModeChange(newMode: 'library' | 'for-you' | 'trending' | 'discover') {
    if (mode === newMode) return;
    mode = newMode;
    nextCursor = null;
    error = null;
    syncUrl();

    if (mode === 'library') {
      fetchLibrary(true);
    } else if (mode === 'for-you') {
      fetchForYou();
    } else if (mode === 'trending') {
      fetchTmdb(true);
    } else {
      if (discoverSource === 'imdb') {
        fetchImdb(true);
      } else {
        fetchTmdb(true);
      }
    }
    persistCurrentState();
  }

  function handleSourceChange(newSource: 'tmdb' | 'imdb') {
    if (discoverSource === newSource) return;
    discoverSource = newSource;
    nextCursor = null;
    error = null;
    syncUrl();

    if (discoverSource === 'imdb') {
      fetchImdb(true);
    } else {
      fetchTmdb(true);
    }
    persistCurrentState();
  }

  function resetTmdbFilters() {
    tmdbSelectedGenres = [];
    tmdbYearFrom = 1900;
    tmdbYearTo = 2027;
    tmdbRuntimeMin = 0;
    tmdbRuntimeMax = 300;
    tmdbMinRating = '';
    tmdbMinVotes = '';
    tmdbSortBy = 'popularity.desc';
    hiddenStatuses = [];
    fetchTmdb(true);
  }

  function resetImdbFilters() {
    imdbTitleType = '';
    imdbSelectedGenres = [];
    imdbYearFrom = 1900;
    imdbYearTo = 2027;
    imdbRuntimeMin = 0;
    imdbRuntimeMax = 300;
    imdbMinRating = '';
    imdbMinVotes = '';
    imdbHideTracked = false;
    hiddenStatuses = [];
    imdbSort = 'wr';
    imdbSortDir = 'desc';
    fetchImdb(true);
  }

  onMount(() => {
    clearOtherSections(section);
    const saved = getDiscoverState(section);
    if (saved) {
      restoredFromStorage = true;
      if (saved.mode === 'library' || saved.mode === 'for-you' || saved.mode === 'trending' || saved.mode === 'discover') {
        mode = saved.mode as any;
      }
      if (saved.discoverSource === 'imdb' || saved.discoverSource === 'tmdb') {
        discoverSource = saved.discoverSource;
      }
      if (saved.libraryStatus !== undefined) {
        libraryStatus = saved.libraryStatus as any;
      }
      hiddenStatuses = saved.hiddenStatuses || [];
      if (saved.tmdbItems) tmdbItems = saved.tmdbItems;
      if (saved.imdbItems) imdbItems = saved.imdbItems;
      if (saved.mode === 'for-you') {
        fetchForYou();
      } else if (saved.mode === 'trending') {
        tmdbItems = saved.items || [];
      } else if (saved.mode === 'library') {
        fetchLibrary(true);
      } else if (discoverSource === 'tmdb') {
        tmdbSearchQuery = saved.query || '';
        tmdbSelectedGenres = saved.selectedGenres || [];
        if (saved.yearFrom != null) tmdbYearFrom = saved.yearFrom;
        if (saved.yearTo != null) tmdbYearTo = saved.yearTo;
        if (saved.runtimeMin != null) tmdbRuntimeMin = saved.runtimeMin;
        if (saved.runtimeMax != null) tmdbRuntimeMax = saved.runtimeMax;
        if (saved.minRating != null) tmdbMinRating = String(saved.minRating);
        if (saved.minVotes != null) tmdbMinVotes = String(saved.minVotes);
        if (saved.sortBy) tmdbSortBy = saved.sortBy;
        tmdbItems = saved.tmdbItems || saved.items || [];
      } else {
        imdbSearchQuery = saved.query || '';
        imdbSelectedGenres = saved.selectedGenres || [];
        if (saved.yearFrom != null) imdbYearFrom = saved.yearFrom;
        if (saved.yearTo != null) imdbYearTo = saved.yearTo;
        if (saved.runtimeMin != null) imdbRuntimeMin = saved.runtimeMin;
        if (saved.runtimeMax != null) imdbRuntimeMax = saved.runtimeMax;
        if (saved.minRating != null) imdbMinRating = String(saved.minRating);
        if (saved.minVotes != null) imdbMinVotes = String(saved.minVotes);
        if (saved.sortBy) imdbSort = saved.sortBy as any;
        if (saved.sortDir) imdbSortDir = saved.sortDir;
        imdbItems = saved.imdbItems || saved.items || [];
      }
      nextCursor = saved.cursor || null;
    }

    if (!restoredFromStorage || (mode === 'for-you' && forYouItems.length === 0) || (mode === 'trending' && tmdbItems.length === 0) || (mode === 'discover' && (discoverSource === 'tmdb' ? tmdbItems.length === 0 : imdbItems.length === 0)) || (mode === 'library' && libraryItems.length === 0)) {
      const urlTab = $page.url.searchParams.get('tab');
      if (urlTab === 'library' || urlTab === 'for-you' || urlTab === 'trending' || urlTab === 'discover') {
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
      } else if (mode === 'for-you') {
        fetchForYou();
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
        on:click={() => handleModeChange('for-you')}
        class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {mode === 'for-you'
          ? 'bg-indigo-600 text-white shadow'
          : 'text-neutral-400 hover:text-neutral-200'}"
      >
        For You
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

  <!-- Hide Statuses Filter (for Trending & Discover) -->
  {#if mode === 'trending' || mode === 'discover'}
    <div class="flex items-center gap-2 flex-wrap text-xs pt-1">
      <span class="text-neutral-400 font-medium">Hide from list:</span>
      {#each STATUS_PILLS as st}
        {@const isHidden = hiddenStatuses.includes(st.id)}
        <button
          type="button"
          on:click={() => toggleHideStatus(st.id)}
          class="px-2.5 py-1 rounded-lg border text-xs font-medium transition-all {isHidden
            ? 'bg-rose-500/20 text-rose-300 border-rose-500/40 shadow-sm'
            : 'bg-neutral-900/80 text-neutral-400 border-neutral-800 hover:text-neutral-200 hover:bg-neutral-800'}"
        >
          {isHidden ? `✕ ${st.label}` : st.label}
        </button>
      {/each}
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

    <!-- Library Grid (Larger cards, fewer in a row) -->
    {#if loading && libraryItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5 animate-pulse">
        {#each Array(10) as _}
          <div class="aspect-[2/3] rounded-2xl bg-neutral-900 border border-neutral-800"></div>
        {/each}
      </div>
    {:else if error}
      <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 text-center">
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
      <div class="p-12 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
        <p class="text-sm font-medium">No {sectionTitle.toLowerCase()} found in library.</p>
        <button
          type="button"
          on:click={() => handleModeChange('discover')}
          class="mt-4 px-4 py-2 rounded-xl text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-500 shadow"
        >
          Explore Discover
        </button>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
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

  {:else if mode === 'for-you'}
    <!-- For You Header / Badges / Alerts -->
    <div class="space-y-3">
      <!-- Degraded Notice Banner (D-11) -->
      {#if forYouDegraded}
        <div class="p-3.5 rounded-xl text-xs sm:text-sm font-medium bg-amber-950/60 border border-amber-800/80 text-amber-300 flex items-center justify-between shadow-sm">
          <div class="flex items-center gap-2">
            <span class="text-base">⚠️</span>
            <span>Recommendation source deadline reached (~3s timeout); showing partial recommendations ({forYouSeedsUsed} seed{forYouSeedsUsed === 1 ? '' : 's'} used). Results will refresh automatically.</span>
          </div>
          <button
            type="button"
            on:click={fetchForYou}
            class="px-2.5 py-1 rounded-lg bg-amber-900/60 hover:bg-amber-800 text-amber-200 text-xs shrink-0 ml-3 font-semibold transition-colors"
          >
            Refresh
          </button>
        </div>
      {/if}

      <!-- Starter Picks Callout Banner (D-12) -->
      {#if forYouMode === 'starter'}
        <div class="p-4 rounded-2xl bg-neutral-900/90 border border-indigo-900/40 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 shadow-inner">
          <div class="space-y-1">
            <div class="flex items-center gap-2">
              <span class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold bg-indigo-500/20 text-indigo-300 border border-indigo-500/30 uppercase tracking-wide">
                Starter Picks
              </span>
              <span class="text-xs font-semibold text-neutral-200">
                Rate a few titles to personalise
              </span>
            </div>
            <p class="text-xs text-neutral-400">
              Personalised recommendations require at least 3 rated titles (≥ 7) or completed entries. Showing top weekly trending titles tailored to your genre preferences.
            </p>
          </div>
          <a
            href="/settings"
            class="px-3 py-1.5 rounded-xl bg-neutral-800 hover:bg-neutral-700 text-neutral-200 text-xs font-medium shrink-0 self-start sm:self-center transition-colors"
          >
            Adjust Preferences &rarr;
          </a>
        </div>
      {:else}
        <div class="flex items-center justify-between text-xs text-neutral-400 border-b border-neutral-800/80 pb-2">
          <div class="flex items-center gap-2">
            <span class="text-sm font-semibold text-neutral-300">Recommended For You</span>
            <span class="px-2 py-0.5 rounded-full text-[10px] bg-emerald-500/15 text-emerald-400 border border-emerald-500/30 font-medium">
              Personalised ({forYouSeedsUsed} seed{forYouSeedsUsed === 1 ? '' : 's'})
            </span>
          </div>
          <a href="/settings" class="text-indigo-400 hover:text-indigo-300 transition-colors">
            Preferences &rarr;
          </a>
        </div>
      {/if}
    </div>

    <!-- For You Items Grid -->
    {#if forYouLoading && forYouItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5 animate-pulse">
        {#each Array(10) as _}
          <div class="aspect-[2/3] rounded-2xl bg-neutral-900 border border-neutral-800"></div>
        {/each}
      </div>
    {:else if forYouError}
      <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 text-center">
        <p class="text-sm text-rose-400">{forYouError}</p>
        <button
          type="button"
          on:click={fetchForYou}
          class="mt-3 px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
        >
          Try Again
        </button>
      </div>
    {:else if forYouItems.length === 0}
      <div class="p-12 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400 space-y-3">
        <p class="text-base font-semibold text-neutral-300">No recommendations available</p>
        <p class="text-xs text-neutral-500 max-w-md mx-auto">
          We couldn't find any recommendations matching your criteria. Try rating more titles (≥ 7) or adjusting your excluded genres and filters in Settings.
        </p>
        <div class="flex justify-center gap-3 pt-2">
          <button
            type="button"
            on:click={() => handleModeChange('trending')}
            class="px-4 py-2 rounded-xl text-xs font-semibold bg-neutral-800 hover:bg-neutral-700 text-neutral-200 transition-colors"
          >
            Browse Trending
          </button>
          <a
            href="/settings"
            class="px-4 py-2 rounded-xl text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white shadow transition-colors"
          >
            Preferences
          </a>
        </div>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
        {#each forYouItems as item (item.tmdb_id || item.media_id)}
          <div class="flex flex-col gap-2">
            <MediaCard
              kind={section}
              title={item.title}
              releaseYear={item.release_year ?? null}
              posterPath={item.poster_path ?? null}
              tmdbId={item.tmdb_id ?? null}
              tmdbRating={item.tmdb_vote_average ?? null}
              imdbRating={item.imdb_rating ?? null}
              isAdult={item.is_adult}
            />
            <div class="flex items-center justify-end">
              <NotInterestedButton
                kind={section}
                mediaId={item.media_id ? String(item.media_id) : null}
                tmdbId={item.tmdb_id ?? null}
                title={item.title}
                on:dismissed={() => handleDismissForYou(item)}
              />
            </div>
          </div>
        {/each}
      </div>
    {/if}

  {:else if mode === 'trending'}
    <!-- Trending Subtitle -->
    <div class="flex items-center justify-between text-xs text-neutral-400 border-b border-neutral-800/80 pb-2">
      <h2 class="text-sm font-semibold text-neutral-300">TMDB Weekly Trending</h2>
      <span>Updated weekly</span>
    </div>

    <!-- TMDB Trending Items Grid (Larger cards, fewer in a row) -->
    {#if loading && tmdbItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5 animate-pulse">
        {#each Array(10) as _}
          <div class="aspect-[2/3] rounded-2xl bg-neutral-900 border border-neutral-800"></div>
        {/each}
      </div>
    {:else if error}
      <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 text-center">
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
      <div class="p-12 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
        <p class="text-sm">No trending items available.</p>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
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
    <!-- Source Switcher (TMDB vs IMDb) -->
    <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 p-3 rounded-2xl bg-neutral-950 border border-neutral-800/80">
      <div class="flex items-center gap-2">
        <span class="text-xs font-medium text-neutral-400">Catalog Source:</span>
        <div class="inline-flex rounded-xl bg-neutral-900 p-1 border border-neutral-800">
          <button
            type="button"
            on:click={() => handleSourceChange('tmdb')}
            class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {discoverSource === 'tmdb'
              ? 'bg-indigo-600 text-white shadow'
              : 'text-neutral-400 hover:text-neutral-200'}"
          >
            TMDB (Live Discover)
          </button>
          <button
            type="button"
            on:click={() => handleSourceChange('imdb')}
            class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {discoverSource === 'imdb'
              ? 'bg-amber-600 text-white shadow'
              : 'text-neutral-400 hover:text-neutral-200'}"
          >
            IMDb (Local Catalog)
          </button>
        </div>
      </div>
    </div>

    {#if discoverSource === 'tmdb'}
      <!-- TMDB Filters -->
      <div class="space-y-4">
        <!-- TMDB Filter Panel with Multi-Genre Pills & Range Sliders -->
        <FilterPanel
          activeCount={tmdbActiveFiltersCount}
          on:apply={() => fetchTmdb(true)}
          on:reset={resetTmdbFilters}
        >
          <div class="space-y-4">
            <!-- Multi-Genre Pills -->
            <div>
              <span class="block text-[11px] font-medium text-neutral-400 mb-1.5">Genres (Multi-Select)</span>
              <div class="flex flex-wrap gap-1.5">
                {#each availableGenres as g}
                  {@const isSelected = tmdbSelectedGenres.includes(g)}
                  <button
                    type="button"
                    on:click={() => toggleTmdbGenre(g)}
                    class="px-2.5 py-1 rounded-lg border text-xs font-medium transition-all {isSelected
                      ? 'bg-indigo-600 text-white border-indigo-500 shadow-sm'
                      : 'bg-neutral-950 text-neutral-400 border-neutral-800 hover:text-neutral-200 hover:bg-neutral-800/80'}"
                  >
                    {g}
                  </button>
                {/each}
              </div>
            </div>

            <!-- Dual Sliders: Year Span & Runtime -->
            <div class="grid grid-cols-1 md:grid-cols-2 gap-6 pt-2 pb-2">
              <RangeSlider
                label="Release Year"
                min={1900}
                max={2027}
                bind:valueMin={tmdbYearFrom}
                bind:valueMax={tmdbYearTo}
              />
              <RangeSlider
                label="Runtime (Minutes)"
                min={0}
                max={300}
                step={5}
                unit="min"
                bind:valueMin={tmdbRuntimeMin}
                bind:valueMax={tmdbRuntimeMax}
              />
            </div>

            <!-- Additional Controls Grid -->
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
              <div>
                <label for="tmdb-min-rating" class="block text-[11px] font-medium text-neutral-400 mb-1">Min Rating (0-10)</label>
                <input
                  id="tmdb-min-rating"
                  type="number"
                  step="0.1"
                  min="0"
                  max="10"
                  bind:value={tmdbMinRating}
                  placeholder="e.g. 7.0"
                  class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
                />
              </div>

              <div>
                <label for="tmdb-min-votes" class="block text-[11px] font-medium text-neutral-400 mb-1">Min Vote Count</label>
                <input
                  id="tmdb-min-votes"
                  type="number"
                  min="0"
                  bind:value={tmdbMinVotes}
                  placeholder="e.g. 100"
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
          </div>
        </FilterPanel>
      </div>

      <!-- TMDB Results Grid (Larger cards, fewer in a row) -->
      {#if loading && tmdbItems.length === 0}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5 animate-pulse">
          {#each Array(10) as _}
            <div class="aspect-[2/3] rounded-2xl bg-neutral-900 border border-neutral-800"></div>
          {/each}
        </div>
      {:else if error}
        <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 text-center">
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
        <div class="p-12 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
          <p class="text-sm font-medium">No items match your query or filters.</p>
        </div>
      {:else}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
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
      <!-- IMDb Local Discover Filters -->
      <div class="space-y-4">
        <!-- IMDb Filter Panel with Multi-Genre Pills & Range Sliders -->
        <FilterPanel
          activeCount={imdbActiveFiltersCount}
          on:apply={() => fetchImdb(true)}
          on:reset={resetImdbFilters}
        >
          <div class="space-y-4">
            <!-- Multi-Genre Pills for IMDb -->
            <div>
              <span class="block text-[11px] font-medium text-neutral-400 mb-1.5">Genres (Multi-Select)</span>
              <div class="flex flex-wrap gap-1.5">
                {#each availableGenres as g}
                  {@const isSelected = imdbSelectedGenres.includes(g)}
                  <button
                    type="button"
                    on:click={() => toggleImdbGenre(g)}
                    class="px-2.5 py-1 rounded-lg border text-xs font-medium transition-all {isSelected
                      ? 'bg-amber-600 text-white border-amber-500 shadow-sm'
                      : 'bg-neutral-950 text-neutral-400 border-neutral-800 hover:text-neutral-200 hover:bg-neutral-800/80'}"
                  >
                    {g}
                  </button>
                {/each}
              </div>
            </div>

            <!-- Dual Sliders: Year Span & Runtime -->
            <div class="grid grid-cols-1 md:grid-cols-2 gap-6 pt-2 pb-2">
              <RangeSlider
                label="Release Year"
                min={1900}
                max={2027}
                bind:valueMin={imdbYearFrom}
                bind:valueMax={imdbYearTo}
              />
              <RangeSlider
                label="Runtime (Minutes)"
                min={0}
                max={300}
                step={5}
                unit="min"
                bind:valueMin={imdbRuntimeMin}
                bind:valueMax={imdbRuntimeMax}
              />
            </div>

            <!-- Dropdowns & Secondary Fields Grid -->
            <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3 pt-2">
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
            </div>

            <div class="pt-1">
              <label class="flex items-center gap-2 cursor-pointer text-xs text-neutral-300">
                <input
                  type="checkbox"
                  bind:checked={imdbHideTracked}
                  class="rounded bg-neutral-950 border-neutral-800 text-amber-600 focus:ring-0"
                />
                <span>Hide All Tracked Titles (regardless of status)</span>
              </label>
            </div>
          </div>
        </FilterPanel>
      </div>

      <!-- IMDb Results Grid (Larger cards, fewer in a row) -->
      {#if loading && imdbItems.length === 0}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5 animate-pulse">
          {#each Array(10) as _}
            <div class="aspect-[2/3] rounded-2xl bg-neutral-900 border border-neutral-800"></div>
          {/each}
        </div>
      {:else if error}
        <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 text-center">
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
        <div class="p-12 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
          <p class="text-sm font-medium">No items match your IMDb search criteria or filters.</p>
        </div>
      {:else}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
          {#each imdbItems as item (item.tconst)}
            <div class="relative group flex flex-col">
              <MediaCard
                kind={section}
                title={item.primary_title}
                releaseYear={item.start_year ?? null}
                posterPath={item.poster_path ?? null}
                tmdbId={item.tmdb_id ?? null}
                tconst={item.tconst}
                imdbRating={item.rating ?? null}
                status={item.library_status || null}
              />

              <!-- Fast Add to Library overlay button if not in library -->
              {#if !item.in_library}
                <button
                  type="button"
                  disabled={addingTconst === item.tconst}
                  on:click={() => handleAddImdbToLibrary(item.tconst)}
                  class="mt-2 w-full py-1.5 rounded-xl text-xs font-semibold bg-neutral-900 border border-neutral-800 hover:border-amber-500/60 hover:text-amber-300 text-neutral-300 transition-colors flex items-center justify-center gap-1 shadow-sm disabled:opacity-50"
                >
                  {#if addingTconst === item.tconst}
                    <span>Adding...</span>
                  {:else}
                    <span class="text-amber-400 font-bold">+</span>
                    <span>Add to Library</span>
                  {/if}
                </button>
              {/if}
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
              {loadingMore ? 'Loading...' : 'Load More IMDb Catalog'}
            </button>
          </div>
        {/if}
      {/if}
    {/if}
  {/if}
</section>
