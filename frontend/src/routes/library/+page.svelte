<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type LibraryEntryResponse } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  let kindFilter: '' | 'anime' | 'movie' | 'tv' = '';
  let statusFilter: '' | 'watching' | 'completed' | 'plan_to_watch' | 'dropped' = '';
  let searchQuery = '';
  let followedOnly = false;

  let items: LibraryEntryResponse[] = [];
  let nextCursor: string | null = null;
  let loading = true;
  let loadingMore = false;
  let error: string | null = null;
  let activeRequestId = 0;
  let searchDebounceTimer: ReturnType<typeof setTimeout> | null = null;

  function syncUrl() {
    const params = new URLSearchParams();
    if (kindFilter) params.set('kind', kindFilter);
    if (statusFilter) params.set('status', statusFilter);
    const qs = params.toString();
    goto(qs ? `?${qs}` : '/library', { replaceState: true, noScroll: true, keepFocus: true });
  }

  function handleSearchInput() {
    if (searchDebounceTimer) clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(() => {
      fetchLibrary(true);
    }, 250);
  }

  async function fetchLibrary(reset = false) {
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
          kind: kindFilter || undefined,
          status: statusFilter || undefined,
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
      error = 'Failed to load library items.';
    } else {
      items = reset ? data.items : [...items, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
  }

  $: filteredItems = items.filter((item) => {
    if (followedOnly && !item.is_followed) return false;
    if (searchQuery.trim()) {
      const q = searchQuery.trim().toLowerCase();
      return (item.title ?? '').toLowerCase().includes(q);
    }
    return true;
  });

  onMount(() => {
    const urlKind = $page.url.searchParams.get('kind');
    if (urlKind === 'anime' || urlKind === 'movie' || urlKind === 'tv') {
      kindFilter = urlKind;
    }
    const urlStatus = $page.url.searchParams.get('status');
    if (
      urlStatus === 'watching' ||
      urlStatus === 'completed' ||
      urlStatus === 'plan_to_watch' ||
      urlStatus === 'dropped'
    ) {
      statusFilter = urlStatus;
    }
    fetchLibrary(true);
  });
</script>

<svelte:head>
  <title>Library — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">Library</h1>
      <p class="text-sm text-slate-400 mt-1">
        All your tracked Anime, Movies, and TV Shows in one place.
      </p>
    </div>

    <!-- Section Switcher -->
    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start sm:self-auto">
      {#each [
        { id: '', label: 'All' },
        { id: 'anime', label: 'Anime' },
        { id: 'movie', label: 'Movies' },
        { id: 'tv', label: 'TV Shows' }
      ] as tab (tab.id)}
        <button
          type="button"
          on:click={() => {
            kindFilter = tab.id as any;
            syncUrl();
            fetchLibrary(true);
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

  <!-- Status Tabs & Quick Search -->
  <div class="glass-card p-3.5 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
    <div class="glass-inset p-1 inline-flex flex-wrap items-center gap-1">
      {#each [
        { label: 'All Statuses', value: '' },
        { label: 'Watching', value: 'watching' },
        { label: 'Completed', value: 'completed' },
        { label: 'Plan to Watch', value: 'plan_to_watch' },
        { label: 'Dropped', value: 'dropped' }
      ] as opt (opt.value)}
        <button
          type="button"
          on:click={() => {
            statusFilter = opt.value as any;
            syncUrl();
            fetchLibrary(true);
          }}
          class="px-3 py-1.5 rounded-[10px] text-xs font-semibold transition-all {statusFilter === opt.value
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {opt.label}
        </button>
      {/each}
    </div>

    <div class="flex flex-wrap items-center gap-3">
      <label class="inline-flex items-center gap-2 cursor-pointer text-xs text-slate-300 select-none">
        <input
          type="checkbox"
          bind:checked={followedOnly}
          on:change={() => fetchLibrary(true)}
          class="rounded bg-[#080a12] border-white/15 text-indigo-500 focus:ring-0"
        />
        <span>Following only</span>
      </label>

      <div class="relative flex-1 sm:w-60">
        <input
          type="text"
          bind:value={searchQuery}
          on:input={handleSearchInput}
          placeholder="Filter library titles..."
          aria-label="Filter library titles"
          class="glass-input w-full pl-8"
        />
        <span class="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
          <Icon name="search" className="w-3.5 h-3.5" />
        </span>
      </div>
    </div>
  </div>

  <!-- Library Grid -->
  {#if loading && items.length === 0}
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
  {:else if filteredItems.length === 0}
    <div class="glass-card p-12 text-center text-slate-400 space-y-2">
      <p class="text-sm font-medium text-white">No matching titles in your library.</p>
      <p class="text-xs text-slate-400">
        Explore Anime, Movies, or TV Shows to add titles to your library.
      </p>
    </div>
  {:else}
    <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-5 gap-5">
      {#each filteredItems as item (item.media_id)}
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
          class="glass-control px-5 disabled:opacity-50"
        >
          {loadingMore ? 'Loading...' : 'Load More'}
        </button>
      </div>
    {/if}
  {/if}
</section>
