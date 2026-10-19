<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type AnimeCardItem,
    type LibraryEntryResponse,
    type ForYouItem
  } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import NotInterestedButton from '$lib/components/tracking/NotInterestedButton.svelte';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';
  import RangeSlider from '$lib/components/tracking/RangeSlider.svelte';
  import { getDiscoverState, saveDiscoverState, clearOtherSections } from '$lib/stores/discoverState';

  // Mode: library | for-you | trending | discover
  let mode: 'library' | 'for-you' | 'trending' | 'discover' = 'trending';

  // For You Recommendations state (M6)
  let forYouItems: ForYouItem[] = [];
  let forYouMode: 'personal' | 'starter' = 'personal';
  let forYouDegraded = false;
  let forYouSeedsUsed = 0;
  let forYouLoading = false;
  let forYouError: string | null = null;

  // Library State
  let libraryStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | '' = '';
  let libraryItems: LibraryEntryResponse[] = [];

  // Trending State
  let trendingItems: AnimeCardItem[] = [];
  let trendingSeason: string | null = null;
  let trendingYear: number | null = null;

  // Discover State
  let discoverItems: AnimeCardItem[] = [];
  let q = '';
  let season = '';
  let seasonYear = '';
  let yearFrom: number = 1960;
  let yearTo: number = 2027;
  let runtimeMin: number = 0;
  let runtimeMax: number = 180;
  let format = '';
  let status = '';
  let selectedGenres: string[] = [];
  let hiddenStatuses: string[] = [];
  let studio = '';
  let minScore = '';
  let sort: 'popularity' | 'anilist_score' | 'mal_score' | 'mal_members' | 'season_year' | 'title' =
    'popularity';
  let sortDir: 'desc' | 'asc' = 'desc';
  let hideUnreleased = false;

  // Shared Pagination & Async State
  let nextCursor: string | null = null;
  let loading = false;
  let loadingMore = false;
  let error: string | null = null;
  let activeRequestId = 0;
  let restoredFromStorage = false;

  const ANIME_GENRES = [
    'Action',
    'Adventure',
    'Comedy',
    'Drama',
    'Fantasy',
    'Horror',
    'Mecha',
    'Mystery',
    'Psychological',
    'Romance',
    'Sci-Fi',
    'Slice of Life',
    'Sports',
    'Supernatural',
    'Thriller'
  ];

  const STATUS_PILLS = [
    { id: 'watching', label: 'Watching' },
    { id: 'completed', label: 'Completed' },
    { id: 'plan_to_watch', label: 'Plan to Watch' },
    { id: 'dropped', label: 'Dropped' }
  ];

  function toggleGenre(g: string) {
    if (selectedGenres.includes(g)) {
      selectedGenres = selectedGenres.filter((item) => item !== g);
    } else {
      selectedGenres = [...selectedGenres, g];
    }
  }

  function toggleHideStatus(s: string) {
    if (hiddenStatuses.includes(s)) {
      hiddenStatuses = hiddenStatuses.filter((item) => item !== s);
    } else {
      hiddenStatuses = [...hiddenStatuses, s];
    }
    if (mode === 'trending') {
      fetchTrending(true);
    } else if (mode === 'discover') {
      fetchDiscover(true);
    }
  }

  function persistCurrentState() {
    saveDiscoverState('anime', {
      mode,
      query: q,
      selectedGenres,
      yearFrom,
      yearTo,
      runtimeMin,
      runtimeMax,
      minRating: minScore ? Number(minScore) : null,
      minVotes: null,
      hiddenStatuses,
      sortBy: sort,
      sortDir,
      items: mode === 'trending' ? trendingItems : discoverItems,
      cursor: nextCursor,
      hideUnreleased
    });
  }

  $: activeDiscoverFiltersCount =
    (season ? 1 : 0) +
    (seasonYear ? 1 : 0) +
    (yearFrom !== 1960 || yearTo !== 2027 ? 1 : 0) +
    (runtimeMin !== 0 || runtimeMax !== 180 ? 1 : 0) +
    (format ? 1 : 0) +
    (status ? 1 : 0) +
    selectedGenres.length +
    (hiddenStatuses.length > 0 ? 1 : 0) +
    (studio ? 1 : 0) +
    (minScore ? 1 : 0) +
    (sort !== 'popularity' || sortDir !== 'desc' ? 1 : 0);

  function syncUrl() {
    const params = new URLSearchParams();
    if (mode !== 'trending') params.set('tab', mode);
    if (mode === 'library' && libraryStatus) params.set('status', libraryStatus);
    const qs = params.toString();
    const newUrl = qs ? `?${qs}` : window.location.pathname;
    if (window.location.search !== (qs ? `?${qs}` : '')) {
      goto(newUrl, { replaceState: true, noScroll: true, keepFocus: true });
    }
  }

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
          kind: 'anime',
          status: libraryStatus || undefined,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;

    if (apiErr || !data) {
      error = 'Failed to load anime library.';
    } else {
      libraryItems = reset ? data.items : [...libraryItems, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
  }

  async function fetchTrending(reset = false) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset) {
      trendingItems = [];
      nextCursor = null;
    }

    const { data, error: apiErr } = await api.GET('/api/v1/anime/trending', {
      params: {
        query: {
          limit: 24,
          cursor: reset ? undefined : (nextCursor ?? undefined),
          exclude_status: hiddenStatuses.length > 0 ? hiddenStatuses : undefined
        }
      }
    });

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;

    if (apiErr || !data) {
      error = 'Failed to load trending anime.';
    } else {
      trendingItems = reset ? data.items : [...trendingItems, ...data.items];
      nextCursor = data.next_cursor ?? null;
      trendingSeason = data.season ?? null;
      trendingYear = data.season_year ?? null;
      persistCurrentState();
    }
  }

  async function fetchDiscover(reset = false) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset) {
      discoverItems = [];
      nextCursor = null;
    }

    const effectiveExclude = [...hiddenStatuses];
    if (hideUnreleased && !effectiveExclude.includes('NOT_YET_RELEASED')) {
      effectiveExclude.push('NOT_YET_RELEASED');
    }

    const { data, error: apiErr } = await api.GET('/api/v1/anime', {
      params: {
        query: {
          q: q.trim() || undefined,
          season: season || undefined,
          season_year: seasonYear ? Number(seasonYear) : undefined,
          year_from: yearFrom !== 1960 ? yearFrom : undefined,
          year_to: yearTo !== 2027 ? yearTo : undefined,
          runtime_min: runtimeMin !== 0 ? runtimeMin : undefined,
          runtime_max: runtimeMax !== 180 ? runtimeMax : undefined,
          format: format || undefined,
          status: status || undefined,
          genre: selectedGenres.length > 0 ? selectedGenres : undefined,
          exclude_status: effectiveExclude.length > 0 ? effectiveExclude : undefined,
          studio: studio.trim() || undefined,
          min_score: minScore ? Number(minScore) : undefined,
          sort,
          sort_dir: sortDir,
          limit: 24,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;

    if (apiErr || !data) {
      error = 'Failed to load anime catalog.';
    } else {
      discoverItems = reset ? data.items : [...discoverItems, ...data.items];
      nextCursor = data.next_cursor ?? null;
      persistCurrentState();
    }
  }

  async function fetchForYou() {
    const reqId = ++activeRequestId;
    forYouLoading = true;
    forYouError = null;

    try {
      const res = await api.GET('/api/v1/{section}/for-you', {
        params: { path: { section: 'anime' } }
      });
      if (reqId !== activeRequestId) return;

      if (res.error || !res.data) {
        forYouError = 'Failed to load anime recommendations.';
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
      if (item.anilist_id && i.anilist_id === item.anilist_id) return false;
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
      if (trendingItems.length === 0) fetchTrending(true);
    } else {
      if (discoverItems.length === 0) fetchDiscover(true);
    }
    persistCurrentState();
  }

  function handleLibraryStatusChange(newStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | '') {
    libraryStatus = newStatus;
    syncUrl();
    fetchLibrary(true);
  }

  function resetDiscoverFilters() {
    q = '';
    season = '';
    seasonYear = '';
    yearFrom = 1960;
    yearTo = 2027;
    runtimeMin = 0;
    runtimeMax = 180;
    format = '';
    status = '';
    selectedGenres = [];
    hiddenStatuses = [];
    studio = '';
    minScore = '';
    sort = 'popularity';
    sortDir = 'desc';
    fetchDiscover(true);
  }

  onMount(() => {
    clearOtherSections('anime');
    const saved = getDiscoverState('anime');
    if (saved) {
      restoredFromStorage = true;
      if (saved.mode === 'library' || saved.mode === 'for-you' || saved.mode === 'trending' || saved.mode === 'discover') {
        mode = saved.mode as any;
      }
      q = saved.query || '';
      selectedGenres = saved.selectedGenres || [];
      if (saved.yearFrom != null) yearFrom = saved.yearFrom;
      if (saved.yearTo != null) yearTo = saved.yearTo;
      if (saved.runtimeMin != null) runtimeMin = saved.runtimeMin;
      if (saved.runtimeMax != null) runtimeMax = saved.runtimeMax;
      hiddenStatuses = saved.hiddenStatuses || [];
      if (saved.minRating != null) minScore = String(saved.minRating);
      if (saved.sortBy) sort = saved.sortBy as any;
      if (saved.sortDir) sortDir = saved.sortDir;
      if (saved.hideUnreleased !== undefined) {
        hideUnreleased = saved.hideUnreleased;
      }
      if (mode === 'for-you') {
        fetchForYou();
      } else if (mode === 'trending') {
        trendingItems = saved.items || [];
      } else if (mode === 'discover') {
        discoverItems = saved.items || [];
      }
      nextCursor = saved.cursor || null;
    }

    if (!restoredFromStorage || (mode === 'for-you' && forYouItems.length === 0) || (mode === 'trending' && trendingItems.length === 0) || (mode === 'discover' && discoverItems.length === 0)) {
      const urlTab = $page.url.searchParams.get('tab');
      if (urlTab === 'library' || urlTab === 'for-you' || urlTab === 'trending' || urlTab === 'discover') {
        mode = urlTab;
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
        fetchTrending(true);
      } else {
        fetchDiscover(true);
      }
    }
  });
</script>

<svelte:head>
  <title>Anime — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <!-- Header & Mode Switcher -->
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Anime</h1>
      <p class="text-sm text-neutral-400 mt-1">
        Local AniList & MyAnimeList catalog with dual-score tracking and seasonal trending.
      </p>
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
        Seasonal Trending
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

  <!-- Hide Statuses Bar for Trending & Discover -->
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
    <div class="flex items-center gap-2 border-b border-neutral-800 pb-3 overflow-x-auto">
      {#each [
        { id: '', label: 'All' },
        { id: 'watching', label: 'Watching' },
        { id: 'completed', label: 'Completed' },
        { id: 'plan_to_watch', label: 'Plan to Watch' },
        { id: 'dropped', label: 'Dropped' }
      ] as tab}
        <button
          type="button"
          on:click={() => handleLibraryStatusChange(tab.id as any)}
          class="px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors whitespace-nowrap {libraryStatus === tab.id
            ? 'bg-neutral-800 text-white shadow-sm'
            : 'text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800/40'}"
        >
          {tab.label}
        </button>
      {/each}
    </div>

    <!-- Library Content -->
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
        <p class="text-sm font-medium">No anime found in this library category.</p>
        <button
          type="button"
          on:click={() => handleModeChange('trending')}
          class="mt-4 px-4 py-2 rounded-xl text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-500 shadow"
        >
          Browse Seasonal Trending
        </button>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
        {#each libraryItems as item (item.media_id)}
          <MediaCard
            mediaId={item.media_id}
            kind="anime"
            title={item.title}
            releaseYear={item.release_year ?? null}
            posterPath={item.poster_path ?? null}
            anilistId={item.anilist_id}
            rating={item.title_rating ?? null}
            status={item.status}
            episodesWatched={item.episodes_watched}
            totalEpisodes={item.total_episodes}
            nextEpisode={item.next_episode}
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
              Personalised recommendations require at least 3 rated titles (≥ 7) or completed entries. Showing top seasonal anime titles tailored to your genre preferences.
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
        <p class="text-base font-semibold text-neutral-300">No anime recommendations available</p>
        <p class="text-xs text-neutral-500 max-w-md mx-auto">
          We couldn't find any recommendations matching your criteria. Try rating more titles (≥ 7) or adjusting your excluded genres and tags in Settings.
        </p>
        <div class="flex justify-center gap-3 pt-2">
          <button
            type="button"
            on:click={() => handleModeChange('trending')}
            class="px-4 py-2 rounded-xl text-xs font-semibold bg-neutral-800 hover:bg-neutral-700 text-neutral-200 transition-colors"
          >
            Browse Seasonal Trending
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
        {#each forYouItems as item (item.anilist_id || item.media_id)}
          <div class="flex flex-col gap-2">
            <div class="relative">
              <MediaCard
                mediaId={item.media_id}
                kind="anime"
                title={item.title}
                releaseYear={item.release_year ?? null}
                posterPath={item.poster_path ?? null}
                anilistId={item.anilist_id ?? undefined}
                malScore={item.mal_score}
                anilistScore={item.anilist_average_score}
                isAdult={item.is_adult}
              />
              {#if item.replaced_from_anilist_id}
                <span
                  class="absolute bottom-2 left-2 px-2 py-0.5 rounded-md text-[9px] font-bold bg-amber-950/90 text-amber-300 border border-amber-700/60 shadow"
                  title="Recommended as the earliest unseen prequel in the series (D-4)"
                >
                  Prequel
                </span>
              {/if}
            </div>
            <div class="flex items-center justify-end">
              <NotInterestedButton
                kind="anime"
                mediaId={item.media_id ? String(item.media_id) : null}
                anilistId={item.anilist_id ?? null}
                title={item.title}
                on:dismissed={() => handleDismissForYou(item)}
              />
            </div>
          </div>
        {/each}
      </div>
    {/if}

  {:else if mode === 'trending'}
    <!-- Trending Season Subheading -->
    {#if trendingSeason && trendingYear}
      <div class="flex items-center justify-between text-xs text-neutral-400 border-b border-neutral-800/80 pb-2">
        <span class="font-semibold text-neutral-200">
          Ranked by MAL Members & AniList Popularity — {trendingSeason} {trendingYear}
        </span>
      </div>
    {/if}

    <!-- Trending Items Grid (Larger cards, fewer in a row, rank on top-right) -->
    {#if loading && trendingItems.length === 0}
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
          on:click={() => fetchTrending(true)}
          class="mt-3 px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
        >
          Try Again
        </button>
      </div>
    {:else if trendingItems.length === 0}
      <div class="p-12 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
        <p class="text-sm font-medium">No trending anime found for this season.</p>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
        {#each trendingItems as item, idx (item.anilist_id)}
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
            rank={idx + 1}
          />
        {/each}
      </div>

      {#if nextCursor}
        <div class="flex justify-center pt-4">
          <button
            type="button"
            on:click={() => fetchTrending(false)}
            disabled={loadingMore}
            class="px-5 py-2.5 rounded-xl text-xs font-semibold bg-neutral-900 border border-neutral-800 hover:border-neutral-700 text-neutral-200 disabled:opacity-50"
          >
            {loadingMore ? 'Loading...' : 'Load More Season Anime'}
          </button>
        </div>
      {/if}
    {/if}

  {:else if mode === 'discover'}
    <!-- Discover Filters -->
    <div class="space-y-4">
      <div class="flex items-center justify-between">
        <label class="flex items-center gap-2 cursor-pointer select-none text-xs text-neutral-300">
          <input
            type="checkbox"
            bind:checked={hideUnreleased}
            on:change={() => fetchDiscover(true)}
            class="rounded border-neutral-700 bg-neutral-900 text-indigo-600 focus:ring-0 w-3.5 h-3.5"
          />
          <span>Hide Unreleased</span>
        </label>
      </div>

      <!-- Filter Panel -->
      <FilterPanel
        activeCount={activeDiscoverFiltersCount}
        on:apply={() => fetchDiscover(true)}
        on:reset={resetDiscoverFilters}
      >
        <div class="space-y-4">
          <!-- Multi-Genre Pills -->
          <div>
            <span class="block text-[11px] font-medium text-neutral-400 mb-1.5">Genres (Multi-Select)</span>
            <div class="flex flex-wrap gap-1.5">
              {#each ANIME_GENRES as g}
                {@const isSelected = selectedGenres.includes(g)}
                <button
                  type="button"
                  on:click={() => toggleGenre(g)}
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
              min={1960}
              max={2027}
              bind:valueMin={yearFrom}
              bind:valueMax={yearTo}
            />
            <RangeSlider
              label="Runtime (Minutes)"
              min={0}
              max={180}
              step={5}
              unit="min"
              bind:valueMin={runtimeMin}
              bind:valueMax={runtimeMax}
            />
          </div>

          <!-- Dropdowns & Secondary Fields Grid -->
          <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3 pt-2">
            <div>
              <label for="anime-sort" class="block text-[11px] font-medium text-neutral-400 mb-1">Sort Field</label>
              <select
                id="anime-sort"
                bind:value={sort}
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              >
                <option value="popularity">Popularity (AniList)</option>
                <option value="mal_members">MAL Members</option>
                <option value="mal_score">MAL Score</option>
                <option value="anilist_score">AniList Score</option>
                <option value="season_year">Release Year</option>
                <option value="title">Title</option>
              </select>
            </div>

            <div>
              <label for="anime-sort-dir" class="block text-[11px] font-medium text-neutral-400 mb-1">Sort Order</label>
              <select
                id="anime-sort-dir"
                bind:value={sortDir}
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              >
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </select>
            </div>

            <div>
              <label for="anime-format" class="block text-[11px] font-medium text-neutral-400 mb-1">Format</label>
              <select
                id="anime-format"
                bind:value={format}
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              >
                <option value="">All Formats</option>
                <option value="TV">TV Series</option>
                <option value="TV_SHORT">TV Short</option>
                <option value="MOVIE">Movie</option>
                <option value="SPECIAL">Special</option>
                <option value="OVA">OVA</option>
                <option value="ONA">ONA</option>
              </select>
            </div>

            <div>
              <label for="anime-status" class="block text-[11px] font-medium text-neutral-400 mb-1">Status</label>
              <select
                id="anime-status"
                bind:value={status}
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              >
                <option value="">All Statuses</option>
                <option value="FINISHED">Finished</option>
                <option value="RELEASING">Releasing</option>
                <option value="NOT_YET_RELEASED">Not Yet Released</option>
                <option value="CANCELLED">Cancelled</option>
              </select>
            </div>

            <div>
              <label for="anime-season" class="block text-[11px] font-medium text-neutral-400 mb-1">Season</label>
              <div class="flex items-center gap-1.5">
                <select
                  id="anime-season"
                  bind:value={season}
                  class="w-1/2 px-2 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
                >
                  <option value="">All</option>
                  <option value="WINTER">Winter</option>
                  <option value="SPRING">Spring</option>
                  <option value="SUMMER">Summer</option>
                  <option value="FALL">Fall</option>
                </select>
                <input
                  type="number"
                  bind:value={seasonYear}
                  placeholder="Year"
                  class="w-1/2 px-2 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
                />
              </div>
            </div>

            <div>
              <label for="anime-studio" class="block text-[11px] font-medium text-neutral-400 mb-1">Studio</label>
              <input
                id="anime-studio"
                type="text"
                bind:value={studio}
                placeholder="e.g. Bones, Mappa"
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              />
            </div>

            <div>
              <label for="anime-min-score" class="block text-[11px] font-medium text-neutral-400 mb-1">Min Score (0-10)</label>
              <input
                id="anime-min-score"
                type="number"
                step="0.1"
                min="0"
                max="10"
                bind:value={minScore}
                placeholder="e.g. 7.5"
                class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              />
            </div>
          </div>
        </div>
      </FilterPanel>
    </div>

    <!-- Discover Items Grid (Larger cards, fewer in a row) -->
    {#if loading && discoverItems.length === 0}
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
          on:click={() => fetchDiscover(true)}
          class="mt-3 px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
        >
          Try Again
        </button>
      </div>
    {:else if discoverItems.length === 0}
      <div class="p-12 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
        <p class="text-sm font-medium">No anime match your search criteria or filters.</p>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
        {#each discoverItems as item (item.anilist_id)}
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

      {#if nextCursor}
        <div class="flex justify-center pt-4">
          <button
            type="button"
            on:click={() => fetchDiscover(false)}
            disabled={loadingMore}
            class="px-5 py-2.5 rounded-xl text-xs font-semibold bg-neutral-900 border border-neutral-800 hover:border-neutral-700 text-neutral-200 disabled:opacity-50"
          >
            {loadingMore ? 'Loading...' : 'Load More'}
          </button>
        </div>
      {/if}
    {/if}
  {/if}
</section>
