<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type ScreenCardItem,
    type LibraryEntryResponse
  } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';
  import RangeSlider from '$lib/components/tracking/RangeSlider.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { getDiscoverState, saveDiscoverState, clearOtherSections } from '$lib/stores/discoverState';

  export let section: 'movie' | 'tv';

  const sectionTitle = section === 'movie' ? 'Movies' : 'TV Shows';
  const sectionDesc =
    section === 'movie'
      ? 'Browse, track, and discover movies with combined TMDB and IMDb ratings.'
      : 'Browse, track, and discover television series with combined TMDB and IMDb ratings.';

  let mode: 'library' | 'trending' | 'discover' = 'discover';

  // Library state
  let libraryStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | '' = '';
  let libraryItems: LibraryEntryResponse[] = [];

  // Shared Trending & Discover filters
  let hiddenStatuses: string[] = [];
  let hideUnreleased = false;

  const STATUS_PILLS = [
    { id: 'watching', label: 'Watching' },
    { id: 'completed', label: 'Completed' },
    { id: 'plan_to_watch', label: 'Plan to Watch' },
    { id: 'dropped', label: 'Dropped' }
  ];

  const MOVIE_GENRES = [
    'Action', 'Adventure', 'Animation', 'Comedy', 'Crime', 'Documentary',
    'Drama', 'Family', 'Fantasy', 'History', 'Horror', 'Music',
    'Mystery', 'Romance', 'Science Fiction', 'Thriller', 'War', 'Western'
  ];

  const TV_GENRES = [
    'Action & Adventure', 'Animation', 'Comedy', 'Crime', 'Documentary',
    'Drama', 'Family', 'Kids', 'Mystery', 'News', 'Reality',
    'Sci-Fi & Fantasy', 'Soap', 'Talk', 'War & Politics', 'Western'
  ];

  $: availableGenres = section === 'movie' ? MOVIE_GENRES : TV_GENRES;

  const MIN_YEAR = 1970;
  const MAX_YEAR = 2027;

  // Unified Discover state (either IMDb or TMDB rating filters)
  let items: ScreenCardItem[] = [];
  let selectedGenres: string[] = [];
  let excludedGenres: string[] = [];
  let yearFrom: number = MIN_YEAR;
  let yearTo: number = MAX_YEAR;
  let runtimeMin: number = 0;
  let runtimeMax: number = 300;
  let ratingSource: 'imdb' | 'tmdb' = 'imdb';
  let minTmdbRating = '';
  let minTmdbVotes = '';
  let minImdbRating = '';
  let minImdbVotes = '';
  let sortBy = 'popularity';
  let sortDir: 'desc' | 'asc' = 'desc';
  let searchQuery = '';

  let nextCursor: string | null = null;
  let loading = false;
  let loadingMore = false;
  let error: string | null = null;
  let activeRequestId = 0;

  function switchRatingSource(newSource: 'imdb' | 'tmdb') {
    if (ratingSource === newSource) return;
    ratingSource = newSource;
    if (newSource === 'imdb') {
      minTmdbRating = '';
      minTmdbVotes = '';
      if (sortBy === 'tmdb_rating' || sortBy === 'tmdb_votes') {
        sortBy = 'popularity';
      }
    } else {
      minImdbRating = '';
      minImdbVotes = '';
      if (sortBy === 'imdb_wr' || sortBy === 'imdb_rating' || sortBy === 'imdb_votes') {
        sortBy = 'popularity';
      }
    }
    persistCurrentState();
  }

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
    fetchDiscoverOrTrending(true);
  }

  function handleToggleHideUnreleased() {
    fetchDiscoverOrTrending(true);
  }

  function persistCurrentState() {
    saveDiscoverState(section, {
      mode,
      libraryStatus,
      query: searchQuery,
      selectedGenres,
      excludedGenres,
      yearFrom,
      yearTo,
      runtimeMin,
      runtimeMax,
      minRating: minTmdbRating ? Number(minTmdbRating) : null,
      minVotes: minTmdbVotes ? Number(minTmdbVotes) : null,
      minImdbRating: minImdbRating ? Number(minImdbRating) : null,
      minImdbVotes: minImdbVotes ? Number(minImdbVotes) : null,
      ratingSource,
      hiddenStatuses,
      hideUnreleased,
      sortBy,
      sortDir,
      items,
      tmdbItems: items,
      cursor: nextCursor
    });
  }

  function syncUrl() {
    const params = new URLSearchParams();
    if (mode !== 'discover') params.set('tab', mode);
    if (mode === 'library' && libraryStatus) params.set('status', libraryStatus);
    const qs = params.toString();
    const newUrl = qs ? `?${qs}` : window.location.pathname;
    if (window.location.search !== (qs ? `?${qs}` : '')) {
      goto(newUrl, { replaceState: true, noScroll: true, keepFocus: true });
    }
  }

  $: activeFiltersCount =
    selectedGenres.length +
    excludedGenres.length +
    (yearFrom !== MIN_YEAR || yearTo !== MAX_YEAR ? 1 : 0) +
    (runtimeMin !== 0 || runtimeMax !== 300 ? 1 : 0) +
    (ratingSource === 'imdb'
      ? (minImdbRating ? 1 : 0) + (minImdbVotes ? 1 : 0)
      : (minTmdbRating ? 1 : 0) + (minTmdbVotes ? 1 : 0)) +
    (hideUnreleased ? 1 : 0) +
    (hiddenStatuses.length > 0 ? 1 : 0) +
    (sortBy !== 'popularity' || sortDir !== 'desc' ? 1 : 0);

  function buildSortParam(): string {
    const releaseField = section === 'movie' ? 'primary_release_date' : 'first_air_date';
    if (sortBy === 'release_date') return `${releaseField}.${sortDir}`;
    if (sortBy === 'tmdb_rating') return `vote_average.${sortDir}`;
    if (sortBy === 'tmdb_votes') return `vote_count.${sortDir}`;
    if (sortBy === 'imdb_rating') return `imdb_rating.${sortDir}`;
    if (sortBy === 'imdb_votes') return `imdb_votes.${sortDir}`;
    if (sortBy === 'imdb_wr') return `imdb_wr.${sortDir}`;
    return `popularity.${sortDir}`;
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
      persistCurrentState();
    }
  }

  async function fetchDiscoverOrTrending(reset = false) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset) {
      items = [];
      nextCursor = null;
    }

    const trimmedQuery = searchQuery.trim();
    const effectiveMode =
      mode === 'trending' ? 'trending' : trimmedQuery ? 'search' : 'discover';

    const queryParams: Record<string, any> = {
      mode: effectiveMode,
      cursor: reset ? undefined : (nextCursor ?? undefined),
      q: effectiveMode === 'search' ? trimmedQuery : undefined,
      exclude_status: hiddenStatuses.length > 0 ? hiddenStatuses : undefined,
      hide_unreleased: hideUnreleased || undefined
    };

    if (effectiveMode === 'discover') {
      if (selectedGenres.length > 0) queryParams.genre = selectedGenres;
      if (excludedGenres.length > 0) queryParams.excluded_genre = excludedGenres;
      if (yearFrom !== MIN_YEAR) queryParams.year_from = yearFrom;
      if (yearTo !== MAX_YEAR) queryParams.year_to = yearTo;
      if (runtimeMin !== 0) queryParams.runtime_min = runtimeMin;
      if (runtimeMax !== 300) queryParams.runtime_max = runtimeMax;
      if (ratingSource === 'imdb') {
        if (minImdbRating) queryParams.min_imdb_rating = Number(minImdbRating);
        if (minImdbVotes) queryParams.min_imdb_votes = Number(minImdbVotes);
      } else {
        if (minTmdbRating) queryParams.min_rating = Number(minTmdbRating);
        if (minTmdbVotes) queryParams.min_votes = Number(minTmdbVotes);
      }
      queryParams.sort_by = buildSortParam();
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
      items = reset ? data.items : [...items, ...data.items];
      nextCursor = data.next_cursor ?? null;
      persistCurrentState();
      resolveMissingPosters(data.items);
    }
  }

  async function resolveMissingPosters(newItems: ScreenCardItem[]) {
    const missing = newItems.filter(
      (it) => it.imdb_id && (!it.poster_path || it.tmdb_vote_average == null || it.tmdb_id === 0)
    );
    if (missing.length === 0) return;

    for (let i = 0; i < missing.length; i += 50) {
      const chunk = missing.slice(i, i + 50).map((it) => it.imdb_id as string);
      try {
        const { data } = await api.GET('/api/v1/imdb/posters', {
          params: {
            query: {
              tconst: chunk,
              section
            }
          }
        });
        if (data && data.posters) {
          items = items.map((it) => {
            if (it.imdb_id && data.posters[it.imdb_id]) {
              const p = data.posters[it.imdb_id];
              return {
                ...it,
                poster_path: it.poster_path || p.poster_path,
                tmdb_id: it.tmdb_id && it.tmdb_id > 0 ? it.tmdb_id : (p.tmdb_id ?? it.tmdb_id),
                tmdb_vote_average:
                  it.tmdb_vote_average != null ? it.tmdb_vote_average : (p.tmdb_vote_average ?? null)
              };
            }
            return it;
          });
          persistCurrentState();
        }
      } catch {
        // Ignore background poster resolution error
      }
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
    } else {
      fetchDiscoverOrTrending(true);
    }
    persistCurrentState();
  }

  function resetFilters() {
    selectedGenres = [];
    excludedGenres = [];
    yearFrom = MIN_YEAR;
    yearTo = MAX_YEAR;
    runtimeMin = 0;
    runtimeMax = 300;
    minTmdbRating = '';
    minTmdbVotes = '';
    minImdbRating = '';
    minImdbVotes = '';
    ratingSource = 'imdb';
    sortBy = 'popularity';
    sortDir = 'desc';
    hiddenStatuses = [];
    hideUnreleased = false;
    fetchDiscoverOrTrending(true);
  }

  onMount(() => {
    clearOtherSections(section);
    const urlTab = $page.url.searchParams.get('tab');
    if (urlTab === 'library' || urlTab === 'trending' || urlTab === 'discover') {
      mode = urlTab;
    }
    const urlStatus = $page.url.searchParams.get('status');
    if (
      urlStatus === 'watching' ||
      urlStatus === 'completed' ||
      urlStatus === 'plan_to_watch' ||
      urlStatus === 'dropped'
    ) {
      libraryStatus = urlStatus;
    }

    const saved = getDiscoverState(section);
    const canRestoreSaved =
      saved && saved.items && saved.items.length > 0 && (!urlTab || urlTab === saved.mode);
    if (canRestoreSaved) {
      mode = (saved.mode as any) || mode;
      searchQuery = saved.query || '';
      selectedGenres = saved.selectedGenres || [];
      excludedGenres = saved.excludedGenres || [];
      yearFrom = Math.max(MIN_YEAR, saved.yearFrom ?? MIN_YEAR);
      yearTo = saved.yearTo ?? MAX_YEAR;
      runtimeMin = saved.runtimeMin ?? 0;
      runtimeMax = saved.runtimeMax ?? 300;
      minTmdbRating = saved.minRating != null ? String(saved.minRating) : '';
      minTmdbVotes = saved.minVotes != null ? String(saved.minVotes) : '';
      minImdbRating = saved.minImdbRating != null ? String(saved.minImdbRating) : '';
      minImdbVotes = saved.minImdbVotes != null ? String(saved.minImdbVotes) : '';
      if (saved.ratingSource) {
        ratingSource = saved.ratingSource;
      } else if (saved.minRating != null || saved.minVotes != null || saved.sortBy?.startsWith('tmdb_')) {
        ratingSource = 'tmdb';
      } else {
        ratingSource = 'imdb';
      }
      hiddenStatuses = saved.hiddenStatuses || [];
      hideUnreleased = Boolean(saved.hideUnreleased);
      sortBy = saved.sortBy || 'popularity';
      sortDir = saved.sortDir || 'desc';
      items = saved.items;
      nextCursor = saved.cursor;

      if (mode === 'library') {
        fetchLibrary(true);
      } else {
        resolveMissingPosters(items);
      }
    } else if (mode === 'library') {
      fetchLibrary(true);
    } else {
      fetchDiscoverOrTrending(true);
    }
  });
