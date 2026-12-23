<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type AnimeCardItem,
    type AnimeRecommendationItem,
    type LibraryEntryResponse,
    type ListSummaryResponse
  } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import LibraryGridView from '$lib/components/tracking/LibraryGridView.svelte';
  import TriStateGenreFilter from '$lib/components/tracking/TriStateGenreFilter.svelte';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';
  import RangeSlider from '$lib/components/tracking/RangeSlider.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
  import { getDiscoverState, saveDiscoverState, clearOtherSections } from '$lib/stores/discoverState';

  // Mode: library | trending | discover | for-you
  let mode: 'library' | 'trending' | 'discover' | 'for-you' = 'trending';

  // For You State
  let forYouItems: AnimeRecommendationItem[] = [];
  let forYouInsufficient = false;
  let forYouMinRequired = 3;
  let forYouCurrentCount = 0;

  // Library State
  let libraryStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | '' = '';
  let librarySortBy: 'updated_at' | 'rating' | 'title' | 'release_year' = 'updated_at';
  let libraryUnrated = false;
  let librarySortDir: 'asc' | 'desc' = 'desc';
  let libraryItems: LibraryEntryResponse[] = [];
  let userLists: ListSummaryResponse[] = [];

  // Trending State
  let trendingItems: AnimeCardItem[] = [];

  // Discover State
  const MIN_YEAR = 1985;
  const MAX_YEAR = new Date().getFullYear() + 1;

  let discoverItems: AnimeCardItem[] = [];
  let q = '';
  let season = '';
  let seasonYear = '';
  let yearFrom: number = MIN_YEAR;
  let yearTo: number = MAX_YEAR;
  let format = '';
  let status = '';
  let selectedGenres: string[] = [];
  let excludedGenres: string[] = [];
  let hiddenStatuses: string[] = [];
  let studio = '';
  let minScore = '';
  type AnimeSort = 'popularity' | 'anilist_score' | 'mal_score' | 'mal_members' | 'season_year' | 'title';
  type ScoreSource = 'anilist' | 'mal';
  let scoreSource: ScoreSource = 'anilist';
  let sort: AnimeSort = 'popularity';
  let sortDir: 'desc' | 'asc' = 'desc';
  let hideUnreleased = false;

  // Provider-specific sort fields; season_year and title are always available.
  const SOURCE_SORTS: Record<ScoreSource, AnimeSort[]> = {
    anilist: ['popularity', 'anilist_score'],
    mal: ['mal_members', 'mal_score']
  };
  const DEFAULT_SORT: Record<ScoreSource, AnimeSort> = { anilist: 'popularity', mal: 'mal_members' };

  function isSortAllowed(source: ScoreSource, s: AnimeSort): boolean {
    return s === 'season_year' || s === 'title' || SOURCE_SORTS[source].includes(s);
  }

  function switchScoreSource(newSource: ScoreSource) {
    if (scoreSource === newSource) return;
    scoreSource = newSource;
    // Thresholds are not comparable across providers, so reset like movies (tmdb/imdb).
    minScore = '';
    if (!isSortAllowed(newSource, sort)) {
      sort = DEFAULT_SORT[newSource];
    }
    persistCurrentState();
  }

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
    if (mode === 'for-you' || mode === 'library') return;
    saveDiscoverState('anime', {
      mode,
      query: q,
      selectedGenres,
      excludedGenres,
      yearFrom,
      yearTo,
      runtimeMin: null,
      runtimeMax: null,
      minRating: minScore ? Number(minScore) : null,
      minVotes: null,
      animeScoreSource: scoreSource,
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
    (yearFrom !== MIN_YEAR || yearTo !== MAX_YEAR ? 1 : 0) +
    (format ? 1 : 0) +
    (status ? 1 : 0) +
    selectedGenres.length +
    excludedGenres.length +
    (hiddenStatuses.length > 0 ? 1 : 0) +
    (hideUnreleased ? 1 : 0) +
    (studio ? 1 : 0) +
    (minScore ? 1 : 0) +
    (scoreSource !== 'anilist' ? 1 : 0) +
    (sort !== DEFAULT_SORT[scoreSource] || sortDir !== 'desc' ? 1 : 0);

  $: pendingFilterSignature = JSON.stringify({
    season,
    seasonYear,
    yearFrom,
    yearTo,
    format,
    status,
    selectedGenres,
    excludedGenres,
    studio,
    minScore,
    scoreSource,
    sort,
    sortDir
  });
  let appliedFilterSignature = '';
  $: isFilterDirty =
    mode === 'discover' &&
    appliedFilterSignature !== '' &&
    pendingFilterSignature !== appliedFilterSignature;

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

  $: animeChips = (() => {
    const chips: { id: string; label: string }[] = [];
    if (season) chips.push({ id: 'season', label: `Season: ${season}` });
    if (yearFrom !== MIN_YEAR || yearTo !== MAX_YEAR) {
      chips.push({ id: 'year', label: `Year: ${yearFrom}–${yearTo}` });
    }
    for (const g of selectedGenres) chips.push({ id: `g:${g}`, label: `+ ${g}` });
    for (const g of excludedGenres) chips.push({ id: `xg:${g}`, label: `− ${g}` });
    if (format) chips.push({ id: 'format', label: `Format: ${format}` });
    if (status) chips.push({ id: 'status', label: `Status: ${status}` });
    if (studio.trim()) chips.push({ id: 'studio', label: `Studio: ${studio.trim()}` });
    if (minScore) {
      const label = scoreSource === 'mal' ? `MAL ≥ ${minScore}` : `AniList ≥ ${minScore}`;
      chips.push({ id: 'minScore', label });
    }
    if (sort !== DEFAULT_SORT[scoreSource] || sortDir !== 'desc') {
      chips.push({ id: 'sort', label: `Sort: ${sort} (${sortDir})` });
    }
    return chips;
  })();

  function removeAnimeChip(chipId: string) {
    if (chipId === 'season') season = '';
    else if (chipId === 'year') {
      yearFrom = MIN_YEAR;
      yearTo = MAX_YEAR;
    } else if (chipId.startsWith('g:')) {
      const g = chipId.slice(2);
      selectedGenres = selectedGenres.filter((x) => x !== g);
    } else if (chipId.startsWith('xg:')) {
      const g = chipId.slice(3);
      excludedGenres = excludedGenres.filter((x) => x !== g);
    } else if (chipId === 'format') format = '';
    else if (chipId === 'status') status = '';
    else if (chipId === 'studio') studio = '';
    else if (chipId === 'minScore') minScore = '';
    else if (chipId === 'sort') {
      sort = DEFAULT_SORT[scoreSource];
      sortDir = 'desc';
    }
    fetchDiscover(true);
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
          sort_by: librarySortBy,
          sort_dir: librarySortDir,
          unrated: libraryUnrated || undefined,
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
      if (reset) {
        trendingItems = data.items;
      } else {
        const seen = new Set(trendingItems.map((i) => i.anilist_id));
        trendingItems = [...trendingItems, ...data.items.filter((i) => !seen.has(i.anilist_id))];
      }
      nextCursor = data.next_cursor ?? null;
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
      appliedFilterSignature = pendingFilterSignature;
    }

    const { data, error: apiErr } = await api.GET('/api/v1/anime', {
      params: {
        query: {
          q: q.trim() || undefined,
          season: season || undefined,
          season_year: seasonYear ? Number(seasonYear) : undefined,
          year_from: yearFrom !== MIN_YEAR ? yearFrom : undefined,
          year_to: yearTo !== MAX_YEAR ? yearTo : undefined,
          format: format || undefined,
          status: status || undefined,
          genre: selectedGenres.length > 0 ? selectedGenres : undefined,
          excluded_genre: excludedGenres.length > 0 ? excludedGenres : undefined,
          exclude_status: hiddenStatuses.length > 0 ? hiddenStatuses : undefined,
          hide_unreleased: hideUnreleased ? true : undefined,
          studio: studio.trim() || undefined,
          min_score: minScore ? Number(minScore) : undefined,
          score_source: scoreSource,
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
      if (reset) {
        discoverItems = data.items;
      } else {
        const seen = new Set(discoverItems.map((i) => i.anilist_id));
        discoverItems = [...discoverItems, ...data.items.filter((i) => !seen.has(i.anilist_id))];
      }
      nextCursor = data.next_cursor ?? null;
      persistCurrentState();
    }
  }

  async function fetchForYou() {
    const reqId = ++activeRequestId;
    loading = true;
    loadingMore = false;
    error = null;
    forYouInsufficient = false;

    const { data, error: apiErr } = await api.GET('/api/v1/anime/for-you', {
      params: {
        query: {
          limit: 24
        }
      }
    });

    if (reqId !== activeRequestId) return;
    loading = false;

    if (apiErr || !data) {
      error = 'Failed to load personalized anime recommendations.';
    } else {
      forYouItems = data.items ?? [];
      forYouInsufficient = Boolean(data.insufficient_history);
      forYouMinRequired = data.min_required ?? 3;
      forYouCurrentCount = data.current_count ?? 0;
    }
  }

  function handleModeChange(newMode: 'library' | 'trending' | 'discover' | 'for-you') {
    if (mode === newMode) return;
    mode = newMode;
    nextCursor = null;
    error = null;
    syncUrl();

    if (mode === 'library') {
      fetchLibrary(true);
    } else if (mode === 'for-you') {
      if (forYouItems.length === 0 && !forYouInsufficient) fetchForYou();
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
    yearFrom = MIN_YEAR;
    yearTo = MAX_YEAR;
    format = '';
    status = '';
    selectedGenres = [];
    excludedGenres = [];
    hiddenStatuses = [];
    hideUnreleased = false;
    studio = '';
    minScore = '';
    scoreSource = 'anilist';
    sort = 'popularity';
    sortDir = 'desc';
    fetchDiscover(true);
  }

  onMount(() => {
    clearOtherSections('anime');
    void api.GET('/api/v1/lists').then(({ data }) => {
      if (data) userLists = data;
    });
    const urlTab = $page.url.searchParams.get('tab');
    const urlStatus = $page.url.searchParams.get('status');

    const saved = getDiscoverState('anime');
    if (saved) {
      restoredFromStorage = true;
      if (saved.mode === 'library' || saved.mode === 'trending' || saved.mode === 'discover') {
        mode = saved.mode as any;
      }
      q = saved.query || '';
      selectedGenres = saved.selectedGenres || [];
      excludedGenres = saved.excludedGenres || [];
      if (saved.yearFrom != null) yearFrom = Math.max(MIN_YEAR, saved.yearFrom);
      if (saved.yearTo != null) yearTo = saved.yearTo;
      hiddenStatuses = saved.hiddenStatuses || [];
      if (saved.animeScoreSource === 'anilist' || saved.animeScoreSource === 'mal') {
        scoreSource = saved.animeScoreSource;
      }
      if (saved.minRating != null) minScore = String(saved.minRating);
      if (saved.sortBy && isSortAllowed(scoreSource, saved.sortBy as AnimeSort)) {
        sort = saved.sortBy as AnimeSort;
      } else {
        sort = DEFAULT_SORT[scoreSource];
      }
      if (saved.sortDir) sortDir = saved.sortDir;
      if (saved.hideUnreleased !== undefined) {
        hideUnreleased = saved.hideUnreleased;
      }
      if (saved.mode === 'trending') {
        trendingItems = saved.items || [];
      } else if (saved.mode === 'discover') {
        discoverItems = saved.items || [];
        appliedFilterSignature = pendingFilterSignature;
      }
      nextCursor = saved.cursor || null;
    }

    if (urlTab === 'library' || urlTab === 'trending' || urlTab === 'discover' || urlTab === 'for-you') {
      mode = urlTab;
    }
    if (urlStatus && ['watching', 'completed', 'plan_to_watch', 'dropped'].includes(urlStatus)) {
      libraryStatus = urlStatus as any;
    }

    if (mode === 'library') {
      fetchLibrary(true);
    } else if (mode === 'for-you') {
      fetchForYou();
    } else if (mode === 'trending') {
      if (trendingItems.length === 0) fetchTrending(true);
    } else {
      if (discoverItems.length === 0) fetchDiscover(true);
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
      <h1 class="text-2xl font-bold tracking-tight text-white">Anime</h1>
    </div>

    <!-- Mode Selector Tabs (Uniform: Discover | Seasonal Trending | For You | My Library) -->
    <div class="glass-inset p-1 flex items-center gap-1 self-start sm:self-auto overflow-x-auto no-scrollbar max-w-full">
      <button
        type="button"
        on:click={() => handleModeChange('discover')}
        class="shrink-0 whitespace-nowrap px-2.5 sm:px-3.5 py-1.5 rounded-[8px] text-xs font-semibold transition-all {mode === 'discover'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        Discover
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('trending')}
        class="shrink-0 whitespace-nowrap px-2.5 sm:px-3.5 py-1.5 rounded-[8px] text-xs font-semibold transition-all {mode === 'trending'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        <span class="hidden sm:inline">Seasonal&nbsp;</span>Trending
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('for-you')}
        class="shrink-0 whitespace-nowrap px-2.5 sm:px-3.5 py-1.5 rounded-[8px] text-xs font-semibold transition-all {mode === 'for-you'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        For You
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('library')}
        class="shrink-0 whitespace-nowrap px-2.5 sm:px-3.5 py-1.5 rounded-[8px] text-xs font-semibold transition-all {mode === 'library'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        My Library
      </button>
    </div>
  </div>

  <!-- Compact Toolbar for Trending & Discover -->
  {#if mode === 'trending' || mode === 'discover'}
    <div class="glass-card p-3 flex flex-col lg:flex-row lg:items-center justify-between gap-2.5">
      {#if mode === 'discover'}
        <div class="relative flex-1 lg:max-w-sm">
          <input
            type="text"
            bind:value={q}
            on:keydown={(e) => e.key === 'Enter' && fetchDiscover(true)}
            placeholder="Search anime by title..."
            aria-label="Search anime by title"
            class="glass-input w-full pl-9 pr-20"
          />
          <span class="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
            <Icon name="search" className="w-3.5 h-3.5" />
          </span>
          {#if q}
            <button
              type="button"
              on:click={() => {
                q = '';
                fetchDiscover(true);
              }}
              class="absolute right-14 top-1/2 -translate-y-1/2 text-[11px] text-slate-400 hover:text-white"
            >
              Clear
            </button>
          {/if}
          <button
            type="button"
            on:click={() => fetchDiscover(true)}
            class="absolute right-1.5 top-1/2 -translate-y-1/2 px-2.5 py-1 rounded-[6px] bg-white/[0.08] hover:bg-indigo-600 text-slate-200 hover:text-white text-[11px] font-semibold transition-colors"
          >
            Search
          </button>
        </div>
      {/if}

      <div class="flex flex-wrap items-center justify-between lg:justify-end gap-3 text-xs">
        <div class="flex items-center gap-1.5 flex-wrap">
          <span class="text-slate-400 font-medium mr-0.5">Hide:</span>
          {#each STATUS_PILLS as st}
            {@const isHidden = hiddenStatuses.includes(st.id)}
            <button
              type="button"
              on:click={() => toggleHideStatus(st.id)}
              class="{isHidden
                ? 'inline-flex items-center gap-1 px-2 py-1 rounded-[8px] text-[11px] font-semibold bg-rose-500/20 text-rose-300 border border-rose-400/40'
                : 'meta-chip !text-[11px] !py-1'}"
            >
              {isHidden ? `✕ ${st.label}` : st.label}
            </button>
          {/each}
        </div>

        {#if mode === 'discover'}
          <ToggleSwitch
            bind:checked={hideUnreleased}
            label="Hide unreleased"
            on:change={() => fetchDiscover(true)}
          />
        {/if}
      </div>
    </div>
  {/if}

  {#if mode === 'library'}
    <LibraryGridView
      items={libraryItems}
      status={libraryStatus}
      sortBy={librarySortBy}
      sortDir={librarySortDir}
      {loading}
      {loadingMore}
      {error}
      {nextCursor}
      enableBulk={true}
      enableRandomPick={true}
      {userLists}
      emptyMessage="No anime found in this library category."
      emptyActionLabel="Browse Seasonal Trending"
      on:statusChange={(e) => handleLibraryStatusChange(e.detail)}
      on:sortChange={(e) => {
        librarySortBy = e.detail.sortBy;
        librarySortDir = e.detail.sortDir;
        fetchLibrary(true);
      }}
      bind:unratedOnly={libraryUnrated}
      on:unratedChange={() => fetchLibrary(true)}
      on:bulkComplete={() => fetchLibrary(true)}
      on:retry={() => fetchLibrary(true)}
      on:loadMore={() => fetchLibrary(false)}
      on:emptyAction={() => handleModeChange('trending')}
    />
  {:else if mode === 'for-you'}
    {#if loading && forYouItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5 animate-pulse">
        {#each Array(10) as _}
          <div class="aspect-[2/3] glass-card"></div>
        {/each}
      </div>
    {:else if error}
      <div class="glass-card p-6 text-center">
        <p class="text-sm text-rose-400">{error}</p>
        <button
          type="button"
          on:click={() => fetchForYou()}
          class="mt-3 glass-control"
        >
          Try Again
        </button>
      </div>
    {:else if forYouInsufficient}
      <div class="glass-card p-10 text-center space-y-3">
        <p class="text-sm font-medium text-slate-200">
          Rate or complete at least {forYouMinRequired} anime to unlock personalized recommendations
          ({forYouCurrentCount}/{forYouMinRequired}).
        </p>
        <button
          type="button"
          on:click={() => handleModeChange('discover')}
          class="glass-control"
        >
          Browse Discover
        </button>
      </div>
    {:else if forYouItems.length === 0}
      <div class="glass-card p-12 text-center text-slate-400">
        <p class="text-sm font-medium">No personalized anime recommendations found yet.</p>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5">
        {#each forYouItems as item (item.anilist_id)}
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
            reason={item.reason}
          />
        {/each}
      </div>
    {/if}

  {:else if mode === 'trending'}
    <!-- Trending Items Grid -->
    {#if loading && trendingItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5 animate-pulse">
        {#each Array(10) as _}
          <div class="aspect-[2/3] glass-card"></div>
        {/each}
      </div>
    {:else if error}
      <div class="glass-card p-6 text-center">
        <p class="text-sm text-rose-400">{error}</p>
        <button
          type="button"
          on:click={() => fetchTrending(true)}
          class="mt-3 glass-control"
        >
          Try Again
        </button>
      </div>
    {:else if trendingItems.length === 0}
      <div class="glass-card p-12 text-center text-slate-400">
        <p class="text-sm font-medium">No trending anime found for this season.</p>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5">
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
            class="glass-control px-5 disabled:opacity-50"
          >
            {loadingMore ? 'Loading...' : 'Load More Season Anime'}
          </button>
        </div>
      {/if}
    {/if}

  {:else if mode === 'discover'}
    <!-- Discover Filters -->
    <div class="space-y-4">
      <!-- Filter Panel -->
      <FilterPanel
        activeCount={activeDiscoverFiltersCount}
        chips={animeChips}
        hasPendingChanges={isFilterDirty}
        on:removeChip={(e) => removeAnimeChip(e.detail)}
        on:apply={() => fetchDiscover(true)}
        on:reset={resetDiscoverFilters}
      >
        <div class="space-y-4">
          <!-- Prominent Season & Year Focus Row -->
          <div class="glass-inset p-4 space-y-4">
            <div class="grid grid-cols-1 lg:grid-cols-2 gap-5 items-start">
              <!-- Season Selector Pills -->
              <div>
                <div class="flex items-center justify-between mb-2">
                  <span class="bento-label">Broadcast Season</span>
                  {#if season}
                    <button
                      type="button"
                      on:click={() => (season = '')}
                      class="text-[11px] text-slate-400 hover:text-white transition-colors"
                    >
                      Clear season
                    </button>
                  {/if}
                </div>
                <div class="grid grid-cols-4 gap-2">
                  {#each [
                    { id: 'WINTER', label: 'Winter', sub: 'Jan–Mar' },
                    { id: 'SPRING', label: 'Spring', sub: 'Apr–Jun' },
                    { id: 'SUMMER', label: 'Summer', sub: 'Jul–Sep' },
                    { id: 'FALL', label: 'Fall', sub: 'Oct–Dec' }
                  ] as s (s.id)}
                    {@const active = season === s.id}
                    <button
                      type="button"
                      on:click={() => (season = active ? '' : s.id)}
                      class="p-2.5 rounded-[12px] border text-center transition-all flex flex-col items-center gap-0.5 {active
                        ? 'glass-control-active'
                        : 'bg-white/[0.03] border-white/[0.08] text-slate-300 hover:bg-white/[0.07]'}"
                    >
                      <span class="text-xs font-bold">{s.label}</span>
                      <span class="text-[10px] text-slate-400 font-mono">{s.sub}</span>
                    </button>
                  {/each}
                </div>
              </div>

              <!-- Year Quick-Select & Range -->
              <div class="space-y-3">
                <div class="flex items-center justify-between">
                  <span class="bento-label">Season Year</span>
                  <div class="flex items-center gap-1 flex-wrap">
                    {#each Array.from({ length: 5 }, (_, i) => MAX_YEAR - i) as yr (yr)}
                      {@const isExactYear = yearFrom === yr && yearTo === yr}
                      <button
                        type="button"
                        on:click={() => {
                          if (isExactYear) {
                            yearFrom = MIN_YEAR;
                            yearTo = MAX_YEAR;
                          } else {
                            yearFrom = yr;
                            yearTo = yr;
                          }
                        }}
                        class="px-2 py-0.5 rounded-[7px] text-[11px] font-mono font-semibold border transition-colors {isExactYear
                          ? 'glass-control-active'
                          : 'bg-white/[0.04] border-white/10 text-slate-400 hover:text-white'}"
                      >
                        {yr}
                      </button>
                    {/each}
                  </div>
                </div>

                <RangeSlider
                  label="Year Span"
                  min={MIN_YEAR}
                  max={MAX_YEAR}
                  bind:valueMin={yearFrom}
                  bind:valueMax={yearTo}
                />
              </div>
            </div>
          </div>

          <!-- Tri-State Genre Pills -->
          <TriStateGenreFilter genres={ANIME_GENRES} bind:selectedGenres bind:excludedGenres />

          <!-- Dropdowns & Secondary Fields Grid -->
          <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3 pt-2">
            <div>
              <label for="anime-sort" class="block text-[11px] font-medium text-slate-400 mb-1">Sort Field</label>
              <select
                id="anime-sort"
                bind:value={sort}
                class="glass-input w-full"
              >
                {#if scoreSource === 'anilist'}
                  <option value="popularity">Popularity (AniList)</option>
                  <option value="anilist_score">AniList Score</option>
                {:else}
                  <option value="mal_members">MAL Members</option>
                  <option value="mal_score">MAL Score</option>
                {/if}
                <option value="season_year">Release Year</option>
                <option value="title">Title</option>
              </select>
            </div>

            <div>
              <label for="anime-sort-dir" class="block text-[11px] font-medium text-slate-400 mb-1">Sort Order</label>
              <select
                id="anime-sort-dir"
                bind:value={sortDir}
                class="glass-input w-full"
              >
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </select>
            </div>

            <div>
              <label for="anime-format" class="block text-[11px] font-medium text-slate-400 mb-1">Format</label>
              <select
                id="anime-format"
                bind:value={format}
                class="glass-input w-full"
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
              <label for="anime-status" class="block text-[11px] font-medium text-slate-400 mb-1">Status</label>
              <select
                id="anime-status"
                bind:value={status}
                class="glass-input w-full"
              >
                <option value="">All Statuses</option>
                <option value="FINISHED">Finished</option>
                <option value="RELEASING">Releasing</option>
                <option value="NOT_YET_RELEASED">Not Yet Released</option>
                <option value="CANCELLED">Cancelled</option>
              </select>
            </div>

            <div>
              <label for="anime-studio" class="block text-[11px] font-medium text-slate-400 mb-1">Studio</label>
              <input
                id="anime-studio"
                type="text"
                bind:value={studio}
                placeholder="e.g. Bones, Mappa"
                class="glass-input w-full"
              />
            </div>

            <div class="sm:col-span-2 lg:col-span-1">
              <div class="flex items-center justify-between mb-1 gap-2">
                <span class="text-[11px] font-medium text-indigo-300">Min Score</span>
                <div
                  class="flex items-center rounded-lg bg-black/40 p-0.5 border border-white/10"
                  role="group"
                  aria-label="Score source"
                >
                  <button
                    type="button"
                    aria-pressed={scoreSource === 'anilist'}
                    on:click={() => switchScoreSource('anilist')}
                    class="px-2 py-0.5 rounded-[6px] text-[11px] font-semibold transition-all {scoreSource === 'anilist'
                      ? 'bg-sky-400/20 text-sky-300 border border-sky-400/40 shadow-sm'
                      : 'text-slate-400 hover:text-slate-200 border border-transparent'}"
                  >
                    AniList
                  </button>
                  <button
                    type="button"
                    aria-pressed={scoreSource === 'mal'}
                    on:click={() => switchScoreSource('mal')}
                    class="px-2 py-0.5 rounded-[6px] text-[11px] font-semibold transition-all {scoreSource === 'mal'
                      ? 'bg-blue-500/20 text-blue-300 border border-blue-400/40 shadow-sm'
                      : 'text-slate-400 hover:text-slate-200 border border-transparent'}"
                  >
                    MAL
                  </button>
                </div>
                {#if minScore}
                  <span class="text-[11px] font-mono text-indigo-300 font-bold">{minScore}★+</span>
                {/if}
              </div>
              <div class="flex flex-wrap gap-1">
                {#each [
                  { val: '', label: 'Any' },
                  { val: '6', label: '6+' },
                  { val: '7', label: '7+' },
                  { val: '7.5', label: '7.5+' },
                  { val: '8', label: '8+' },
                  { val: '8.5', label: '8.5+' }
                ] as r}
                  {@const active = minScore === r.val}
                  <button
                    type="button"
                    on:click={() => { minScore = active && r.val ? '' : r.val; }}
                    class="px-2 py-0.5 rounded-[7px] text-[11px] font-mono font-medium transition-all {active
                      ? 'bg-indigo-600/30 text-indigo-200 border border-indigo-500/50 font-bold shadow-sm'
                      : 'bg-white/[0.04] text-slate-300 border border-white/10 hover:bg-white/[0.08]'}"
                  >
                    {r.label}
                  </button>
                {/each}
              </div>
            </div>
          </div>
        </div>
      </FilterPanel>
    </div>

    <!-- Discover Items Grid -->
    {#if loading && discoverItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5 animate-pulse">
        {#each Array(10) as _}
          <div class="aspect-[2/3] glass-card"></div>
        {/each}
      </div>
    {:else if error}
      <div class="glass-card p-6 text-center">
        <p class="text-sm text-rose-400">{error}</p>
        <button
          type="button"
          on:click={() => fetchDiscover(true)}
          class="mt-3 glass-control"
        >
          Try Again
        </button>
      </div>
    {:else if discoverItems.length === 0}
      <div class="glass-card p-12 text-center text-slate-400">
        <p class="text-sm font-medium">No anime match your search criteria or filters.</p>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-3.5 sm:gap-5">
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
            class="glass-control px-5 disabled:opacity-50"
          >
            {loadingMore ? 'Loading...' : 'Load More'}
          </button>
        </div>
      {/if}
    {/if}
  {/if}
</section>
