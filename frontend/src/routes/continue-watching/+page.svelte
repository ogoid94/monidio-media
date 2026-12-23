<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type LibraryEntryResponse, type LibraryTimeLeftResponse } from '$lib/api';
  import ContinueWatchingCard from '$lib/components/tracking/ContinueWatchingCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
  import { toast } from '$lib/stores/toast';
  import {
    hideFutureContinueWatching,
    setHideFutureContinueWatching,
    continueWatchingSort
  } from '$lib/stores/preferences';
  import { formatMinutes } from '$lib/utils/dates';
  import { epCode } from '$lib/utils/episodes';

  let kindFilter: '' | 'anime' | 'tv' | 'movie' = '';
  let searchQuery = '';
  let followedOnly = false;
  let forgottenOnly = false;
  let timeLeft: LibraryTimeLeftResponse | null = null;
  let sortBy: 'last_watched' | 'created_at' | 'updated_at' | 'rating' | 'title' | 'release_year' =
    $continueWatchingSort;
  let sortDir: 'asc' | 'desc' = 'desc';
  let viewMode: 'grid' | 'list' = 'grid';

  let items: LibraryEntryResponse[] = [];
  let nextCursor: string | null = null;
  let loading = true;
  let loadingMore = false;
  let error: string | null = null;
  let busyMediaId: string | null = null;
  let activeRequestId = 0;
  let searchDebounceTimer: ReturnType<typeof setTimeout> | null = null;

  $: sortedItems = (() => {
    const ordered = [
      ...items.filter((i) => i.next_episode != null),
      ...items.filter((i) => i.next_episode == null)
    ];
    return $hideFutureContinueWatching
      ? ordered.filter((i) => i.kind === 'movie' || i.next_episode != null)
      : ordered;
  })();

  $: timeLeftById = new Map((timeLeft?.items ?? []).map((t) => [t.media_id, t]));
  $: forgottenCount = (timeLeft?.items ?? []).filter((t) => t.is_forgotten).length;

  async function loadTimeLeft() {
    const { data } = await api.GET('/api/v1/library/time-left');
    if (data) timeLeft = data;
  }

  function refresh() {
    return Promise.all([fetchWatching(true), loadTimeLeft()]);
  }

  async function setStatus(item: LibraryEntryResponse, status: 'dropped' | 'watching') {
    const { response } = await api.PUT('/api/v1/library', {
      body: {
        media_id: item.media_id,
        status,
        // Keep a manual unfollow when a drop is undone
        is_followed: item.is_followed ? undefined : false
      }
    });
    if (!response.ok) toast.error(`Could not update ${item.title} (${response.status})`);
    return response.ok;
  }

  async function dropItem(item: LibraryEntryResponse) {
    if (busyMediaId) return;
    busyMediaId = item.media_id;
    try {
      if (await setStatus(item, 'dropped')) {
        toast.success(`Dropped ${item.title}`, {
          durationMs: 5000,
          action: {
            label: 'Undo',
            onClick: async () => {
              if (await setStatus(item, 'watching')) await refresh();
            }
          }
        });
        await refresh();
      }
    } catch {
      toast.error(`Failed to drop ${item.title}`);
    } finally {
      busyMediaId = null;
    }
  }

  function syncUrl() {
    const params = new URLSearchParams();
    if (kindFilter) params.set('kind', kindFilter);
    if (forgottenOnly) params.set('forgotten', '1');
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
          forgotten: forgottenOnly || undefined,
          q: searchQuery.trim() || undefined,
          sort_by: sortBy,
          sort_dir: sortDir,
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
        await refresh();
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
    forgottenOnly = $page.url.searchParams.get('forgotten') === '1';
    refresh();
  });
</script>