</script>

<svelte:head>
  <title>{sectionTitle} — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <!-- Section Header & Mode Navigation -->
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">{sectionTitle}</h1>
      <p class="text-sm text-slate-400 mt-1">{sectionDesc}</p>
    </div>

    <!-- Mode Selector Tabs -->
    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start sm:self-auto">
      <button
        type="button"
        on:click={() => handleModeChange('discover')}
        class="px-4 py-1.5 rounded-[10px] text-xs font-semibold transition-all {mode === 'discover'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        Discover
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('trending')}
        class="px-4 py-1.5 rounded-[10px] text-xs font-semibold transition-all {mode === 'trending'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        Trending
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('library')}
        class="px-4 py-1.5 rounded-[10px] text-xs font-semibold transition-all {mode === 'library'
          ? 'glass-control-active'
          : 'text-slate-400 hover:text-white'}"
      >
        My Library
      </button>
    </div>
  </div>

  <!-- Search Bar (Only shown for Trending and Discover modes) -->
  {#if mode !== 'library'}
    <div class="relative">
      <input
        type="text"
        bind:value={searchQuery}
        on:keydown={(e) => e.key === 'Enter' && fetchDiscoverOrTrending(true)}
        placeholder="Search {sectionTitle.toLowerCase()} by title..."
        class="glass-input w-full pl-10 pr-24 py-2.5 text-sm"
      />
      <span class="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500">
        <Icon name="search" className="w-4 h-4" />
      </span>
      {#if searchQuery}
        <button
          type="button"
          on:click={() => {
            searchQuery = '';
            fetchDiscoverOrTrending(true);
          }}
          class="absolute right-14 top-1/2 -translate-y-1/2 text-xs text-slate-400 hover:text-white"
        >
          Clear
        </button>
      {/if}
      <button
        type="button"
        on:click={() => fetchDiscoverOrTrending(true)}
        class="absolute right-2 top-1/2 -translate-y-1/2 px-3 py-1 rounded-[8px] bg-indigo-500/80 hover:bg-indigo-500 text-white text-xs font-medium transition-colors"
      >
        Search
      </button>
    </div>
  {/if}

  <!-- Hide Statuses + Hide unreleased bar for Trending & Discover -->
  {#if mode === 'trending' || mode === 'discover'}
    <div class="flex flex-wrap items-center justify-between gap-3 text-xs pt-1">
      <div class="flex items-center gap-2 flex-wrap">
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

      <label class="inline-flex items-center gap-2 cursor-pointer text-xs text-slate-300 select-none">
        <input
          type="checkbox"
          bind:checked={hideUnreleased}
          on:change={handleToggleHideUnreleased}
          class="rounded bg-[#080a12] border-white/15 text-indigo-500 focus:ring-0"
        />
        <span>Hide unreleased</span>
      </label>
    </div>
  {/if}

  <!-- View Mode Content -->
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
          on:click={() => {
            libraryStatus = tab.id as any;
            syncUrl();
            fetchLibrary(true);
          }}
          class="px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all whitespace-nowrap {libraryStatus === tab.id
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {tab.label}
        </button>
      {/each}
    </div>

    <!-- Library Grid -->
    {#if loading && libraryItems.length === 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5 animate-pulse">
        {#each Array(10) as _}
          <div class="aspect-[2/3] glass-card"></div>
        {/each}
      </div>
    {:else if error}
      <div class="glass-card p-6 text-center">
        <p class="text-sm text-rose-400">{error}</p>
        <button type="button" on:click={() => fetchLibrary(true)} class="mt-3 glass-control">
          Try Again
        </button>
      </div>
    {:else if libraryItems.length === 0}
      <div class="glass-card p-12 text-center text-slate-400">
        <p class="text-sm font-medium">No {sectionTitle.toLowerCase()} found in this library category.</p>
        <button
          type="button"
          on:click={() => handleModeChange('discover')}
          class="mt-4 btn-primary-action"
        >
          Discover {sectionTitle}
        </button>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
        {#each libraryItems as item (item.media_id)}
          <MediaCard
            mediaId={item.media_id}
            kind={section}
            title={item.title}
            releaseYear={item.release_year ?? null}
            posterPath={item.poster_path ?? null}
            tmdbId={item.tmdb_id}
            anilistId={item.anilist_id}
            rating={item.title_rating ?? null}
            tmdbRating={(item as any).tmdb_vote_average ?? null}
            imdbRating={(item as any).imdb_rating ?? null}
            status={item.status}
            isAdult={item.is_adult}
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

  {:else}
    <!-- Trending / Discover Modes -->
    {#if mode === 'discover' && !searchQuery.trim()}
      <!-- Filter Panel for Discover Mode -->
      <FilterPanel
        activeCount={activeFiltersCount}
        on:apply={() => fetchDiscoverOrTrending(true)}
        on:reset={resetFilters}
      >
        <div class="space-y-4">
          <!-- Tri-State Genre Pills -->
          <div>
            <div class="flex items-center justify-between mb-2">
              <span class="bento-label">Genres (Include / Exclude)</span>
              <span class="text-[10px] text-slate-400">Click to include (+), click again to exclude (−)</span>
            </div>
            <div class="flex flex-wrap gap-1.5">
              {#each availableGenres as g}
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

          <!-- Dual Sliders: Year Span & Runtime -->
          <div class="grid grid-cols-1 md:grid-cols-2 gap-6 pt-2 pb-2">
            <RangeSlider
              label="Release Year"
              min={MIN_YEAR}
              max={MAX_YEAR}
              bind:valueMin={yearFrom}
              bind:valueMax={yearTo}
            />
            <RangeSlider
              label="Runtime (Minutes)"
              min={0}
              max={300}
              step={5}
              unit="min"
              bind:valueMin={runtimeMin}
              bind:valueMax={runtimeMax}
            />
          </div>

          <!-- Rating Source Filter Header & Toggle -->
          <div class="pt-2">
            <div class="flex items-center justify-between mb-2">
              <span class="bento-label">Rating Source</span>
              <div class="flex items-center rounded-lg bg-black/40 p-0.5 border border-white/10">
                <button
                  type="button"
                  on:click={() => switchRatingSource('imdb')}
                  class="flex items-center gap-1.5 px-3 py-1 rounded-[6px] text-xs font-semibold transition-all {ratingSource === 'imdb'
                    ? 'bg-amber-400/20 text-amber-300 border border-amber-400/40 shadow-sm'
                    : 'text-slate-400 hover:text-slate-200 border border-transparent'}"
                >
                  <Icon name="imdb" className="w-5 h-3 object-left" />
                  <span>IMDb</span>
                </button>
                <button
                  type="button"
                  on:click={() => switchRatingSource('tmdb')}
                  class="flex items-center gap-1.5 px-3 py-1 rounded-[6px] text-xs font-semibold transition-all {ratingSource === 'tmdb'
                    ? 'bg-cyan-400/20 text-cyan-300 border border-cyan-400/40 shadow-sm'
                    : 'text-slate-400 hover:text-slate-200 border border-transparent'}"
                >
                  <Icon name="tmdb" className="w-5 h-3 object-left" />
                  <span>TMDB</span>
                </button>
              </div>
            </div>

            <!-- Conditional Rating & Votes Clickable Preset Bars -->
            {#if ratingSource === 'imdb'}
              <!-- IMDb Presets -->
              <div class="space-y-3 p-3.5 rounded-[14px] bg-amber-500/[0.03] border border-amber-500/15">
                <div>
                  <div class="flex items-center justify-between mb-1.5">
                    <span class="text-xs font-semibold text-amber-300 flex items-center gap-1.5">
                      <Icon name="imdb" className="w-6 h-3 object-left" />
                      <span>IMDb Minimum Rating</span>
                    </span>
                    {#if minImdbRating}
                      <span class="text-[11px] font-mono text-amber-400 font-bold">{minImdbRating}★+</span>
                    {/if}
                  </div>
                  <div class="flex flex-wrap gap-1">
                    {#each [
                      { val: '', label: 'Any' },
                      { val: '5', label: '5+' },
                      { val: '6', label: '6+' },
                      { val: '6.5', label: '6.5+' },
                      { val: '7', label: '7+' },
                      { val: '7.5', label: '7.5+' },
                      { val: '8', label: '8+' },
                      { val: '8.5', label: '8.5+' }
                    ] as r}
                      {@const active = minImdbRating === r.val}
                      <button
                        type="button"
                        on:click={() => { minImdbRating = active && r.val ? '' : r.val; }}
                        class="px-2.5 py-1 rounded-[8px] text-xs font-mono font-medium transition-all {active
                          ? 'bg-amber-400/25 text-amber-200 border border-amber-400/50 font-bold shadow-sm'
                          : 'bg-white/[0.04] text-slate-300 border border-white/10 hover:bg-white/[0.08]'}"
                      >
                        {r.label}
                      </button>
                    {/each}
                  </div>
                </div>

                <div>
                  <div class="flex items-center justify-between mb-1.5">
                    <span class="text-xs font-semibold text-amber-300/90">IMDb Minimum Votes</span>
                    {#if minImdbVotes}
                      <span class="text-[11px] font-mono text-amber-400 font-bold">{Number(minImdbVotes).toLocaleString()}+</span>
                    {/if}
                  </div>
                  <div class="flex flex-wrap gap-1">
                    {#each [
                      { val: '', label: 'Any' },
                      { val: '100', label: '100+' },
                      { val: '500', label: '500+' },
                      { val: '1000', label: '1k+' },
                      { val: '5000', label: '5k+' },
                      { val: '10000', label: '10k+' },
                      { val: '25000', label: '25k+' },
                      { val: '50000', label: '50k+' },
                      { val: '100000', label: '100k+' }
                    ] as v}
                      {@const active = minImdbVotes === v.val}
                      <button
                        type="button"
                        on:click={() => { minImdbVotes = active && v.val ? '' : v.val; }}
                        class="px-2.5 py-1 rounded-[8px] text-xs font-mono font-medium transition-all {active
                          ? 'bg-amber-400/25 text-amber-200 border border-amber-400/50 font-bold shadow-sm'
                          : 'bg-white/[0.04] text-slate-300 border border-white/10 hover:bg-white/[0.08]'}"
                      >
                        {v.label}
                      </button>
                    {/each}
                  </div>
                </div>
              </div>
            {:else}
              <!-- TMDB Presets -->
              <div class="space-y-3 p-3.5 rounded-[14px] bg-cyan-500/[0.03] border border-cyan-500/15">
                <div>
                  <div class="flex items-center justify-between mb-1.5">
                    <span class="text-xs font-semibold text-cyan-300 flex items-center gap-1.5">
                      <Icon name="tmdb" className="w-6 h-3 object-left" />
                      <span>TMDB Minimum Rating</span>
                    </span>
                    {#if minTmdbRating}
                      <span class="text-[11px] font-mono text-cyan-400 font-bold">{minTmdbRating}★+</span>
                    {/if}
                  </div>
                  <div class="flex flex-wrap gap-1">
                    {#each [
                      { val: '', label: 'Any' },
                      { val: '5', label: '5+' },
                      { val: '6', label: '6+' },
                      { val: '6.5', label: '6.5+' },
                      { val: '7', label: '7+' },
                      { val: '7.5', label: '7.5+' },
                      { val: '8', label: '8+' },
                      { val: '8.5', label: '8.5+' }
                    ] as r}
                      {@const active = minTmdbRating === r.val}
                      <button
                        type="button"
                        on:click={() => { minTmdbRating = active && r.val ? '' : r.val; }}
                        class="px-2.5 py-1 rounded-[8px] text-xs font-mono font-medium transition-all {active
                          ? 'bg-cyan-400/25 text-cyan-200 border border-cyan-400/50 font-bold shadow-sm'
                          : 'bg-white/[0.04] text-slate-300 border border-white/10 hover:bg-white/[0.08]'}"
                      >
                        {r.label}
                      </button>
                    {/each}
                  </div>
                </div>

                <div>
                  <div class="flex items-center justify-between mb-1.5">
                    <span class="text-xs font-semibold text-cyan-300/90">TMDB Minimum Votes</span>
                    {#if minTmdbVotes}
                      <span class="text-[11px] font-mono text-cyan-400 font-bold">{Number(minTmdbVotes).toLocaleString()}+</span>
                    {/if}
                  </div>
                  <div class="flex flex-wrap gap-1">
                    {#each [
                      { val: '', label: 'Any' },
                      { val: '100', label: '100+' },
                      { val: '500', label: '500+' },
                      { val: '1000', label: '1k+' },
                      { val: '5000', label: '5k+' },
                      { val: '10000', label: '10k+' },
                      { val: '25000', label: '25k+' }
                    ] as v}
                      {@const active = minTmdbVotes === v.val}
                      <button
                        type="button"
                        on:click={() => { minTmdbVotes = active && v.val ? '' : v.val; }}
                        class="px-2.5 py-1 rounded-[8px] text-xs font-mono font-medium transition-all {active
                          ? 'bg-cyan-400/25 text-cyan-200 border border-cyan-400/50 font-bold shadow-sm'
                          : 'bg-white/[0.04] text-slate-300 border border-white/10 hover:bg-white/[0.08]'}"
                      >
                        {v.label}
                      </button>
                    {/each}
                  </div>
                </div>
              </div>
            {/if}
          </div>

          <!-- Sort Controls -->
          <div class="pt-2">
            <label for="discover-sort" class="block text-[11px] font-medium text-slate-400 mb-1">
              Sort By &amp; Direction
            </label>
            <div class="flex items-center gap-2 max-w-md">
              <select
                id="discover-sort"
                bind:value={sortBy}
                class="glass-input flex-1"
              >
                <option value="popularity">Popularity</option>
                {#if ratingSource === 'imdb'}
                  <option value="imdb_wr">IMDb Weighted Rating</option>
                  <option value="imdb_rating">IMDb Rating</option>
                  <option value="imdb_votes">IMDb Vote Count</option>
                {:else}
                  <option value="tmdb_rating">TMDB Rating</option>
                  <option value="tmdb_votes">TMDB Vote Count</option>
                {/if}
                <option value="release_date">Release Date</option>
              </select>
              <select
                id="discover-sort-dir"
                bind:value={sortDir}
                aria-label="Sort direction"
                class="glass-input w-28"
              >
                <option value="desc">Desc ↓</option>
                <option value="asc">Asc ↑</option>
              </select>
            </div>
          </div>
        </div>
      </FilterPanel>
    {/if}

    <!-- Items Grid -->
    {#if loading && items.length === 0}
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
          on:click={() => fetchDiscoverOrTrending(true)}
          class="mt-3 glass-control"
        >
          Try Again
        </button>
      </div>
    {:else if items.length === 0}
      <div class="glass-card p-12 text-center text-slate-400">
        <p class="text-sm font-medium">No {sectionTitle.toLowerCase()} found.</p>
        <button
          type="button"
          on:click={resetFilters}
          class="mt-4 glass-control"
        >
          Reset Filters
        </button>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
        {#each items as item, idx (item.imdb_id || item.tmdb_id || idx)}
          <MediaCard
            mediaId={null}
            kind={section}
            title={item.title}
            releaseYear={item.release_year ?? null}
            releaseDate={item.release_date ?? null}
            isUnreleasedOverride={item.is_unreleased ?? null}
            posterPath={item.poster_path ?? null}
            tmdbId={item.tmdb_id}
            tconst={item.imdb_id ?? null}
            tmdbRating={item.tmdb_vote_average ?? null}
            imdbRating={item.imdb_rating ?? null}
            status={item.library_status ?? null}
            rank={mode === 'trending' ? idx + 1 : null}
          />
        {/each}
      </div>

      {#if nextCursor}
        <div class="flex justify-center pt-4">
          <button
            type="button"
            on:click={() => fetchDiscoverOrTrending(false)}
            disabled={loadingMore}
            class="glass-control px-5 disabled:opacity-50"
          >
            {loadingMore ? 'Loading...' : `Load More ${sectionTitle}`}
          </button>
        </div>
      {/if}
    {/if}
  {/if}
</section>
