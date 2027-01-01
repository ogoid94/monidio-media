<script lang="ts">
  import { onMount } from 'svelte';
  import {
    api,
    type LibraryEntryResponse,
    type WatchEventResponse,
    type CalendarReleaseItem as CalendarReleaseItemType,
    type ScreenCardItem,
    type TimeLeftItem
  } from '$lib/api';
  import FeaturedCarousel from '$lib/components/tracking/FeaturedCarousel.svelte';
  import Cover from '$lib/components/tracking/Cover.svelte';
  import MediaShelf from '$lib/components/tracking/MediaShelf.svelte';
  import UpNextCard from '$lib/components/tracking/UpNextCard.svelte';
  import Rail from '$lib/components/ui/Rail.svelte';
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
  import { trendingSlide, watchingSlides, withDetails, type FeaturedSlide } from '$lib/utils/featured';
  import { isPhone } from '$lib/utils/overlay';
  import { currentEntry, markNextWatched } from '$lib/utils/quickWatch';
  import {
    TITLE_KINDS,
    WATCHED_KINDS,
    kindLabel,
    isTitleKind,
    mediaHref,
    type MediaKind
  } from '$lib/utils/media';

  const SHELF_SIZE = 14;
  /** Titles of each group in the carousel: shows, movies and in progress. */
  const FEATURED_EACH = 2;

  let loading = true;
  let calendarLoading = true;
  let timeLeft: TimeLeftItem[] = [];
  let watchingItems: LibraryEntryResponse[] = [];
  /** Books being read, board games and video games being played. */
  let currentTitles: LibraryEntryResponse[] = [];
  let movies: ScreenCardItem[] = [];
  let shows: ScreenCardItem[] = [];
  /** Stay in the carousel after they were marked as watched, until the page is opened again. */
  let savedFeatured: string[] = [];
  let inProgress: FeaturedSlide[] = [];
  let inProgressRequested = false;
  let featuredLoading = true;
  let trendingAnime: ReturnType<typeof animeCard>[] = [];
  let recentEvents: WatchEventResponse[] = [];
  let upcomingReleases: CalendarReleaseItemType[] = [];
  let busyWatchMediaId: string | null = null;

  $: sortedWatchingItems = [
    ...watchingItems.filter((i) => i.next_episode != null),
    ...watchingItems.filter((i) => i.next_episode == null)
  ];
  /** Without titles that wait for a new episode, if the user hides those. */
  const inContinueWatching = (i: LibraryEntryResponse, hideFuture: boolean) =>
    !hideFuture || i.kind === 'movie' || i.next_episode != null;
  $: visibleWatchingItems = sortedWatchingItems
    .filter((i) => inContinueWatching(i, $hideFutureContinueWatching))
    .slice(0, 12);

  /** The most popular titles that aren't finished or dropped. */
  function pickTrending(
    kind: 'movie' | 'tv',
    items: ScreenCardItem[],
    saved: string[],
    watching: FeaturedSlide[]
  ) {
    if (!$visibleKinds.includes(kind)) return [];
    return items
      .map(trendingSlide)
      .filter((s) => !watching.some((w) => w.key === s.key))
      .filter((s) => saved.includes(s.key) || !['completed', 'dropped'].includes(s.status ?? ''))
      .slice(0, FEATURED_EACH);
  }
  $: trendingSlides = [
    ...pickTrending('tv', $visibleKinds && shows, savedFeatured, inProgress),
    ...pickTrending('movie', $visibleKinds && movies, savedFeatured, inProgress)
  ];
  // Together, so that the first title doesn't change while the page loads
  $: featured =
    loading || featuredLoading
      ? []
      : [...trendingSlides, ...inProgress.filter((s) => $visibleKinds.includes(s.kind))];
  $: if (!$isPhone && !inProgressRequested) void loadFeaturedInProgress();
  $: trendingMovies = movies.slice(0, SHELF_SIZE).map((i) => screenCard(i, 'movie'));
  $: trendingShows = shows.slice(0, SHELF_SIZE).map((i) => screenCard(i, 'tv'));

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

  async function loadFeaturedInProgress() {
    inProgressRequested = true;
    try {
      inProgress = await watchingSlides(
        WATCHED_KINDS.filter((kind) => $visibleKinds.includes(kind)),
        FEATURED_EACH,
        (entry) => inContinueWatching(entry, $hideFutureContinueWatching)
      );
    } finally {
      featuredLoading = false;
    }
    for (const slide of inProgress) {
      void withDetails(slide).then(({ facts, scores, backdropUrl }) => {
        inProgress = inProgress.map((s) =>
          s.key === slide.key ? { ...s, facts, scores, backdropUrl } : s
        );
      });
    }
  }

  /** Shows the new status on the title's card in the shelf as well. */
  function featuredSaved(slide: FeaturedSlide, status: string) {
    savedFeatured = [...savedFeatured, slide.key];
    const update = (i: ScreenCardItem) =>
      i.tmdb_id === slide.tmdbId ? { ...i, library_status: status, in_library: true } : i;
    if (slide.kind === 'tv') shows = shows.map(update);
    else movies = movies.map(update);
    inProgress = inProgress.map((s) => (s.key === slide.key ? { ...s, status } : s));
    void loadHistory();
  }

  async function featuredMarkNext(slide: FeaturedSlide) {
    if (!slide.entry) return;
    await markNextWatched(slide.entry, async () => {
      const entry = await currentEntry(slide.entry?.media_id ?? '');
      if (entry) {
        inProgress = inProgress.map((s) =>
          s.key === slide.key ? { ...s, entry, status: entry.status } : s
        );
      }
      await Promise.all([refreshWatching(), loadHistory()]);
    });
  }

  const refreshWatching = () => Promise.all([loadWatching(), loadTimeLeft()]);

  async function loadTrending() {
    const query = { mode: 'trending' as const };
    await Promise.allSettled([
      api
        .GET('/api/v1/movies', { params: { query } })
        .then(({ data }) => {
          movies = data?.items ?? [];
        }),
      api
        .GET('/api/v1/tv', { params: { query } })
        .then(({ data }) => {
          shows = data?.items ?? [];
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
  <title>Home - Monidio Media</title>
</svelte:head>

<h1 class="sr-only">Home</h1>

<section class="flex flex-col gap-8 md:gap-10">
  <!-- Phones start with Continue Watching, without the featured titles -->
  {#if !$isPhone && (featured.length > 0 || loading || featuredLoading)}
    <FeaturedCarousel slides={featured} onSaved={featuredSaved} onMarkNext={featuredMarkNext} />
  {/if}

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
          <span class="px-2 py-0.5 rounded-[4px] bg-accent-500/20 border border-accent-400/30 text-accent-300 text-xs font-semibold">
            {visibleWatchingItems.length}
          </span>
        </div>
      </div>

      <Rail label="Continue Watching">
        {#each visibleWatchingItems as item (item.media_id)}
          <div class="w-[68vw] max-w-[300px] md:w-[clamp(270px,17vw,380px)] md:max-w-none shrink-0">
            <UpNextCard
              {item}
              busy={busyWatchMediaId === item.media_id}
              timeLeft={timeLeft.find((t) => t.media_id === item.media_id) ?? null}
              on:markNext={(e) => handleQuickWatchNext(e.detail)}
            />
          </div>
        {/each}
      </Rail>
    </div>
  {/if}

  {#if currentTitles.length > 0}
    <div class="space-y-4">
      <h2>
        <a href="/library?status=watching" class="section-link">
          Reading &amp; Playing <Icon name="chevron-right" className="section-link-arrow" />
        </a>
      </h2>
      <div class="row-grid">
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
    <div class="glass-card flat-phone p-6 space-y-4">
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
            <a
              {href}
              class="glass-inset p-2.5 flex items-center justify-between gap-3 text-xs hover:border-accent-400/40 transition-all group rounded-[6px]"
            >
              <div class="flex items-center gap-3 min-w-0">
                <Cover
                  path={ev.poster_path}
                  kind={ev.kind}
                  alt={ev.title}
                  className="w-8 h-12 rounded-[6px]"
                />
                <div class="min-w-0 space-y-0.5">
                  <p class="text-slate-100 font-semibold group-hover:text-accent-300 transition-colors truncate">
                    {ev.title}
                  </p>
                  {#if epCode(ev.season_number, ev.episode_number)}
                    <span class="inline-block px-1.5 py-0.5 rounded bg-accent-500/15 border border-accent-400/30 text-accent-300 text-[10px] font-bold">
                      {epCode(ev.season_number, ev.episode_number)}
                    </span>
                  {:else}
                    <span class="text-[11px] text-slate-400">{kindLabel(ev.kind)}</span>
                  {/if}
                </div>
              </div>
              <span class="text-slate-400 text-[11px] shrink-0">
                {formatTimeAgo(ev.watched_at)}
              </span>
            </a>
          {/each}
        </div>
      {/if}
    </div>

    <!-- Upcoming Releases This Week -->
    <div class="glass-card flat-phone p-6 space-y-4">
      <div class="flex items-center justify-between">
        <h3>
          <a href="/calendar" class="section-link !text-base">
            Upcoming This Week <Icon name="chevron-right" className="section-link-arrow" />
          </a>
        </h3>
      </div>

      {#if calendarLoading}
        <div class="space-y-2 animate-pulse py-1">
          <div class="h-14 glass-card rounded-[6px]"></div>
          <div class="h-14 glass-card rounded-[6px]"></div>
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
