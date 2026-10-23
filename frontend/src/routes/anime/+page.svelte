<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type AnimeCardItem,
    type LibraryEntryResponse
  } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';
  import RangeSlider from '$lib/components/tracking/RangeSlider.svelte';
  import { getDiscoverState, saveDiscoverState, clearOtherSections } from '$lib/stores/discoverState';

  // Mode: library | trending | discover
  let mode: 'library' | 'trending' | 'discover' = 'trending';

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
  let format = '';
  let status = '';
  let selectedGenres: string[] = [];
  let excludedGenres: string[] = [];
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
      excludedGenres = [...excludedGenres, g];
    } else if (excludedGenres.includes(g)) {
      excludedGenres = excludedGenres.filter((item) => item !== g);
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
      excludedGenres,
      yearFrom,
      yearTo,
      runtimeMin: null,
      runtimeMax: null,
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
    (format ? 1 : 0) +
    (status ? 1 : 0) +
    selectedGenres.length +
    excludedGenres.length +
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
          format: format || undefined,
          status: status || undefined,
          genre: selectedGenres.length > 0 ? selectedGenres : undefined,
          excluded_genre: excludedGenres.length > 0 ? excludedGenres : undefined,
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

  function handleModeChange(newMode: 'library' | 'trending' | 'discover') {
    if (mode === newMode) return;
    mode = newMode;
    nextCursor = null;
    error = null;
    syncUrl();

    if (mode === 'library') {
      fetchLibrary(true);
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
    format = '';
    status = '';
    selectedGenres = [];
    excludedGenres = [];
    hiddenStatuses = [];
    studio = '';
    minScore = '';
    sort = 'popularity';
    sortDir = 'desc';
    fetchDiscover(true);
  }

  onMount(() => {
    clearOtherSections('anime');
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
      if (saved.yearFrom != null) yearFrom = saved.yearFrom;
      if (saved.yearTo != null) yearTo = saved.yearTo;
      hiddenStatuses = saved.hiddenStatuses || [];
      if (saved.minRating != null) minScore = String(saved.minRating);
      if (saved.sortBy) sort = saved.sortBy as any;
      if (saved.sortDir) sortDir = saved.sortDir;
      if (saved.hideUnreleased !== undefined) {
        hideUnreleased = saved.hideUnreleased;
      }
      if (saved.mode === 'trending') {
        trendingItems = saved.items || [];
      } else if (saved.mode === 'discover') {
        discoverItems = saved.items || [];
      }
      nextCursor = saved.cursor || null;
    }

    if (urlTab === 'library' || urlTab === 'trending' || urlTab === 'discover') {
      mode = urlTab;
    }
    if (urlStatus && ['watching', 'completed', 'plan_to_watch', 'dropped'].includes(urlStatus)) {
      libraryStatus = urlStatus as any;
    }

    if (mode === 'library') {
      fetchLibrary(true);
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
      <p class="text-sm text-slate-400 mt-1">
        Local AniList & MyAnimeList catalog with dual-score tracking and seasonal trending.
      </p>
    </div>

    <!-- Mode Selector Tabs (Uniform: Discover | Seasonal Trending | My Library) -->
    <div class="glass-inset p-1 flex items-center gap-1 self-start sm:self-auto">
      <button
        type="button"
        on:click={() => handleModeChange('discover')}
        class="px-3.5 py-1.5 rounded-[10px] text-xs font-semibold transition-all {mode === 'discover'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        Discover
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('trending')}
        class="px-3.5 py-1.5 rounded-[10px] text-xs font-semibold transition-all {mode === 'trending'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        Seasonal Trending
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('library')}
        class="px-3.5 py-1.5 rounded-[10px] text-xs font-semibold transition-all {mode === 'library'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        My Library
      </button>
    </div>
  </div>

  <!-- Hide Statuses Bar for Trending & Discover -->
  {#if mode === 'trending' || mode === 'discover'}
    <div class="flex items-center gap-2 flex-wrap text-xs pt-1">
      <span class="text-slate-400 font-medium">Hide from list:</span>
      {#each STATUS_PILLS as st}
        {@const isHidden = hiddenStatuses.includes(st.id)}
        <button
          type="button"
          on:click={() => toggleHideStatus(st.id)}
          class="{isHidden
            ? 'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[8px] text-xs font-semibold bg-rose-500/20 text-rose-300 border border-rose-400/40 shadow-sm'
            : 'meta-chip'}"
        >
          {isHidden ? `✕ ${st.label}` : st.label}
        </button>
      {/each}
    </div>
  {/if}

  {#if mode === 'library'}
    <!-- Library Status Tabs -->
    <div class="glass-inset p-1 inline-flex flex-wrap items-center gap-1">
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
          class="px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all whitespace-nowrap {libraryStatus === tab.id
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {tab.label}
        </button>
      {/each}
    </div>

    <!-- Library Content -->
    {#if loading && libraryItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5 animate-pulse">
        {#each Array(10) as _}
          <div class="aspect-[2/3] glass-card"></div>
        {/each}
      </div>
    {:else if error}
      <div class="glass-card p-6 text-center">
        <p class="text-sm text-rose-400">{error}</p>
        <button
          type="button"
          on:click={() => fetchLibrary(true)}
          class="mt-3 glass-control"
        >
          Try Again
        </button>
      </div>
    {:else if libraryItems.length === 0}
      <div class="glass-card p-12 text-center text-slate-400">
        <p class="text-sm font-medium">No anime found in this library category.</p>
        <button
          type="button"
          on:click={() => handleModeChange('trending')}
          class="mt-4 btn-primary-action"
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
            tmdbRating={(item as any).tmdb_vote_average ?? null}
            imdbRating={(item as any).imdb_rating ?? null}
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
            class="glass-control px-5 disabled:opacity-50"
          >
            {loadingMore ? 'Loading...' : 'Load More'}
          </button>
        </div>
      {/if}
    {/if}

  {:else if mode === 'trending'}
    <!-- Trending Season Subheading -->
    {#if trendingSeason && trendingYear}
      <div class="flex items-center justify-between text-xs text-slate-400 border-b border-white/[0.08] pb-2">
        <span class="font-semibold text-slate-200">
          Ranked by MAL Members & AniList Popularity — {trendingSeason} {trendingYear}
        </span>
      </div>
    {/if}

    <!-- Trending Items Grid -->
    {#if loading && trendingItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5 animate-pulse">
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
      <div class="flex items-center justify-between">
        <label class="flex items-center gap-2 cursor-pointer select-none text-xs text-slate-300">
          <input
            type="checkbox"
            bind:checked={hideUnreleased}
            on:change={() => fetchDiscover(true)}
            class="rounded border-white/15 bg-[#080a12] text-indigo-500 focus:ring-0 w-3.5 h-3.5"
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
          <!-- Prominent Season & Year Focus Row -->
          <div class="glass-inset p-4 space-y-4">
            <div class="grid grid-cols-1 lg:grid-cols-2 gap-5 items-start">
              <!-- Season Selector Pills -->
              <div>
                <div class="flex items-center justify-between mb-2">
                  <span class="bento-label text-sky-400">Broadcast Season</span>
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
                  <span class="bento-label text-indigo-400">Season Year</span>
                  <div class="flex items-center gap-1 flex-wrap">
                    {#each [2027, 2026, 2025, 2024, 2023] as yr (yr)}
                      {@const isExactYear = yearFrom === yr && yearTo === yr}
                      <button
                        type="button"
                        on:click={() => {
                          if (isExactYear) {
                            yearFrom = 1960;
                            yearTo = 2027;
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
                  min={1960}
                  max={2027}
                  bind:valueMin={yearFrom}
                  bind:valueMax={yearTo}
                />
              </div>
            </div>
          </div>

          <!-- Tri-State Genre Pills -->
          <div>
            <div class="flex items-center justify-between mb-2">
              <span class="bento-label">Genres (Include / Exclude)</span>
              <span class="text-[10px] text-slate-400">Click to include (+), click again to exclude (−)</span>
            </div>
            <div class="flex flex-wrap gap-1.5">
              {#each ANIME_GENRES as g}
                {@const isIncluded = selectedGenres.includes(g)}
                {@const isExcluded = excludedGenres.includes(g)}
                <button
                  type="button"
                  on:click={() => toggleGenre(g)}
                  class="{isIncluded
                    ? 'meta-chip bg-indigo-600/30 text-indigo-200 border-indigo-500/50 font-semibold shadow-sm'
                    : isExcluded
                      ? 'meta-chip bg-rose-600/30 text-rose-200 border-rose-500/50 font-semibold shadow-sm'
                      : 'meta-chip'}"
                  title={isIncluded ? 'Click to exclude' : isExcluded ? 'Click to clear' : 'Click to include'}
                >
                  {#if isIncluded}+ {g}{:else if isExcluded}− {g}{:else}{g}{/if}
                </button>
              {/each}
            </div>
          </div>

          <!-- Dropdowns & Secondary Fields Grid -->
          <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3 pt-2">
            <div>
              <label for="anime-sort" class="block text-[11px] font-medium text-slate-400 mb-1">Sort Field</label>
              <select
                id="anime-sort"
                bind:value={sort}
                class="glass-input w-full"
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
              <div class="flex items-center justify-between mb-1">
                <span class="text-[11px] font-medium text-indigo-300">Min Score</span>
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
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5 animate-pulse">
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
            class="glass-control px-5 disabled:opacity-50"
          >
            {loadingMore ? 'Loading...' : 'Load More'}
          </button>
        </div>
      {/if}
    {/if}
  {/if}
</section>
