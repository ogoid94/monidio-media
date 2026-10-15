<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type ScreenCardItem, type LibraryEntryResponse } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';

  let items: ScreenCardItem[] = [];
  let libraryItems: LibraryEntryResponse[] = [];
  let nextCursor: string | null = null;
  let loading = false;
  let error: string | null = null;

  let mode: 'library' | 'discover' | 'trending' | 'search' = 'discover';
  let libraryStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | '' = '';
  let q = '';

  let activeRequestId = 0;

  async function fetchShows(reset = false) {
    const reqId = ++activeRequestId;
    loading = true;
    error = null;
    if (reset) {
      items = [];
      nextCursor = null;
    }

    const trimmedQuery = q.trim();
    const effectiveMode = trimmedQuery ? 'search' : mode;

    const { data, error: apiErr } = await api.GET('/api/v1/tv', {
      params: {
        query: {
          mode: effectiveMode === 'library' ? 'discover' : effectiveMode,
          q: effectiveMode === 'search' ? trimmedQuery : undefined,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });

    if (reqId !== activeRequestId) return;

    if (apiErr || !data) {
      error = 'Failed to load TV shows.';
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
          kind: 'tv',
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

  function handleModeChange(newMode: 'library' | 'discover' | 'trending') {
    if (mode === newMode && !q) return;
    mode = newMode;
    q = '';
    if (mode === 'library') {
      fetchLibrary(true);
    } else {
      fetchShows(true);
    }
  }

  function handleSearch() {
    if (!q.trim()) {
      mode = 'discover';
    } else {
      mode = 'search';
    }
    fetchShows(true);
  }

  onMount(() => {
    fetchShows(true);
  });
</script>

<svelte:head>
  <title>TV Shows — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-neutral-100">TV Shows</h1>
      <p class="text-sm text-neutral-400 mt-1">
        Browse, track, and discover television series with episode-level ratings.
      </p>
    </div>

    <!-- Mode Selector -->
    <div class="flex items-center gap-1.5 p-1 rounded-xl bg-neutral-900 border border-neutral-800 self-start sm:self-auto">
      <button
        type="button"
        on:click={() => handleModeChange('library')}
        class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {mode === 'library' && !q ? 'bg-indigo-600 text-white shadow' : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Library
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('discover')}
        class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {mode === 'discover' && !q ? 'bg-indigo-600 text-white shadow' : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Discover
      </button>
      <button
        type="button"
        on:click={() => handleModeChange('trending')}
        class="px-3.5 py-1.5 rounded-lg text-xs font-semibold transition-colors {mode === 'trending' && !q ? 'bg-indigo-600 text-white shadow' : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Trending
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
          No TV shows found in your library for this status.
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
    <!-- Search Bar -->
    <form
      on:submit|preventDefault={handleSearch}
      class="p-3 rounded-xl bg-neutral-900 border border-neutral-800 flex gap-2"
    >
      <div class="relative flex-1">
        <input
          type="search"
          bind:value={q}
          placeholder="Search TV shows by title..."
          class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3.5 py-2 text-xs text-neutral-100 placeholder:text-neutral-500 focus:outline-none focus:border-indigo-500"
        />
      </div>
      <button
        type="submit"
        class="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition-colors"
      >
        Search
      </button>
      {#if q}
        <button
          type="button"
          on:click={() => { q = ''; mode = 'discover'; fetchShows(true); }}
          class="px-3 py-2 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs font-medium text-neutral-300 transition-colors"
        >
          Clear
        </button>
      {/if}
    </form>

    <!-- Media Grid -->
    {#if items.length > 0}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
        {#each items as item (item.tmdb_id)}
          <a
            href="/tv/{item.tmdb_id}"
            class="group rounded-xl bg-neutral-900 border border-neutral-800 overflow-hidden hover:border-indigo-500/50 transition-colors flex flex-col"
          >
            <div class="aspect-[2/3] bg-neutral-950 relative overflow-hidden">
              {#if item.poster_path}
                <img
                  src="https://image.tmdb.org/t/p/w500{item.poster_path}"
                  alt={item.title}
                  loading="lazy"
                  class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-200"
                />
              {:else}
                <div class="w-full h-full flex items-center justify-center text-xs text-neutral-600">
                  No Poster
                </div>
              {/if}
            </div>

            <div class="p-3 flex-1 flex flex-col justify-between space-y-2">
              <div>
                <h3 class="text-xs font-semibold text-neutral-100 line-clamp-2 group-hover:text-indigo-400">
                  {item.title}
                </h3>
                <p class="text-[11px] text-neutral-400 mt-0.5">
                  {item.release_year ?? 'TBA'}
                </p>
              </div>

              <div class="flex items-center justify-between text-[11px] text-neutral-300 pt-1 border-t border-neutral-800/80">
                <span title="TMDB Vote Average" class="flex items-center gap-1">
                  <span class="text-emerald-400 font-semibold">TMDB</span>
                  <span>{item.tmdb_vote_average != null ? item.tmdb_vote_average.toFixed(1) : '—'}</span>
                </span>
                <span title="IMDb Rating" class="flex items-center gap-1">
                  <span class="text-amber-400 font-semibold">IMDb</span>
                  <span>{item.imdb_rating != null ? item.imdb_rating.toFixed(1) : '—'}</span>
                </span>
              </div>
            </div>
          </a>
        {/each}
      </div>
    {:else if !loading}
      <div class="p-8 rounded-xl bg-neutral-900 border border-neutral-800 text-center">
        <p class="text-neutral-400 text-sm">
          No TV shows found matching the current criteria.
        </p>
      </div>
    {/if}

    {#if nextCursor}
      <div class="flex justify-center pt-4">
        <button
          type="button"
          disabled={loading}
          on:click={() => fetchShows(false)}
          class="px-5 py-2.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 disabled:opacity-50 text-xs font-semibold text-neutral-200 transition-colors"
        >
          {loading ? 'Loading...' : 'Load More'}
        </button>
      </div>
    {/if}
  {/if}

  <!-- TMDB & IMDb Attribution (PRD §11) -->
  <footer class="pt-8 border-t border-neutral-900 text-center text-[11px] text-neutral-500 space-y-1">
    <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
    <p>Ratings and vote counts are enriched with IMDb datasets.</p>
  </footer>
</section>
