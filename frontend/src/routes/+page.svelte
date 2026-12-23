<script lang="ts">
  import { onMount } from 'svelte';
  import { currentUser } from '$lib/stores/auth';
  import {
    api,
    type LibraryPageResponse,
    type ScreenCardItem,
    type AnimeCardItem,
    type WatchEventResponse,
    type CalendarReleaseItem as CalendarReleaseItemType,
    type TimeLeftItem
  } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import ContinueWatchingCard from '$lib/components/tracking/ContinueWatchingCard.svelte';
  import CalendarReleaseItem from '$lib/components/tracking/CalendarReleaseItem.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { toast } from '$lib/stores/toast';
  import { hideFutureContinueWatching, continueWatchingSort } from '$lib/stores/preferences';
  import { formatTimeAgo } from '$lib/utils/dates';
  import { epCode } from '$lib/utils/episodes';
  import { mediaHref, tmdbImageUrl } from '$lib/utils/media';

  type LibraryItem = LibraryPageResponse['items'][number];

  let loading = true;
  let timeLeft: TimeLeftItem[] = [];
  let calendarLoading = true;
  let watchingItems: LibraryItem[] = [];
  let trendingMovies: ScreenCardItem[] = [];
  let trendingShows: ScreenCardItem[] = [];
  let trendingAnime: AnimeCardItem[] = [];
  let recentEvents: WatchEventResponse[] = [];
  let upcomingReleases: CalendarReleaseItemType[] = [];

  let busyWatchMediaId: string | null = null;
  let moviesShelfEl: HTMLDivElement | null = null;
  let showsShelfEl: HTMLDivElement | null = null;
  let animeShelfEl: HTMLDivElement | null = null;

  $: sortedWatchingItems = [
    ...watchingItems.filter((i) => i.next_episode != null),
    ...watchingItems.filter((i) => i.next_episode == null)
  ];
  $: visibleWatchingItems = (
    $hideFutureContinueWatching
      ? sortedWatchingItems.filter((i) => i.kind === 'movie' || i.next_episode != null)
      : sortedWatchingItems
  ).slice(0, 8);

  async function loadTimeLeft() {
    const { data } = await api.GET('/api/v1/library/time-left');
    if (data) timeLeft = data.items;
  }

  function scrollShelf(el: HTMLDivElement | null, dir: -1 | 1) {
    if (!el) return;
    el.scrollBy({ left: dir * 560, behavior: 'smooth' });
  }

  const formattedToday = new Intl.DateTimeFormat('en-US', {
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric'
  }).format(new Date());

  onMount(async () => {
    loading = true;
    calendarLoading = true;

    // 1. Fetch fast core discovery dashboard content first (Promise.all)
    const corePromise = (async () => {
      void loadTimeLeft();
      try {
        const [watchRes, movieRes, tvRes, animeRes, histRes] = await Promise.all([
          api.GET('/api/v1/library', {
            params: { query: { status: 'watching', sort_by: $continueWatchingSort, sort_dir: 'desc', limit: 20 } }
          }),
          api.GET('/api/v1/movies', { params: { query: { mode: 'trending' } } }),
          api.GET('/api/v1/tv', { params: { query: { mode: 'trending' } } }),
          api.GET('/api/v1/anime/trending', { params: { query: { limit: 14 } } }),
          api.GET('/api/v1/watch-events', { params: { query: { limit: 5 } } })
        ]);

        if (watchRes.data) watchingItems = watchRes.data.items;
        if (movieRes.data) trendingMovies = movieRes.data.items;
        if (tvRes.data) trendingShows = tvRes.data.items;
        if (animeRes.data) trendingAnime = animeRes.data.items;
        if (histRes.data) recentEvents = histRes.data.items;
      } catch {
        // Graceful fallback for offline / mock states
      } finally {
        loading = false;
      }
    })();

    // 2. Fetch upcoming releases independently so it never blocks dashboard rendering
    const calendarPromise = (async () => {
      try {
        const calRes = await api.GET('/api/v1/calendar', { params: { query: { view: 'week' } } });
        if (calRes.data?.days) {
          const todayStr = calRes.data.today ?? new Date().toISOString().slice(0, 10);
          const rawUpcoming = calRes.data.days
            .filter((d) => d.date >= todayStr)
            .flatMap((d) => d.items ?? [])
            .filter((it): it is CalendarReleaseItemType => it != null);
          const seen = new Set<string>();
          const deduped: CalendarReleaseItemType[] = [];
          for (const it of rawUpcoming) {
            if (it?.id && !seen.has(it.id)) {
              seen.add(it.id);
              deduped.push(it);
              if (deduped.length >= 5) break;
            }
          }
          upcomingReleases = deduped;
        }
      } catch {
        // Calendar error should never break discovery page
      } finally {
        calendarLoading = false;
      }
    })();

    await Promise.allSettled([corePromise, calendarPromise]);
  });

  async function handleQuickWatchNext(item: LibraryItem) {
    if (!item.next_episode || busyWatchMediaId) return;
    busyWatchMediaId = item.media_id;
    const ep = item.next_episode;
    const code = epCode(ep.season_number, ep.episode_number);
    try {
      const { data, response } = await api.POST('/api/v1/watch-events', {
        body: {
          media_id: item.media_id,
          season_number: ep.season_number ?? undefined,
          episode_number: ep.episode_number
        }
      });
      if (!response.ok || !data) {
        toast.error(`Could not mark ${item.title} watched (${response.status})`);
        return;
      }
      const res = await api.GET('/api/v1/library', {
        params: { query: { status: 'watching', limit: 8 } }
      });
      if (res.data) watchingItems = res.data.items;
      void loadTimeLeft();

      toast.success(`Marked ${item.title} ${code} watched`, {
        durationMs: 5000,
        action: {
          label: 'Undo',
          onClick: async () => {
            const undoRes = await api.DELETE('/api/v1/watch-events/{event_id}', {
              params: { path: { event_id: data.id } }
            });
            if (undoRes.response.ok) {
              const refresh = await api.GET('/api/v1/library', {
                params: { query: { status: 'watching', limit: 8 } }
              });
              if (refresh.data) watchingItems = refresh.data.items;
              void loadTimeLeft();
              toast.info(`Undid watch for ${item.title} ${code}`);
            } else {
              toast.error(`Could not undo watch (${undoRes.response.status})`);
            }
          }
        }
      });
    } catch {
      toast.error(`Failed to mark ${item.title} watched`);
    } finally {
      busyWatchMediaId = null;
    }
  }
