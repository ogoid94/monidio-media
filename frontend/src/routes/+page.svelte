<script lang="ts">
  import { onMount } from 'svelte';
  import { currentUser } from '$lib/stores/auth';
  import {
    api,
    type LibraryEntryResponse,
    type WatchEventResponse,
    type CalendarReleaseItem as CalendarReleaseItemType,
    type TimeLeftItem
  } from '$lib/api';
  import MediaShelf from '$lib/components/tracking/MediaShelf.svelte';
  import ContinueWatchingCard from '$lib/components/tracking/ContinueWatchingCard.svelte';
  import CalendarReleaseItem from '$lib/components/tracking/CalendarReleaseItem.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import {
    continueWatchingSort,
    hideFutureContinueWatching,
    visibleKinds
  } from '$lib/stores/preferences';
  import { formatTimeAgo } from '$lib/utils/dates';
  import { animeCard, screenCard } from '$lib/utils/cards';
  import { epCode } from '$lib/utils/episodes';
  import { markNextWatched } from '$lib/utils/quickWatch';
  import {
    TITLE_KINDS,
    WATCHED_KINDS,
    kindLabel,
    isTitleKind,
    mediaHref,
    tmdbImageUrl,
    type MediaKind
  } from '$lib/utils/media';

  const SHELF_SIZE = 14;

  let loading = true;
  let calendarLoading = true;
  let timeLeft: TimeLeftItem[] = [];
  let watchingItems: LibraryEntryResponse[] = [];
  /** Books being read, board games and video games being played. */
  let currentTitles: LibraryEntryResponse[] = [];
  let trendingMovies: ReturnType<typeof screenCard>[] = [];
  let trendingShows: ReturnType<typeof screenCard>[] = [];
  let trendingAnime: ReturnType<typeof animeCard>[] = [];
  let recentEvents: WatchEventResponse[] = [];
  let upcomingReleases: CalendarReleaseItemType[] = [];
  let busyWatchMediaId: string | null = null;

  $: sortedWatchingItems = [
    ...watchingItems.filter((i) => i.next_episode != null),
    ...watchingItems.filter((i) => i.next_episode == null)
  ];
  $: visibleWatchingItems = (
    $hideFutureContinueWatching
      ? sortedWatchingItems.filter((i) => i.kind === 'movie' || i.next_episode != null)
      : sortedWatchingItems
  ).slice(0, 8);

  async function loadInProgress(kind: MediaKind[], limit: number) {
    const { data } = await api.GET('/api/v1/library', {
      params: {
        query: { kind, status: 'watching', limit, sort_by: $continueWatchingSort, sort_dir: 'desc' }
      }
    });
    return data?.items ?? null;
  }

  async function loadWatching() {
    watchingItems = (await loadInProgress(WATCHED_KINDS, 20)) ?? watchingItems;
  }

  async function loadCurrentTitles() {
    currentTitles = (await loadInProgress(TITLE_KINDS, 6)) ?? currentTitles;
  }

  async function loadTimeLeft() {
    const { data } = await api.GET('/api/v1/library/time-left');
    if (data) timeLeft = data.items;
  }

  const refreshWatching = () => Promise.all([loadWatching(), loadTimeLeft()]);

  async function loadTrending() {
    const query = { mode: 'trending' as const };
    await Promise.allSettled([
      api.GET('/api/v1/movies', { params: { query } }).then(({ data }) => {
        trendingMovies = (data?.items ?? []).slice(0, SHELF_SIZE).map((i) => screenCard(i, 'movie'));
      }),
      api.GET('/api/v1/tv', { params: { query } }).then(({ data }) => {
        trendingShows = (data?.items ?? []).slice(0, SHELF_SIZE).map((i) => screenCard(i, 'tv'));
      }),
      api
        .GET('/api/v1/anime/trending', { params: { query: { limit: SHELF_SIZE } } })
        .then(({ data }) => {
          trendingAnime = (data?.items ?? []).map(animeCard);
        })
    ]);
    loading = false;
  }

  async function loadHistory() {
    const { data } = await api.GET('/api/v1/watch-events', { params: { query: { limit: 5 } } });
    if (data) recentEvents = data.items;
  }

  async function loadCalendar() {
    try {
      const { data } = await api.GET('/api/v1/calendar', { params: { query: { view: 'week' } } });
      upcomingReleases = (data?.days ?? [])
        .filter((day) => day.date >= (data?.today ?? ''))
        .flatMap((day) => day.items ?? [])
        .slice(0, 5);
    } finally {
      calendarLoading = false;
    }
  }

  const formattedToday = new Intl.DateTimeFormat('en-US', {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric'
  }).format(new Date());

  onMount(() => {
    // Independent, so a slow or failing source never blocks the rest
    void Promise.allSettled([
      refreshWatching(),
      loadCurrentTitles(),
      loadTrending(),
      loadHistory(),
      loadCalendar()
    ]);
  });

  async function handleQuickWatchNext(item: LibraryEntryResponse) {
    if (busyWatchMediaId) return;
    busyWatchMediaId = item.media_id;
    await markNextWatched(item, isTitleKind(item.kind) ? loadCurrentTitles : refreshWatching);
    busyWatchMediaId = null;
  }
