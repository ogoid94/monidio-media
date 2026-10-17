<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type AnimeCardItem, type LibraryEntryResponse } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';

  // Mode: library | trending | discover
  let mode: 'library' | 'trending' | 'discover' = 'trending';

  // Library State
  let libraryStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | '' = '';
  let libraryItems: LibraryEntryResponse[] = [];

  // Trending State
  let trendingItems: AnimeCardItem[] = [];
  let trendingSeason: string | null = null;
  let trendingYear: number | null = null;
  let isFallback = false;
  let actualSeason: string | null = null;
  let actualYear: number | null = null;

  // Discover State
  let discoverItems: AnimeCardItem[] = [];
  let q = '';
  let season = '';
  let seasonYear = '';
  let yearFrom = '';
  let yearTo = '';
  let format = '';
  let status = '';
  let genre = '';
  let studio = '';
  let minScore = '';
  let sort: 'popularity' | 'anilist_score' | 'mal_score' | 'mal_members' | 'season_year' | 'title' =
    'popularity';
  let sortDir: 'desc' | 'asc' = 'desc';

  // Shared Pagination & Async State
  let nextCursor: string | null = null;
  let loading = false;
  let loadingMore = false;
  let error: string | null = null;
  let activeRequestId = 0;
  let restoredFromSnapshot = false;

  export const snapshot = {
    capture: () => ({
      mode,
      libraryStatus,
      libraryItems,
      trendingItems,
      discoverItems,
      nextCursor,
      q,
      season,
      seasonYear,
      yearFrom,
      yearTo,
      genre,
      studio,
      format,
      status,
      minScore,
      sort,
      sortDir,
      trendingSeason,
      trendingYear,
      isFallback,
      actualSeason,
      actualYear
    }),
    restore: (val: any) => {
      restoredFromSnapshot = true;
      mode = val.mode;
      libraryStatus = val.libraryStatus;
      libraryItems = val.libraryItems;
      trendingItems = val.trendingItems;
      discoverItems = val.discoverItems;
      nextCursor = val.nextCursor;
      q = val.q;
      season = val.season;
      seasonYear = val.seasonYear;
      yearFrom = val.yearFrom;
      yearTo = val.yearTo;
      genre = val.genre;
      studio = val.studio;
      format = val.format;
      status = val.status;
      minScore = val.minScore;
      sort = val.sort;
      sortDir = val.sortDir;
      trendingSeason = val.trendingSeason;
      trendingYear = val.trendingYear;
      isFallback = val.isFallback;
      actualSeason = val.actualSeason;
      actualYear = val.actualYear;
    }
  };

  $: activeDiscoverFiltersCount =
    (season ? 1 : 0) +
    (seasonYear ? 1 : 0) +
    (yearFrom ? 1 : 0) +
    (yearTo ? 1 : 0) +
    (format ? 1 : 0) +
    (status ? 1 : 0) +
    (genre ? 1 : 0) +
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
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;

    if (apiErr || !data) {
      error = 'Failed to load seasonal trending anime.';
    } else {
      trendingItems = reset ? data.items : [...trendingItems, ...data.items];
      nextCursor = data.next_cursor ?? null;
      trendingSeason = data.season ?? null;
      trendingYear = data.season_year ?? null;
      isFallback = !!data.is_fallback;
      actualSeason = data.actual_season ?? null;
      actualYear = data.actual_year ?? null;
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

    const { data, error: apiErr } = await api.GET('/api/v1/anime', {
      params: {
        query: {
          q: q.trim() || undefined,
          season: season || undefined,
          season_year: seasonYear ? Number(seasonYear) : undefined,
          year_from: yearFrom ? Number(yearFrom) : undefined,
          year_to: yearTo ? Number(yearTo) : undefined,
          format: format || undefined,
          status: status || undefined,
          genre: genre.trim() || undefined,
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
    }
  }

  function handleModeChange(newMode: 'library' | 'trending' | 'discover') {
    if (mode === newMode) return;
    mode = newMode;
    nextCursor = null;
    syncUrl();

    if (mode === 'library') {
      fetchLibrary(true);
    } else if (mode === 'trending') {
      fetchTrending(true);
    } else {
      fetchDiscover(true);
    }
  }

  function resetDiscoverFilters() {
    q = '';
    season = '';
    seasonYear = '';
    yearFrom = '';
    yearTo = '';
    format = '';
    status = '';
    genre = '';
    studio = '';
    minScore = '';
    sort = 'popularity';
    sortDir = 'desc';
    fetchDiscover(true);
  }

  onMount(() => {
    if (!restoredFromSnapshot) {
      const urlTab = $page.url.searchParams.get('tab');
      if (urlTab === 'library' || urlTab === 'discover' || urlTab === 'trending') {
        mode = urlTab;
      }
      const urlStatus = $page.url.searchParams.get('status');
      if (urlStatus && ['watching', 'completed', 'plan_to_watch', 'dropped'].includes(urlStatus)) {
        libraryStatus = urlStatus as any;
      }

      if (mode === 'library') {
        fetchLibrary(true);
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
        Browse, track, and discover anime powered by AniList and MyAnimeList.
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

  {#if mode === 'library'}
    <!-- Library Status Filters -->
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
        <p class="text-sm font-medium">No anime in this library view yet.</p>
        <button
          type="button"
          on:click={() => handleModeChange('trending')}
          class="mt-4 px-4 py-2 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-500"
        >
          Check Current Season
        </button>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
        {#each libraryItems as item (item.media_id)}
          <MediaCard
            mediaId={item.media_id}
            kind="anime"
            title={item.title ?? 'Untitled Anime'}
            releaseYear={item.release_year ?? null}
            posterPath={item.poster_path ?? null}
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
    <!-- Seasonal Trending Header (D-5) -->
    <div class="flex items-center justify-between p-4 rounded-xl bg-gradient-to-r from-indigo-950/60 to-purple-950/40 border border-indigo-900/40">
      <div>
        <div class="flex items-center gap-2">
          <span class="px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider bg-indigo-600 text-white">
            Current Season
          </span>
          <h2 class="text-base font-bold text-neutral-100">
            {trendingSeason ? `${trendingSeason.charAt(0) + trendingSeason.slice(1).toLowerCase()} ${trendingYear ?? ''}` : 'Seasonal Trending'}
          </h2>
        </div>
        <p class="text-xs text-neutral-400 mt-1">
          Ranked by MyAnimeList member count with AniList popularity fallback.
        </p>
        {#if isFallback}
          <div class="mt-2 text-xs text-amber-300 bg-amber-950/60 border border-amber-800/60 rounded-lg p-2.5 flex items-center justify-between">
            <span>
              Current season ({actualSeason ? actualSeason.charAt(0) + actualSeason.slice(1).toLowerCase() : ''} {actualYear ?? ''}) entries are not present in this dataset snapshot. Showing {trendingSeason ? trendingSeason.charAt(0) + trendingSeason.slice(1).toLowerCase() : ''} {trendingYear ?? ''}.
            </span>
            <a href="/admin" class="ml-3 underline hover:text-amber-200 text-xs shrink-0 font-medium">
              Run Import in Admin &rarr;
            </a>
          </div>
        {/if}
      </div>
      <span class="text-xs text-neutral-400 hidden sm:inline">
        {trendingItems.length} shows loaded
      </span>
    </div>

    <!-- Trending Items Grid -->
    {#if loading && trendingItems.length === 0}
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
          on:click={() => fetchTrending(true)}
          class="mt-3 px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
        >
          Try Again
        </button>
      </div>
    {:else if trendingItems.length === 0}
      <div class="p-12 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
        <p class="text-sm font-medium">No anime found for the current season.</p>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
        {#each trendingItems as item, idx (item.anilist_id)}
          <div class="relative group">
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
            <!-- Rank Badge -->
            <span class="absolute top-2 left-2 z-10 px-2 py-0.5 rounded text-[11px] font-black bg-neutral-900/90 text-indigo-300 border border-indigo-500/40 shadow backdrop-blur-sm">
              #{idx + 1}
            </span>
          </div>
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
    <!-- Search Bar & Discover Filters (D-6) -->
    <div class="space-y-4">
      <div class="relative">
        <input
          type="text"
          bind:value={q}
          on:keydown={(e) => e.key === 'Enter' && fetchDiscover(true)}
          placeholder="Search full anime catalog by title, English name, or romaji..."
          class="w-full px-4 py-2.5 rounded-xl bg-neutral-900 border border-neutral-800 text-sm text-neutral-100 placeholder-neutral-500 focus:outline-none focus:border-indigo-500"
        />
        <button
          type="button"
          on:click={() => fetchDiscover(true)}
          class="absolute right-2.5 top-2.5 px-3 py-1 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-500"
        >
          Search
        </button>
      </div>

      <!-- Filter Panel -->
      <FilterPanel
        activeCount={activeDiscoverFiltersCount}
        on:apply={() => fetchDiscover(true)}
        on:reset={resetDiscoverFilters}
      >
        <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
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
            <label for="anime-year-from" class="block text-[11px] font-medium text-neutral-400 mb-1">Year Span</label>
            <div class="flex items-center gap-1.5">
              <input
                id="anime-year-from"
                type="number"
                bind:value={yearFrom}
                placeholder="From"
                class="w-1/2 px-2 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              />
              <span class="text-neutral-500 text-xs">–</span>
              <input
                type="number"
                bind:value={yearTo}
                placeholder="To"
                class="w-1/2 px-2 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
              />
            </div>
          </div>

          <div>
            <label for="anime-genre" class="block text-[11px] font-medium text-neutral-400 mb-1">Genre</label>
            <input
              id="anime-genre"
              type="text"
              bind:value={genre}
              placeholder="e.g. Action, Sci-Fi"
              class="w-full px-2.5 py-1.5 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-200"
            />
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
      </FilterPanel>
    </div>

    <!-- Discover Items Grid -->
    {#if loading && discoverItems.length === 0}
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
          on:click={() => fetchDiscover(true)}
          class="mt-3 px-3 py-1.5 rounded-lg text-xs font-medium bg-neutral-800 text-neutral-200 hover:bg-neutral-700"
        >
          Try Again
        </button>
      </div>
    {:else if discoverItems.length === 0}
      <div class="p-12 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400">
        <p class="text-sm font-medium">No anime match your search criteria or filters.</p>
      </div>
    {:else}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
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
