<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type LibraryEntryResponse } from '$lib/api';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  let kindFilter: '' | 'anime' | 'tv' | 'movie' = '';
  let searchQuery = '';
  let followedOnly = false;

  let items: LibraryEntryResponse[] = [];
  let nextCursor: string | null = null;
  let loading = true;
  let loadingMore = false;
  let error: string | null = null;
  let busyMediaId: string | null = null;
  let activeRequestId = 0;
  let searchDebounceTimer: ReturnType<typeof setTimeout> | null = null;

  function syncUrl() {
    const params = new URLSearchParams();
    if (kindFilter) params.set('kind', kindFilter);
    const qs = params.toString();
    goto(qs ? `?${qs}` : '/continue-watching', {
      replaceState: true,
      noScroll: true,
      keepFocus: true
    });
  }

  function handleSearchInput() {
    if (searchDebounceTimer) clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(() => {
      fetchWatching(true);
    }, 250);
  }

  async function fetchWatching(reset = false) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset) {
      items = [];
      nextCursor = null;
    }

    const { data, error: apiErr } = await api.GET('/api/v1/library', {
      params: {
        query: {
          status: 'watching',
          kind: kindFilter || undefined,
          is_followed: followedOnly ? true : undefined,
          q: searchQuery.trim() || undefined,
          limit: 40,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;

    if (apiErr || !data) {
      error = 'Failed to load Continue Watching titles.';
    } else {
      items = reset ? data.items : [...items, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
  }

  async function markNextEpisodeWatched(item: LibraryEntryResponse) {
    if (!item.next_episode || busyMediaId) return;
    busyMediaId = item.media_id;
    try {
      const { response } = await api.POST('/api/v1/watch-events', {
        body: {
          media_id: item.media_id,
          season_number: item.next_episode.season_number ?? undefined,
          episode_number: item.next_episode.episode_number
        }
      });
      if (response.ok) {
        await fetchWatching(true);
      }
    } finally {
      busyMediaId = null;
    }
  }

  function hrefForItem(item: LibraryEntryResponse): string {
    if (item.kind === 'anime' && item.anilist_id) return `/anime/${item.anilist_id}`;
    if (item.kind === 'movie' && item.tmdb_id) return `/movies/${item.tmdb_id}`;
    if (item.kind === 'tv' && item.tmdb_id) return `/tv/${item.tmdb_id}`;
    return '/';
  }

  function hrefForNextEpisode(item: LibraryEntryResponse): string {
    if (item.kind === 'tv' && item.tmdb_id && item.next_episode?.season_number != null) {
      return `/tv/${item.tmdb_id}/season/${item.next_episode.season_number}`;
    }
    if (item.kind === 'anime' && item.anilist_id) {
      return `/anime/${item.anilist_id}/season/1`;
    }
    return hrefForItem(item);
  }

  function formatPoster(p: string | null | undefined): string | null {
    if (!p) return null;
    return p.startsWith('http') ? p : `https://image.tmdb.org/t/p/w200${p}`;
  }

  onMount(() => {
    const urlKind = $page.url.searchParams.get('kind');
    if (urlKind === 'anime' || urlKind === 'tv' || urlKind === 'movie') {
      kindFilter = urlKind;
    }
    fetchWatching(true);
  });
</script>

<svelte:head>
  <title>Continue Watching — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">Continue Watching</h1>
      <p class="text-sm text-slate-400 mt-1">
        Pick up right where you left off across Anime, TV Shows, and Movies.
      </p>
    </div>

    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start sm:self-auto">
      {#each [
        { id: '', label: 'All' },
        { id: 'anime', label: 'Anime' },
        { id: 'tv', label: 'TV Shows' },
        { id: 'movie', label: 'Movies' }
      ] as tab (tab.id)}
        <button
          type="button"
          on:click={() => {
            kindFilter = tab.id as any;
            syncUrl();
            fetchWatching(true);
          }}
          class="px-3.5 py-1.5 rounded-[10px] text-xs font-semibold transition-all {kindFilter === tab.id
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {tab.label}
        </button>
      {/each}
    </div>
  </div>

  <!-- Filters & Search -->
  <div class="glass-card p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
    <label class="inline-flex items-center gap-2 cursor-pointer text-xs text-slate-300 select-none">
      <input
        type="checkbox"
        bind:checked={followedOnly}
        on:change={() => fetchWatching(true)}
        class="rounded bg-[#080a12] border-white/15 text-indigo-500 focus:ring-0"
      />
      <span>Following only</span>
    </label>

    <div class="relative flex-1 sm:max-w-xs">
      <input
        type="text"
        bind:value={searchQuery}
        on:input={handleSearchInput}
        placeholder="Filter watching titles..."
        aria-label="Filter watching titles"
        class="glass-input w-full pl-8"
      />
      <span class="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
        <Icon name="search" className="w-3.5 h-3.5" />
      </span>
    </div>
  </div>

  {#if loading && items.length === 0}
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4 animate-pulse">
      {#each Array(8) as _}
        <div class="h-44 glass-card"></div>
      {/each}
    </div>
  {:else if error}
    <div class="glass-card p-6 text-center">
      <p class="text-sm text-rose-400">{error}</p>
      <button type="button" on:click={() => fetchWatching(true)} class="mt-3 glass-control">
        Try Again
      </button>
    </div>
  {:else if items.length === 0}
    <div class="glass-card p-12 text-center text-slate-400 space-y-2">
      <p class="text-sm font-medium text-white">Nothing currently in progress.</p>
      <p class="text-xs text-slate-400">
        Start watching a TV Show or Anime to track your next episode here.
      </p>
    </div>
  {:else}
    <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
      {#each items as item (item.media_id)}
        <div class="glass-card-interactive p-4 flex flex-col justify-between gap-3.5 group">
          <div class="flex items-start gap-3.5">
            {#if formatPoster(item.poster_path)}
              <a href={hrefForItem(item)} class="shrink-0">
                <img
                  src={formatPoster(item.poster_path)}
                  alt={item.title ?? ''}
                  class="w-16 h-24 rounded-[12px] object-cover border border-white/10 shadow-md"
                  loading="lazy"
                />
              </a>
            {:else}
              <div class="w-16 h-24 rounded-[12px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
                No Pic
              </div>
            {/if}

            <div class="min-w-0 flex-1 space-y-1.5">
              <div class="flex items-center justify-between gap-2">
                <span class="text-[10px] uppercase font-bold tracking-wider text-indigo-400">
                  {item.kind === 'tv' ? 'TV Series' : item.kind === 'anime' ? 'Anime' : 'Movie'}
                </span>
                {#if item.release_year}
                  <span class="text-[10px] font-mono text-slate-500">{item.release_year}</span>
                {/if}
              </div>

              <a
                href={hrefForItem(item)}
                class="block text-sm font-bold text-white hover:text-indigo-300 truncate transition-colors"
                title={item.title}
              >
                {item.title}
              </a>

              {#if item.next_episode}
                <a
                  href={hrefForNextEpisode(item)}
                  class="inline-flex items-center gap-1.5 text-xs text-slate-300 hover:text-indigo-300 font-medium transition-colors"
                >
                  <span>Up next:</span>
                  <span class="text-indigo-400 font-mono font-bold">
                    {item.next_episode.season_number != null
                      ? `S${item.next_episode.season_number}E${item.next_episode.episode_number}`
                      : `Ep ${item.next_episode.episode_number}`}
                  </span>
                </a>
              {/if}

              {#if item.total_episodes}
                <div class="pt-1">
                  <ProgressBar
                    current={item.episodes_watched ?? 0}
                    total={item.total_episodes}
                    compact={true}
                  />
                </div>
              {/if}
            </div>
          </div>

          {#if item.next_episode}
            <button
              type="button"
              disabled={busyMediaId === item.media_id}
              on:click={() => markNextEpisodeWatched(item)}
              class="btn-primary-action w-full disabled:opacity-50"
            >
              {#if busyMediaId === item.media_id}
                <span class="animate-spin text-xs">⟳</span>
                <span>Saving...</span>
              {:else}
                <span>✓</span>
                <span>
                  Mark {item.next_episode.season_number != null
                    ? `S${item.next_episode.season_number}E${item.next_episode.episode_number}`
                    : `Ep ${item.next_episode.episode_number}`} Watched
                </span>
              {/if}
            </button>
          {:else}
            <a href={hrefForItem(item)} class="glass-control w-full">
              View Details
            </a>
          {/if}
        </div>
      {/each}
    </div>

    {#if nextCursor}
      <div class="flex justify-center pt-4">
        <button
          type="button"
          on:click={() => fetchWatching(false)}
          disabled={loadingMore}
          class="glass-control px-5 disabled:opacity-50"
        >
          {loadingMore ? 'Loading...' : 'Load More'}
        </button>
      </div>
    {/if}
  {/if}
</section>