</script>

<svelte:head>
  <title>Home — Monidio Media</title>
</svelte:head>

<section class="space-y-10">
  <div class="glass-card p-4 sm:p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
    <div class="space-y-1">
      <div class="flex items-center gap-2">
        <h1 class="text-xl sm:text-2xl font-extrabold text-white tracking-tight">
          Welcome back{#if $currentUser?.display_name}, <span class="text-indigo-400">{$currentUser.display_name}</span>{/if}
        </h1>
        <span class="w-2 h-2 rounded-full bg-emerald-400 shadow-[0_0_8px_#34d399] inline-block" title="System Online"></span>
      </div>
      <p class="text-xs text-slate-400 font-medium">
        {formattedToday}
      </p>
    </div>

    <!-- Quick Navigation Pills -->
    <div class="flex flex-wrap items-center gap-2">
      <a href="/calendar" class="glass-control text-xs py-1.5 px-3 hover:text-indigo-300">
        <Icon name="calendar" className="w-3.5 h-3.5 text-indigo-400" />
        <span>Release Calendar</span>
      </a>
      <a href="/library" class="glass-control text-xs py-1.5 px-3 hover:text-indigo-300">
        <Icon name="library" className="w-3.5 h-3.5 text-emerald-400" />
        <span>Library</span>
      </a>
      <a href="/stats" class="glass-control text-xs py-1.5 px-3 hover:text-indigo-300">
        <Icon name="stats" className="w-3.5 h-3.5 text-amber-400" />
        <span>Stats</span>
      </a>
    </div>
  </div>

  <!-- Continue Watching Section -->
  {#if visibleWatchingItems.length > 0}
    <div class="space-y-4">
      <div class="flex items-center justify-between">
        <div class="flex items-center gap-2.5">
          <h2>
            <a href="/continue-watching" class="section-link">
              Continue Watching <Icon name="chevron-right" className="section-link-arrow" />
            </a>
          </h2>
          <span class="px-2 py-0.5 rounded-full bg-indigo-500/20 border border-indigo-400/30 text-indigo-300 text-xs font-semibold">
            {visibleWatchingItems.length}
          </span>
        </div>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
        {#each visibleWatchingItems as item (item.media_id)}
          <ContinueWatchingCard
            {item}
            busy={busyWatchMediaId === item.media_id}
            timeLeft={timeLeft.find((t) => t.media_id === item.media_id) ?? null}
            on:markNext={(e) => handleQuickWatchNext(e.detail)}
          />
        {/each}
      </div>
    </div>
  {/if}

  {#if currentTitles.length > 0}
    <div class="space-y-4">
      <h2>
        <a href="/library?status=watching" class="section-link">
          Reading &amp; Playing <Icon name="chevron-right" className="section-link-arrow" />
        </a>
      </h2>
      <div class="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
        {#each currentTitles as item (item.media_id)}
          <ContinueWatchingCard
            {item}
            busy={busyWatchMediaId === item.media_id}
            on:markNext={(e) => handleQuickWatchNext(e.detail)}
          />
        {/each}
      </div>
    </div>
  {/if}

  {#if $visibleKinds.includes('movie')}
    <MediaShelf title="Trending Movies" href="/movies?tab=trending" cards={trendingMovies} {loading} />
  {/if}
  {#if $visibleKinds.includes('tv')}
    <MediaShelf title="Trending Shows" href="/tv?tab=trending" cards={trendingShows} {loading} />
  {/if}
  {#if $visibleKinds.includes('anime')}
    <MediaShelf title="Trending Anime" href="/anime?tab=trending" cards={trendingAnime} {loading} />
  {/if}

  <!-- Bottom Section: Recent Activity & Upcoming Releases (Item 10) -->
  <div class="grid grid-cols-1 lg:grid-cols-2 gap-6 pt-4 border-t border-white/[0.08]">
    <!-- Recent Activity Timeline (with posters & links) -->
    <div class="glass-card p-6 space-y-4">
      <div class="flex items-center justify-between">
        <h3>
          <a href="/history" class="section-link !text-base">
            Recent Activity <Icon name="chevron-right" className="section-link-arrow" />
          </a>
        </h3>
      </div>

      {#if recentEvents.length === 0}
        <p class="text-xs text-slate-500 py-10 text-center">
          Nothing in your history yet.
        </p>
      {:else}
        <div class="space-y-2.5">
          {#each recentEvents as ev (ev.id)}
            {@const href = mediaHref(ev)}
            {@const posterUrl = tmdbImageUrl(ev.poster_path, 'w200')}
            <a
              {href}
              class="glass-inset p-2.5 flex items-center justify-between gap-3 text-xs hover:border-indigo-400/40 transition-all group rounded-[12px]"
            >
              <div class="flex items-center gap-3 min-w-0">
                {#if posterUrl}
                  <img
                    src={posterUrl}
                    alt={ev.title}
                    class="w-8 h-12 rounded-[6px] object-cover shrink-0 border border-white/10 shadow-sm"
                    loading="lazy"
                  />
                {:else}
                  <div class="w-8 h-12 rounded-[6px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[9px] text-slate-600 shrink-0">
                    No Pic
                  </div>
                {/if}
                <div class="min-w-0 space-y-0.5">
                  <p class="text-slate-100 font-semibold group-hover:text-indigo-300 transition-colors truncate">
                    {ev.title}
                  </p>
                  {#if epCode(ev.season_number, ev.episode_number)}
                    <span class="inline-block px-1.5 py-0.5 rounded bg-indigo-500/15 border border-indigo-400/30 text-indigo-300 font-mono text-[10px] font-bold">
                      {epCode(ev.season_number, ev.episode_number)}
                    </span>
                  {:else}
                    <span class="text-[11px] text-slate-400">{kindLabel(ev.kind)}</span>
                  {/if}
                </div>
              </div>
              <span class="text-slate-400 text-[11px] font-mono shrink-0">
                {formatTimeAgo(ev.watched_at)}
              </span>
            </a>
          {/each}
        </div>
      {/if}
    </div>

    <!-- Upcoming Releases This Week -->
    <div class="glass-card p-6 space-y-4">
      <div class="flex items-center justify-between">
        <h3>
          <a href="/calendar" class="section-link !text-base">
            Upcoming This Week <Icon name="chevron-right" className="section-link-arrow" />
          </a>
        </h3>
      </div>

      {#if calendarLoading}
        <div class="space-y-2 animate-pulse py-1">
          <div class="h-14 glass-card rounded-[10px]"></div>
          <div class="h-14 glass-card rounded-[10px]"></div>
        </div>
      {:else if upcomingReleases.length === 0}
        <div class="py-10 text-center space-y-1">
          <p class="text-xs text-slate-400">
            No upcoming releases scheduled for your followed titles this week.
          </p>
          <p class="text-[11px] text-slate-500">
            Follow shows, anime or video games to see their release dates here.
          </p>
        </div>
      {:else}
        <div class="space-y-2">
          {#each upcomingReleases as item (item.id)}
            <CalendarReleaseItem {item} variant="agenda" showDate={true} />
          {/each}
        </div>
      {/if}
    </div>
  </div>
</section>
