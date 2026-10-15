<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type AnimeCardItem, type LibraryEntryResponse } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';

  let items: AnimeCardItem[] = [];
  let libraryItems: LibraryEntryResponse[] = [];
  let nextCursor: string | null = null;
  let loading = false;
  let error: string | null = null;

  let mode: 'catalog' | 'library' = 'catalog';
  let libraryStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | '' = '';

  let q = '';
  let season = '';
  let seasonYear = '';
  let format = '';
  let sort: 'popularity' | 'anilist_score' | 'mal_score' | 'mal_members' | 'season_year' = 'popularity';

  let activeRequestId = 0;

  async function fetchCatalog(reset = false) {
    const reqId = ++activeRequestId;
    loading = true;
    error = null;
    if (reset) {
      items = [];
      nextCursor = null;
    }

    const { data, error: apiErr } = await api.GET('/api/v1/anime', {
      params: {
        query: {
          q: q.trim() || undefined,
          season: season || undefined,
          season_year: seasonYear ? Number(seasonYear) : undefined,
          format: format || undefined,
          sort,
          limit: 24,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });

    if (reqId !== activeRequestId) return;

    if (apiErr || !data) {
      error = 'Failed to load anime catalog.';
    } else {
      items = reset ? data.items : [...items, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
    loading = false;
  }

  async function fetchLibrary(reset = false) {
    const reqId = ++activeRequestId;
    loading = true;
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

    if (apiErr || !data) {
      error = 'Failed to load library.';
    } else {
      libraryItems = reset ? data.items : [...libraryItems, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
    loading = false;
  }

  function handleModeChange(newMode: 'catalog' | 'library') {
    if (mode === newMode) return;
    mode = newMode;
    if (mode === 'library') {
      fetchLibrary(true);
    } else {
      fetchCatalog(true);
    }
  }

  onMount(() => {
    fetchCatalog(true);
  });
</script>

<svelte:head>
  <title>Anime — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Anime</h1>
      <p class="text-sm text-neutral-400 mt-1">
        Browse, track, and discover anime powered by AniList and MAL.
      </p>
    </div>

    <!-- Mode Selector -->
    <div class="flex items-center gap-1.5 p-1 rounded-xl bg-neutral-900 border border-neutral-800 self-start sm:self-auto">
      <button
        type="button"
        on:click={() => handleModeChange('library')}
        class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {mode === 'library' ? 'bg-indigo-600 text-white shadow' : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Library
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('catalog')}
        class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {mode === 'catalog' ? 'bg-indigo-600 text-white shadow' : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Catalog
      </button>
    </div>
  </div>

  {#if mode === 'library'}
    <!-- Library Status Filter -->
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
          on:click={() => { libraryStatus = opt.value as any; fetchLibrary(true); }}
          class="px-3 py-1 rounded-lg text-xs font-medium transition-colors {libraryStatus === opt.value
            ? 'bg-neutral-800 text-white border border-neutral-700'
            : 'text-neutral-400 hover:text-neutral-200 bg-neutral-950 border border-neutral-900'}"
        >
          {opt.label}
        </button>
      {/each}
    </div>

    <!-- Library Grid -->
    {#if libraryItems.length > 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
        {#each libraryItems as item (item.id)}
          <MediaCard
            mediaId={item.media_id}
            kind={item.kind}
            title={item.title}
            releaseYear={item.release_year}
            posterPath={item.poster_path}
            tmdbId={item.tmdb_id}
            anilistId={item.anilist_id}
            status={item.status}
            rating={item.title_rating}
            isAdult={item.is_adult}
            episodesWatched={item.episodes_watched}
            totalEpisodes={item.total_episodes}
            nextEpisode={item.next_episode ?? null}
          />
        {/each}
      </div>
    {:else if !loading}
      <div class="p-8 rounded-xl bg-neutral-900 border border-neutral-800 text-center">
        <p class="text-neutral-400 text-sm">
          No anime entries found in your library for this status.
        </p>
      </div>
    {/if}

    {#if nextCursor}
      <div class="flex justify-center pt-4">
        <button
          type="button"
          disabled={loading}
          on:click={() => fetchLibrary(false)}
          class="px-5 py-2.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 disabled:opacity-50 text-xs font-semibold text-neutral-200 transition-colors"
        >
          {loading ? 'Loading...' : 'Load More'}
        </button>
      </div>
    {/if}
  {:else}
    <!-- Filter Panel -->
    <form
      on:submit|preventDefault={() => fetchCatalog(true)}
      class="p-4 rounded-xl bg-neutral-900 border border-neutral-800 grid grid-cols-1 sm:grid-cols-2 md:grid-cols-6 gap-3"
    >
      <div class="sm:col-span-2">
        <label for="anime-search" class="block text-xs font-medium text-neutral-400 mb-1">Search Title</label>
        <input
          id="anime-search"
          type="search"
          bind:value={q}
          placeholder="English or Romaji title..."
          class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
        />
      </div>

      <div>
        <label for="anime-season" class="block text-xs font-medium text-neutral-400 mb-1">Season</label>
        <select
          id="anime-season"
          bind:value={season}
          class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
        >
          <option value="">All Seasons</option>
          <option value="WINTER">Winter</option>
          <option value="SPRING">Spring</option>
          <option value="SUMMER">Summer</option>
          <option value="FALL">Fall</option>
        </select>
      </div>

      <div>
        <label for="anime-year" class="block text-xs font-medium text-neutral-400 mb-1">Year</label>
        <input
          id="anime-year"
          type="number"
          min="1960"
          max="2100"
          bind:value={seasonYear}
          placeholder="e.g. 2025"
          class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
        />
      </div>

      <div>
        <label for="anime-format" class="block text-xs font-medium text-neutral-400 mb-1">Format</label>
        <select
          id="anime-format"
          bind:value={format}
          class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
        >
          <option value="">All Formats</option>
          <option value="TV">TV</option>
          <option value="MOVIE">Movie</option>
          <option value="OVA">OVA</option>
          <option value="ONA">ONA</option>
          <option value="SPECIAL">Special</option>
        </select>
      </div>

      <div>
        <label for="anime-sort" class="block text-xs font-medium text-neutral-400 mb-1">Sort By</label>
        <select
          id="anime-sort"
          bind:value={sort}
          class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
        >
          <option value="popularity">AniList Popularity</option>
          <option value="anilist_score">AniList Score</option>
          <option value="mal_score">MAL Score</option>
          <option value="mal_members">MAL Members</option>
          <option value="season_year">Year (Newest)</option>
        </select>
      </div>

      <div class="sm:col-span-2 md:col-span-6 flex justify-end gap-2 pt-2 border-t border-neutral-800">
        <button
          type="button"
          on:click={() => { q = ''; season = ''; seasonYear = ''; format = ''; sort = 'popularity'; fetchCatalog(true); }}
          class="px-4 py-2 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs font-medium text-neutral-300 transition-colors"
        >
          Reset
        </button>
        <button
          type="submit"
          class="px-5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition-colors"
        >
          Apply Filters
        </button>
      </div>
    </form>

    <!-- Results Grid -->
    {#if items.length > 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
        {#each items as item (item.anilist_id)}
          <a
            href="/anime/{item.anilist_id}"
            class="group rounded-xl bg-neutral-900 border border-neutral-800 overflow-hidden hover:border-indigo-500/50 transition-colors flex flex-col"
          >
            <div class="aspect-[2/3] bg-neutral-950 relative overflow-hidden">
              {#if item.cover_image}
                <img
                  src={item.cover_image}
                  alt={item.display_title}
                  loading="lazy"
                  class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-200"
                />
              {:else}
                <div class="w-full h-full flex items-center justify-center text-xs text-neutral-600">
                  No Image
                </div>
              {/if}

              {#if item.is_adult}
                <span class="absolute top-2 right-2 px-1.5 py-0.5 rounded bg-rose-600/90 text-[10px] font-bold text-white shadow">
                  18+
                </span>
              {/if}
            </div>

            <div class="p-3 flex-1 flex flex-col justify-between space-y-2">
              <div>
                <h3 class="text-xs font-semibold text-neutral-100 line-clamp-2 group-hover:text-indigo-400">
                  {item.display_title}
                </h3>
                <p class="text-[11px] text-neutral-400 mt-0.5">
                  {item.format ?? 'ANIME'} {item.season_year ? `· ${item.season_year}` : ''}
                </p>
              </div>

              <div class="flex items-center justify-between text-[11px] text-neutral-300 pt-1 border-t border-neutral-800/80">
                <span title="AniList Score" class="flex items-center gap-1">
                  <span class="text-indigo-400 font-semibold">AL</span>
                  <span>{item.anilist_average_score != null ? `${(item.anilist_average_score / 10).toFixed(1)}` : '—'}</span>
                </span>
                <span title="MAL Score" class="flex items-center gap-1">
                  <span class="text-sky-400 font-semibold">MAL</span>
                  <span>{item.mal_score != null ? Number(item.mal_score).toFixed(1) : '—'}</span>
                </span>
              </div>
            </div>
          </a>
        {/each}
      </div>
    {:else if !loading}
      <div class="p-8 rounded-xl bg-neutral-900 border border-neutral-800 text-center">
        <p class="text-neutral-400 text-sm">
          No anime entries found matching the current filters.
        </p>
      </div>
    {/if}

    {#if nextCursor}
      <div class="flex justify-center pt-4">
        <button
          type="button"
          disabled={loading}
          on:click={() => fetchCatalog(false)}
          class="px-5 py-2.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 disabled:opacity-50 text-xs font-semibold text-neutral-200 transition-colors"
        >
          {loading ? 'Loading...' : 'Load More'}
        </button>
      </div>
    {/if}
  {/if}
</section>