</script>

<svelte:head>
  <title>Discover — Monidio Media</title>
</svelte:head>

<section class="space-y-10">
  <!-- Dashboard Header Bar (Item 10) -->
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

      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {#each visibleWatchingItems as item (item.media_id)}
          <ContinueWatchingCard
            {item}
            busy={busyWatchMediaId === item.media_id}
            timeLeft={timeLeft.find((t) => t.media_id === item.media_id) ?? null}
            showDetailsFallback={true}
            on:markNext={(e) => handleQuickWatchNext(e.detail)}
          />
        {/each}
      </div>
    </div>
  {/if}

  <!-- Trending Movies This Week -->
  <div class="space-y-4">
    <div class="flex items-center justify-between gap-3">
      <h2>
        <a href="/movies?tab=trending" class="section-link">
          Trending Movies <Icon name="chevron-right" className="section-link-arrow" />
        </a>
      </h2>
      <div class="flex items-center gap-2">
        <div class="hidden md:flex items-center gap-1">
          <button
            type="button"
            on:click={() => scrollShelf(moviesShelfEl, -1)}
            aria-label="Scroll trending movies left"
            class="w-7 h-7 rounded-full border border-white/10 bg-white/[0.04] hover:bg-white/[0.1] text-slate-300 hover:text-white inline-flex items-center justify-center transition-colors"
          >
            <Icon name="chevron-left" className="w-4 h-4" />
          </button>
          <button
            type="button"
            on:click={() => scrollShelf(moviesShelfEl, 1)}
            aria-label="Scroll trending movies right"
            class="w-7 h-7 rounded-full border border-white/10 bg-white/[0.04] hover:bg-white/[0.1] text-slate-300 hover:text-white inline-flex items-center justify-center transition-colors"
          >
            <Icon name="chevron-right" className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>

    {#if loading}
      <div class="flex gap-4 overflow-hidden animate-pulse">
        {#each Array(7) as _}
          <div class="w-[155px] sm:w-[170px] md:w-[180px] shrink-0 aspect-[2/3] glass-card"></div>
        {/each}
      </div>
    {:else}
      <div
        bind:this={moviesShelfEl}
        class="flex gap-4 overflow-x-auto snap-x snap-mandatory scroll-smooth pb-2 [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden"
      >
        {#each trendingMovies.slice(0, 14) as item (item.tmdb_id)}
          <div class="w-[155px] sm:w-[170px] md:w-[180px] shrink-0 snap-start">
            <MediaCard
              kind="movie"
              title={item.title}
              releaseYear={item.release_year ?? null}
              releaseDate={item.release_date ?? null}
              isUnreleasedOverride={item.is_unreleased ?? null}
              posterPath={item.poster_path ?? null}
              tmdbId={item.tmdb_id}
              tmdbRating={item.tmdb_vote_average ?? null}
              imdbRating={item.imdb_rating ?? null}
              status={item.library_status ?? null}
            />
          </div>
        {/each}
      </div>
    {/if}
  </div>

  <!-- Trending TV Shows This Week -->
  <div class="space-y-4">
    <div class="flex items-center justify-between gap-3">
      <h2>
        <a href="/tv?tab=trending" class="section-link">
          Trending Shows <Icon name="chevron-right" className="section-link-arrow" />
        </a>
      </h2>
      <div class="flex items-center gap-2">
        <div class="hidden md:flex items-center gap-1">
          <button
            type="button"
            on:click={() => scrollShelf(showsShelfEl, -1)}
            aria-label="Scroll trending shows left"
            class="w-7 h-7 rounded-full border border-white/10 bg-white/[0.04] hover:bg-white/[0.1] text-slate-300 hover:text-white inline-flex items-center justify-center transition-colors"
          >
            <Icon name="chevron-left" className="w-4 h-4" />
          </button>
          <button
            type="button"
            on:click={() => scrollShelf(showsShelfEl, 1)}
            aria-label="Scroll trending shows right"
            class="w-7 h-7 rounded-full border border-white/10 bg-white/[0.04] hover:bg-white/[0.1] text-slate-300 hover:text-white inline-flex items-center justify-center transition-colors"
          >
            <Icon name="chevron-right" className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>

    {#if loading}
      <div class="flex gap-4 overflow-hidden animate-pulse">
        {#each Array(7) as _}
          <div class="w-[155px] sm:w-[170px] md:w-[180px] shrink-0 aspect-[2/3] glass-card"></div>
        {/each}
      </div>
    {:else}
      <div
        bind:this={showsShelfEl}
        class="flex gap-4 overflow-x-auto snap-x snap-mandatory scroll-smooth pb-2 [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden"
      >
        {#each trendingShows.slice(0, 14) as item (item.tmdb_id)}
          <div class="w-[155px] sm:w-[170px] md:w-[180px] shrink-0 snap-start">
            <MediaCard
              kind="tv"
              title={item.title}
              releaseYear={item.release_year ?? null}
              releaseDate={item.release_date ?? null}
              isUnreleasedOverride={item.is_unreleased ?? null}
              posterPath={item.poster_path ?? null}
              tmdbId={item.tmdb_id}
              tmdbRating={item.tmdb_vote_average ?? null}
              imdbRating={item.imdb_rating ?? null}
              status={item.library_status ?? null}
            />
          </div>
        {/each}
      </div>
    {/if}
  </div>

  <!-- Trending Animes This Week -->
  <div class="space-y-4">
    <div class="flex items-center justify-between gap-3">
      <h2>
        <a href="/anime?tab=trending" class="section-link">
          Trending Anime <Icon name="chevron-right" className="section-link-arrow" />
        </a>
      </h2>
      <div class="flex items-center gap-2">
        <div class="hidden md:flex items-center gap-1">
          <button
            type="button"
            on:click={() => scrollShelf(animeShelfEl, -1)}
            aria-label="Scroll trending animes left"
            class="w-7 h-7 rounded-full border border-white/10 bg-white/[0.04] hover:bg-white/[0.1] text-slate-300 hover:text-white inline-flex items-center justify-center transition-colors"
          >
            <Icon name="chevron-left" className="w-4 h-4" />
          </button>
          <button
            type="button"
            on:click={() => scrollShelf(animeShelfEl, 1)}
            aria-label="Scroll trending animes right"
            class="w-7 h-7 rounded-full border border-white/10 bg-white/[0.04] hover:bg-white/[0.1] text-slate-300 hover:text-white inline-flex items-center justify-center transition-colors"
          >
            <Icon name="chevron-right" className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>

    {#if loading}
      <div class="flex gap-4 overflow-hidden animate-pulse">
        {#each Array(7) as _}
          <div class="w-[155px] sm:w-[170px] md:w-[180px] shrink-0 aspect-[2/3] glass-card"></div>
        {/each}
      </div>
    {:else}
      <div
        bind:this={animeShelfEl}
        class="flex gap-4 overflow-x-auto snap-x snap-mandatory scroll-smooth pb-2 [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden"
      >
        {#each trendingAnime.slice(0, 14) as item (item.anilist_id)}
          <div class="w-[155px] sm:w-[170px] md:w-[180px] shrink-0 snap-start">
            <MediaCard
              mediaId={item.media_id ?? null}
              kind="anime"
              title={item.display_title}
              releaseYear={item.season_year ?? null}
              posterPath={item.cover_image ?? null}
              anilistId={item.anilist_id}
              anilistScore={item.anilist_average_score ?? null}
              malScore={item.mal_score ?? null}
              status={item.library_status ?? null}
              airingStatus={item.status ?? null}
              isAdult={item.is_adult ?? false}
            />
          </div>
        {/each}
      </div>
    {/if}
  </div>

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
          No watch history logged yet. Start watching to see your timeline!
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
            Follow shows or anime to track their upcoming air dates automatically.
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
