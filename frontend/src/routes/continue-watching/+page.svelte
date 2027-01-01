<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type LibraryEntryResponse, type LibraryTimeLeftResponse } from '$lib/api';
  import ContinueWatchingCard from '$lib/components/tracking/ContinueWatchingCard.svelte';
  import { edgeFade } from '$lib/utils/edgeFade';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ToggleSwitch from '$lib/components/ui/ToggleSwitch.svelte';
  import { toast } from '$lib/stores/toast';
  import {
    hideFutureContinueWatching,
    setHideFutureContinueWatching,
    continueWatchingSort,
    visibleKinds
  } from '$lib/stores/preferences';
  import { formatMinutes } from '$lib/utils/dates';
  import { WATCHED_KINDS, kindTabs, parseKind, type MediaKind } from '$lib/utils/media';
  import { markNextWatched } from '$lib/utils/quickWatch';
  import ResultsGrid from '$lib/components/ui/ResultsGrid.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';

  let kindFilter: MediaKind | '' = '';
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

    const { data, error: apiErr } = await api.GET('/api/v1/library', {
      params: {
        query: {
          status: 'watching',
          kind: kindFilter ? [kindFilter] : WATCHED_KINDS,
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
    if (busyMediaId) return;
    busyMediaId = item.media_id;
    await markNextWatched(item, refresh);
    busyMediaId = null;
  }

  onMount(() => {
    kindFilter = parseKind($page.url.searchParams.get('kind'));
    forgottenOnly = $page.url.searchParams.get('forgotten') === '1';
    refresh();
  });
</script>

<svelte:head>
  <title>Continue Watching - Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
    <div>
      <h1 class="page-title">Continue Watching</h1>
      {#if timeLeft && (timeLeft.watching.minutes || timeLeft.plan_to_watch.minutes)}
        <p class="mt-1 text-xs text-slate-400">
          {formatMinutes(timeLeft.watching.minutes)} left to watch · {formatMinutes(
            timeLeft.plan_to_watch.minutes
          )} in Plan to watch
        </p>
      {/if}
    </div>

    <SegmentedTabs
      label="Section"
      className="line-tabs"
      tabs={kindTabs($visibleKinds.filter((k) => WATCHED_KINDS.includes(k)))}
      bind:value={kindFilter}
      on:change={() => {
        syncUrl();
        fetchWatching(true);
      }}
    />
  </div>

  <!-- Filters, Sort & Search -->
  <div class="glass-card flat-phone p-3.5 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
    <div use:edgeFade class="control-row flex md:flex-wrap items-center gap-4">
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

      <div class="sort-control flex items-center gap-1.5">
        <select
          aria-label="Sort watching by"
          bind:value={sortBy}
          on:change={() => {
            sortDir = sortBy === 'title' ? 'asc' : 'desc';
            fetchWatching(true);
          }}
          class="glass-input !py-1.5"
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
          class="glass-control !h-8 !px-2.5 text-xs"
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

      <SegmentedTabs
        label="Layout"
        tabs={[
          { id: 'grid', label: 'Grid view', icon: 'grid', iconOnly: true },
          { id: 'list', label: 'List view', icon: 'list', iconOnly: true }
        ]}
        bind:value={viewMode}
      />
    </div>
  </div>

  {#if loading && items.length === 0}
    <div class="row-grid animate-pulse">
      {#each Array(8) as _}
        <div class="h-44 glass-card"></div>
      {/each}
    </div>
  {:else if items.length > 0 && sortedItems.length === 0}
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
    <ResultsGrid
      plain
      {loading}
      {loadingMore}
      {error}
      empty={items.length === 0}
      count={items.length}
      emptyMessage={searchQuery.trim() || followedOnly
        ? 'No titles match these filters.'
        : forgottenOnly
          ? 'No forgotten shows.'
          : 'Nothing currently in progress.'}
      emptySubMessage={searchQuery.trim() || followedOnly
        ? null
        : forgottenOnly
          ? 'Shows with episodes left appear here after 60 days without activity.'
          : 'Start watching a TV Show or Anime to track your next episode here.'}
      hasMore={nextCursor !== null}
      on:retry={() => fetchWatching(true)}
      on:loadMore={() => fetchWatching(false)}
    >
      <div
        class={viewMode === 'list'
          ? 'space-y-2.5'
          : 'row-grid'}
      >
        {#each sortedItems as item (item.media_id)}
          <ContinueWatchingCard
            {item}
            busy={busyMediaId === item.media_id}
            compact={viewMode === 'list'}
            timeLeft={timeLeftById.get(item.media_id) ?? null}
            showDrop={forgottenOnly}
            on:drop={(e) => dropItem(e.detail)}
            on:markNext={(e) => markNextEpisodeWatched(e.detail)}
          />
        {/each}
      </div>
    </ResultsGrid>
  {/if}
</section>