<svelte:head>
  <title>Continue Watching — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="text-2xl font-bold tracking-tight text-white">Continue Watching</h1>
      {#if timeLeft && (timeLeft.watching.minutes || timeLeft.plan_to_watch.minutes)}
        <p class="mt-1 text-xs text-slate-400">
          {formatMinutes(timeLeft.watching.minutes)} left to watch · {formatMinutes(
            timeLeft.plan_to_watch.minutes
          )} in Plan to watch
        </p>
      {/if}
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
          class="shrink-0 whitespace-nowrap px-3.5 py-1.5 rounded-[8px] text-xs font-semibold transition-all {kindFilter === tab.id
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          {tab.label}
        </button>
      {/each}
    </div>
  </div>

  <!-- Filters, Sort & Search -->
  <div class="glass-card p-3.5 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
    <div class="flex flex-wrap items-center gap-4">
      <ToggleSwitch
        bind:checked={followedOnly}
        label="Following only"
        on:change={() => fetchWatching(true)}
      />
      <ToggleSwitch
        bind:checked={forgottenOnly}
        label="Forgotten ({forgottenCount})"
        on:change={() => {
          syncUrl();
          fetchWatching(true);
        }}
      />

      <div class="flex items-center gap-1.5">
        <select
          aria-label="Sort watching by"
          bind:value={sortBy}
          on:change={() => {
            sortDir = sortBy === 'title' ? 'asc' : 'desc';
            fetchWatching(true);
          }}
          class="glass-input !py-1.5 !text-xs"
        >
          <option value="last_watched">Last Episode Watched</option>
          <option value="created_at">Last Added</option>
          <option value="updated_at">Recently Updated</option>
          <option value="title">Title</option>
          <option value="rating">Your Rating</option>
          <option value="release_year">Release Year</option>
        </select>
        <button
          type="button"
          on:click={() => {
            sortDir = sortDir === 'desc' ? 'asc' : 'desc';
            fetchWatching(true);
          }}
          aria-label="Toggle sort direction"
          title={sortDir === 'desc' ? 'Descending' : 'Ascending'}
          class="glass-control !h-8 !px-2.5 font-mono text-xs"
        >
          {sortDir === 'desc' ? '↓' : '↑'}
        </button>
      </div>
    </div>

    <div class="flex items-center gap-2.5 flex-1 lg:flex-initial justify-end">
      <div class="relative flex-1 sm:w-64 lg:flex-initial">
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

      <div class="glass-inset p-0.5 inline-flex items-center gap-0.5 shrink-0">
        <button
          type="button"
          on:click={() => (viewMode = 'grid')}
          aria-label="Grid view"
          title="Grid view"
          class="h-7 w-7 inline-flex items-center justify-center rounded-[6px] transition-colors {viewMode === 'grid'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          <Icon name="grid" className="w-3.5 h-3.5" />
        </button>
        <button
          type="button"
          on:click={() => (viewMode = 'list')}
          aria-label="List view"
          title="List view"
          class="h-7 w-7 inline-flex items-center justify-center rounded-[6px] transition-colors {viewMode === 'list'
            ? 'glass-control-active'
            : 'text-slate-400 hover:text-white'}"
        >
          <Icon name="list" className="w-3.5 h-3.5" />
        </button>
      </div>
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
  {:else if items.length === 0 && forgottenOnly}
    <div class="glass-card p-12 text-center space-y-2">
      <p class="text-sm font-medium text-white">No forgotten shows.</p>
      <p class="text-xs text-slate-400">
        Shows with episodes left appear here after 60 days without activity.
      </p>
    </div>
  {:else if items.length === 0}
    <div class="glass-card p-12 text-center text-slate-400 space-y-2">
      <p class="text-sm font-medium text-white">Nothing currently in progress.</p>
      <p class="text-xs text-slate-400">
        Start watching a TV Show or Anime to track your next episode here.
      </p>
    </div>
  {:else if sortedItems.length === 0}
    <div class="glass-card p-10 text-center text-slate-400 space-y-3">
      <p class="text-sm font-medium text-white">All caught up on released episodes.</p>
      <p class="text-xs text-slate-400">
        Future-scheduled episodes are hidden by your Continue Watching preference.
      </p>
      <button
        type="button"
        on:click={() => setHideFutureContinueWatching(false)}
        class="glass-control"
      >
        Show caught-up shows
      </button>
    </div>
  {:else}
    <div class={viewMode === 'list' ? 'space-y-2.5' : 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4'}>
      {#each sortedItems as item (item.media_id)}
        <ContinueWatchingCard
          {item}
          busy={busyMediaId === item.media_id}
          showDetailsFallback={true}
          compact={viewMode === 'list'}
          timeLeft={timeLeftById.get(item.media_id) ?? null}
          showDrop={forgottenOnly}
          on:drop={(e) => dropItem(e.detail)}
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
