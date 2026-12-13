<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type LibraryEntryResponse } from '$lib/api';
  import ContinueWatchingCard from '$lib/components/tracking/ContinueWatchingCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { toast } from '$lib/stores/toast';
  import { epCode } from '$lib/utils/episodes';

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
        const code = epCode(item.next_episode.season_number, item.next_episode.episode_number);
        toast.success(`Marked ${item.title} ${code} watched`);
        await fetchWatching(true);
      } else {
        toast.error(`Could not mark ${item.title} watched (${response.status})`);
      }
    } catch {
      toast.error(`Failed to mark ${item.title} watched`);
    } finally {
      busyMediaId = null;
    }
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

    <div class="glass-inset p-1 inline-flex items-center gap-1 self-start sm:self-auto overflow-x-auto no-scrollbar max-w-full">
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
          class="shrink-0 whitespace-nowrap px-3.5 py-1.5 rounded-[10px] text-xs font-semibold transition-all {kindFilter === tab.id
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
        <ContinueWatchingCard
          {item}
          busy={busyMediaId === item.media_id}
          showDetailsFallback={true}
          on:markNext={(e) => markNextEpisodeWatched(e.detail)}
        />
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
