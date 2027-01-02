<script lang="ts">
  import { onMount } from 'svelte';
  import {
    api,
    type LibraryEntryResponse,
    type CalendarResponse,
    type ScreenCardItem,
    type TimeLeftItem
  } from '$lib/api';
  import FeaturedCarousel from '$lib/components/tracking/FeaturedCarousel.svelte';
  import MediaShelf from '$lib/components/tracking/MediaShelf.svelte';
  import UpNextCard from '$lib/components/tracking/UpNextCard.svelte';
  import Rail from '$lib/components/ui/Rail.svelte';
  import ContinueWatchingCard from '$lib/components/tracking/ContinueWatchingCard.svelte';
  import TitleRow from '$lib/components/tracking/TitleRow.svelte';
  import WeekStrip from '$lib/components/tracking/WeekStrip.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import {
    continueWatchingSort,
    hideFutureContinueWatching,
    visibleKinds
  } from '$lib/stores/preferences';
  import { groupActivity, type ActivityGroup } from '$lib/utils/activity';
  import { addDaysIso } from '$lib/utils/calendarGrid';
  import { formatTimeAgo, todayIso } from '$lib/utils/dates';
  import { animeCard, screenCard } from '$lib/utils/cards';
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
  /** Episode labels in a row of Recent Activity. */
  const MAX_CODES = 4;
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
  let recentActivity: ActivityGroup[] = [];
  let upcomingDays: NonNullable<CalendarResponse['days']> = [];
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
    // Many, because titles with an episode to watch may come after a lot that are up to date
    watchingItems = (await loadInProgress(WATCHED_KINDS, 100)) ?? watchingItems;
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
    const { data } = await api.GET('/api/v1/watch-events', { params: { query: { limit: 100 } } });
    if (data) recentActivity = groupActivity(data.items, 5);
  }

  async function loadCalendar() {
    try {
      const today = todayIso();
      const { data } = await api.GET('/api/v1/calendar', {
        params: { query: { start_date: today, end_date: addDaysIso(today, 6) } }
      });
      upcomingDays = data?.days ?? [];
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
    const refresh = isTitleKind(item.kind) ? loadCurrentTitles : refreshWatching;
    await markNextWatched(item, () => Promise.all([refresh(), loadHistory()]));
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
          <span class="px-2 py-0.5 squircle-sm bg-accent-500/20 border border-accent-400/30 text-accent-300 text-xs font-semibold">
            {visibleWatchingItems.length}
          </span>
        </div>
      </div>

      <Rail label="Continue Watching">
        {#each visibleWatchingItems as item (item.media_id)}
          <div class="w-[68vw] max-w-[300px] md:w-[clamp(300px,19vw,440px)] md:max-w-none shrink-0">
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
  <div class="grid grid-cols-1 lg:grid-cols-2 gap-6 lg:gap-14 pt-4 lg:pt-8 border-t border-white/[0.08]">
    <!-- Recent Activity: one row per title -->
    <div class="space-y-4">
      <div class="flex items-center justify-between">
        <h3>
          <a href="/history" class="section-link !text-base">
            Recent Activity <Icon name="chevron-right" className="section-link-arrow" />
          </a>
        </h3>
      </div>

      {#if recentActivity.length === 0}
        <p class="text-xs text-slate-500 py-10 text-center">
          Nothing in your history yet.
        </p>
      {:else}
        <div>
          {#each recentActivity as { latest, episodes, codes } (latest.media_id)}
            <TitleRow
              href={mediaHref(latest)}
              path={latest.poster_path}
              kind={latest.kind}
              title={latest.title}
              note={formatTimeAgo(latest.watched_at)}
              coverClass="w-[62px]"
            >
              <p class="text-slate-400 mt-0.5">
                {episodes === 0
                  ? kindLabel(latest.kind)
                  : `${episodes} ${episodes === 1 ? 'episode' : 'episodes'}`}
              </p>
              {#if codes.length > 0}
                <div class="mt-1.5 flex flex-wrap gap-1.5">
                  {#each codes.slice(0, MAX_CODES) as code (code)}
                    <span class="activity-code">{code}</span>
                  {/each}
                  {#if codes.length > MAX_CODES}
                    <span class="activity-code">+{codes.length - MAX_CODES}</span>
                  {/if}
                </div>
              {/if}
            </TitleRow>
          {/each}
        </div>
      {/if}
    </div>

    <!-- Releases of the next seven days -->
    <div class="space-y-4">
      <div class="flex items-center justify-between">
        <h3>
          <a href="/calendar" class="section-link !text-base">
            Upcoming This Week <Icon name="chevron-right" className="section-link-arrow" />
          </a>
        </h3>
      </div>

      {#if calendarLoading}
        <div class="space-y-2 animate-pulse py-1">
          <div class="h-14 glass-card squircle"></div>
          <div class="h-14 glass-card squircle"></div>
        </div>
      {:else if !upcomingDays.some((day) => day.items?.length)}
        <div class="py-10 text-center space-y-1">
          <p class="text-xs text-slate-400">
            No upcoming releases scheduled for your followed titles this week.
          </p>
          <p class="text-[11px] text-slate-500">
            Follow shows, anime or video games to see their release dates here.
          </p>
        </div>
      {:else}
        <WeekStrip days={upcomingDays} />
      {/if}
    </div>
  </div>
</section>
