<script lang="ts">
  import { onMount } from 'svelte';
  import { currentUser } from '$lib/stores/auth';
  import {
    api,
    type LibraryPageResponse,
    type ScreenCardItem,
    type AnimeCardItem,
    type WatchEventResponse
  } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';

  type LibraryItem = LibraryPageResponse['items'][number];

  let loading = true;
  let watchingItems: LibraryItem[] = [];
  let trendingMovies: ScreenCardItem[] = [];
  let trendingShows: ScreenCardItem[] = [];
  let trendingAnime: AnimeCardItem[] = [];
  let recentEvents: WatchEventResponse[] = [];
  let trendingTab: 'all' | 'movies' | 'tv' | 'anime' = 'all';

  let busyWatchMediaId: string | null = null;

  onMount(async () => {
    loading = true;
    try {
      const [watchRes, movieRes, tvRes, animeRes, histRes] = await Promise.all([
        api.GET('/api/v1/library', { params: { query: { status: 'watching', limit: 8 } } }),
        api.GET('/api/v1/movies', { params: { query: { mode: 'trending' } } }),
        api.GET('/api/v1/tv', { params: { query: { mode: 'trending' } } }),
        api.GET('/api/v1/anime/trending', { params: { query: { limit: 10 } } }),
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
  });

  async function handleQuickWatchNext(item: LibraryItem) {
    if (!item.next_episode || busyWatchMediaId) return;
    busyWatchMediaId = item.media_id;
    try {
      await api.POST('/api/v1/watch-events', {
        body: {
          media_id: item.media_id,
          season_number: item.next_episode.season_number ?? undefined,
          episode_number: item.next_episode.episode_number
        }
      });
      // Refresh watching list
      const res = await api.GET('/api/v1/library', {
        params: { query: { status: 'watching', limit: 8 } }
      });
      if (res.data) watchingItems = res.data.items;
    } finally {
      busyWatchMediaId = null;
    }
  }

  function formatTimeAgo(dateStr: string | null | undefined): string {
    if (!dateStr) return '';
    const diffMs = Date.now() - new Date(dateStr).getTime();
    const diffHours = Math.floor(diffMs / (1000 * 60 * 60));
    if (diffHours < 1) return 'Just now';
    if (diffHours < 24) return `${diffHours}h ago`;
    const diffDays = Math.floor(diffHours / 24);
    if (diffDays === 1) return 'Yesterday';
    return `${diffDays}d ago`;
  }
</script>

<svelte:head>
  <title>Discover — Monidio Media</title>
</svelte:head>

<section class="space-y-10">
  <!-- Hero Banner -->
  <div class="relative overflow-hidden rounded-3xl bg-gradient-to-br from-indigo-950/40 via-neutral-900/90 to-neutral-950 border border-neutral-800/80 p-6 sm:p-8">
    <div class="absolute -right-20 -top-20 w-80 h-80 bg-indigo-600/10 rounded-full blur-3xl pointer-events-none"></div>
    <div class="relative z-10 flex flex-col md:flex-row md:items-center md:justify-between gap-6">
      <div class="space-y-2 max-w-xl">
        <div class="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-indigo-500/15 border border-indigo-500/30 text-indigo-300 text-xs font-semibold">
          <span>✨</span>
          <span>Personal Media Hub</span>
        </div>
        <h1 class="text-2xl sm:text-3xl lg:text-4xl font-extrabold text-neutral-100 tracking-tight">
          Welcome back{#if $currentUser?.display_name}, <span class="text-indigo-400">{$currentUser.display_name}</span>{/if}
        </h1>
        <p class="text-sm text-neutral-400 leading-relaxed">
          Your self-hosted library tracking Movies, TV Shows, and Anime with live TMDB discovery, offline IMDb catalogs, and AniList & MAL scores.
        </p>
      </div>

      <!-- Quick Quick-Stats / Actions -->
      <div class="flex flex-wrap items-center gap-3">
        <a
          href="/movies"
          class="px-4 py-2.5 rounded-xl bg-neutral-900/90 border border-neutral-800 hover:border-indigo-500/50 hover:bg-neutral-800 text-xs font-semibold text-neutral-200 transition-all shadow-sm flex items-center gap-2"
        >
          <span class="text-emerald-400">🎬</span>
          <span>Explore Movies</span>
        </a>
        <a
          href="/tv"
          class="px-4 py-2.5 rounded-xl bg-neutral-900/90 border border-neutral-800 hover:border-indigo-500/50 hover:bg-neutral-800 text-xs font-semibold text-neutral-200 transition-all shadow-sm flex items-center gap-2"
        >
          <span class="text-indigo-400">📺</span>
          <span>Explore TV</span>
        </a>
        <a
          href="/anime"
          class="px-4 py-2.5 rounded-xl bg-neutral-900/90 border border-neutral-800 hover:border-indigo-500/50 hover:bg-neutral-800 text-xs font-semibold text-neutral-200 transition-all shadow-sm flex items-center gap-2"
        >
          <span class="text-sky-400">⚡</span>
          <span>Anime Catalog</span>
        </a>
      </div>
    </div>
  </div>

  <!-- Continue Watching Section -->
  {#if watchingItems.length > 0}
    <div class="space-y-4">
      <div class="flex items-center justify-between">
        <div class="flex items-center gap-2.5">
          <h2 class="text-lg font-bold text-neutral-100 tracking-tight">Continue Watching</h2>
          <span class="px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 text-xs font-semibold">
            {watchingItems.length}
          </span>
        </div>
        <a href="/tv" class="text-xs font-semibold text-indigo-400 hover:text-indigo-300 transition-colors">
          View all library →
        </a>
      </div>

      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {#each watchingItems as item (item.media_id)}
          <div class="p-4 rounded-2xl bg-neutral-900/90 border border-neutral-800/80 hover:border-indigo-500/50 transition-all flex flex-col justify-between gap-3 group shadow-sm">
            <div class="flex items-start gap-3">
              {#if item.poster_path}
                <img
                  src={item.poster_path.startsWith('http') ? item.poster_path : `https://image.tmdb.org/t/p/w200${item.poster_path}`}
                  alt={item.title ?? ''}
                  class="w-16 h-24 rounded-xl object-cover border border-neutral-800 flex-shrink-0"
                />
              {:else}
                <div class="w-16 h-24 rounded-xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-[10px] text-neutral-600 flex-shrink-0">
                  No Pic
                </div>
              {/if}

              <div class="min-w-0 flex-1 space-y-1">
                <span class="text-[10px] uppercase font-bold tracking-wider text-indigo-400">
                  {item.kind === 'tv' ? 'TV Series' : item.kind === 'anime' ? 'Anime' : 'Movie'}
                </span>
                <a
                  href={item.kind === 'anime' && item.anilist_id
                    ? `/anime/${item.anilist_id}`
                    : item.kind === 'movie' && item.tmdb_id
                      ? `/movies/${item.tmdb_id}`
                      : item.kind === 'tv' && item.tmdb_id
                        ? `/tv/${item.tmdb_id}`
                        : '#'}
                  class="block text-xs font-bold text-neutral-100 hover:text-indigo-400 truncate transition-colors"
                >
                  {item.title}
                </a>

                {#if item.next_episode}
                  <p class="text-xs text-neutral-300 font-medium">
                    Up next: <span class="text-indigo-400 font-mono font-bold">
                      {item.next_episode.season_number != null
                        ? `S${item.next_episode.season_number}E${item.next_episode.episode_number}`
                        : `Ep ${item.next_episode.episode_number}`}
                    </span>
                  </p>
                {/if}

                {#if item.total_episodes}
                  <div class="pt-1.5 space-y-1">
                    <div class="w-full h-1.5 rounded-full bg-neutral-950 overflow-hidden border border-neutral-800/80">
                      <div
                        class="h-full bg-indigo-500 rounded-full transition-all"
                        style="width: {Math.min(100, Math.round(((item.episodes_watched ?? 0) / item.total_episodes) * 100))}%"
                      ></div>
                    </div>
                    <p class="text-[10px] text-neutral-500 font-mono">
                      {item.episodes_watched ?? 0} / {item.total_episodes} eps ({Math.round(((item.episodes_watched ?? 0) / item.total_episodes) * 100)}%)
                    </p>
                  </div>
                {/if}
              </div>
            </div>

            {#if item.next_episode}
              <button
                type="button"
                disabled={busyWatchMediaId === item.media_id}
                on:click={() => handleQuickWatchNext(item)}
                class="w-full py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition-all shadow-sm flex items-center justify-center gap-1.5 disabled:opacity-50"
              >
                {#if busyWatchMediaId === item.media_id}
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
            {/if}
          </div>
        {/each}
      </div>
    </div>
  {/if}

  <!-- Trending This Week -->
  <div class="space-y-5">
    <div class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
      <div>
        <h2 class="text-lg font-bold text-neutral-100 tracking-tight">Trending This Week</h2>
        <p class="text-xs text-neutral-400">Popular releases and highest-rated titles</p>
      </div>

      <!-- Scope Pill Tabs -->
      <div class="inline-flex rounded-xl bg-neutral-950 p-1 border border-neutral-800 self-start sm:self-auto">
        {#each [
          { id: 'all', label: 'All' },
          { id: 'movies', label: 'Movies' },
          { id: 'tv', label: 'TV Shows' },
          { id: 'anime', label: 'Anime' }
        ] as tab}
          <button
            type="button"
            on:click={() => (trendingTab = tab.id as any)}
            class="px-3 py-1 rounded-lg text-xs font-semibold transition-all {trendingTab === tab.id
              ? 'bg-neutral-800 text-white shadow-sm'
              : 'text-neutral-400 hover:text-neutral-200'}"
          >
            {tab.label}
          </button>
        {/each}
      </div>
    </div>

    <!-- Trending Grid -->
    {#if loading}
      <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4 animate-pulse">
        {#each Array(6) as _}
          <div class="aspect-[2/3] rounded-2xl bg-neutral-900 border border-neutral-800"></div>
        {/each}
      </div>
    {:else}
      {@const itemsToShow =
        trendingTab === 'movies'
          ? trendingMovies.slice(0, 6)
          : trendingTab === 'tv'
            ? trendingShows.slice(0, 6)
            : trendingTab === 'anime'
              ? []
              : [...trendingShows.slice(0, 2), ...trendingMovies.slice(0, 2)]}

      {#if trendingTab === 'anime'}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each trendingAnime.slice(0, 6) as item (item.anilist_id)}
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
              isAdult={item.is_adult ?? false}
            />
          {/each}
        </div>
      {:else if trendingTab === 'all'}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each trendingShows.slice(0, 2) as item (item.tmdb_id)}
            <MediaCard
              kind="tv"
              title={item.title}
              releaseYear={item.release_year ?? null}
              posterPath={item.poster_path ?? null}
              tmdbId={item.tmdb_id}
              tmdbRating={item.tmdb_vote_average ?? null}
              imdbRating={item.imdb_rating ?? null}
              status={item.library_status ?? null}
            />
          {/each}
          {#each trendingMovies.slice(0, 2) as item (item.tmdb_id)}
            <MediaCard
              kind="movie"
              title={item.title}
              releaseYear={item.release_year ?? null}
              posterPath={item.poster_path ?? null}
              tmdbId={item.tmdb_id}
              tmdbRating={item.tmdb_vote_average ?? null}
              imdbRating={item.imdb_rating ?? null}
              status={item.library_status ?? null}
            />
          {/each}
          {#each trendingAnime.slice(0, 2) as item (item.anilist_id)}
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
              isAdult={item.is_adult ?? false}
            />
          {/each}
        </div>
      {:else}
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each itemsToShow as item (item.tmdb_id)}
            <MediaCard
              kind={trendingTab === 'movies' ? 'movie' : 'tv'}
              title={item.title}
              releaseYear={item.release_year ?? null}
              posterPath={item.poster_path ?? null}
              tmdbId={item.tmdb_id}
              tmdbRating={item.tmdb_vote_average ?? null}
              imdbRating={item.imdb_rating ?? null}
              status={item.library_status ?? null}
            />
          {/each}
        </div>
      {/if}
    {/if}
  </div>

  <!-- Bottom Section: Recent Activity & Catalog Quick Links -->
  <div class="grid grid-cols-1 lg:grid-cols-3 gap-6 pt-4 border-t border-neutral-800/60">
    <!-- Recent Activity Timeline -->
    <div class="lg:col-span-2 p-6 rounded-2xl bg-neutral-900/90 border border-neutral-800/80 space-y-4">
      <div class="flex items-center justify-between">
        <h3 class="text-sm font-bold text-neutral-100 flex items-center gap-2">
          <span>🕒</span>
          <span>Recent Activity</span>
        </h3>
        <a href="/history" class="text-xs font-semibold text-indigo-400 hover:text-indigo-300 transition-colors">
          View full history →
        </a>
      </div>

      {#if recentEvents.length === 0}
        <p class="text-xs text-neutral-500 py-6 text-center">
          No watch history logged yet. Start watching to see your timeline!
        </p>
      {:else}
        <div class="space-y-3">
          {#each recentEvents as ev (ev.id)}
            <div class="p-3 rounded-xl bg-neutral-950 border border-neutral-800/80 flex items-center justify-between gap-3 text-xs">
              <div class="flex items-center gap-3">
                <span class="w-2 h-2 rounded-full bg-emerald-400 inline-block"></span>
                <span class="text-neutral-200 font-semibold">{ev.title}</span>
                {#if ev.season_number != null && ev.episode_number != null}
                  <span class="text-indigo-400 font-mono text-[11px]">
                    S{ev.season_number}E{ev.episode_number}
                  </span>
                {:else if ev.episode_number != null}
                  <span class="text-indigo-400 font-mono text-[11px]">
                    Ep {ev.episode_number}
                  </span>
                {/if}
              </div>
              <span class="text-neutral-500 text-[11px] font-mono">
                {formatTimeAgo(ev.watched_at)}
              </span>
            </div>
          {/each}
        </div>
      {/if}
    </div>

    <!-- Quick Navigation Cards -->
    <div class="space-y-3">
      <a
        href="/anime"
        class="p-4 rounded-2xl bg-neutral-900 border border-neutral-800 hover:border-sky-500/50 transition-all flex items-center gap-4 group"
      >
        <div class="w-10 h-10 rounded-xl bg-sky-950/80 border border-sky-800/60 text-sky-400 flex items-center justify-center font-bold text-sm group-hover:scale-105 transition-transform">
          AL
        </div>
        <div>
          <h4 class="text-xs font-bold text-neutral-100 group-hover:text-sky-400 transition-colors">
            Anime Catalog
          </h4>
          <p class="text-[11px] text-neutral-400">
            Seasonal charts, AniList GraphQL sync, and MAL ratings
          </p>
        </div>
      </a>

      <a
        href="/movies"
        class="p-4 rounded-2xl bg-neutral-900 border border-neutral-800 hover:border-emerald-500/50 transition-all flex items-center gap-4 group"
      >
        <div class="w-10 h-10 rounded-xl bg-emerald-950/80 border border-emerald-800/60 text-emerald-400 flex items-center justify-center font-bold text-sm group-hover:scale-105 transition-transform">
          TM
        </div>
        <div>
          <h4 class="text-xs font-bold text-neutral-100 group-hover:text-emerald-400 transition-colors">
            Movies & Discover
          </h4>
          <p class="text-[11px] text-neutral-400">
            TMDB live discover and weighted IMDb catalog
          </p>
        </div>
      </a>

      <a
        href="/tv"
        class="p-4 rounded-2xl bg-neutral-900 border border-neutral-800 hover:border-indigo-500/50 transition-all flex items-center gap-4 group"
      >
        <div class="w-10 h-10 rounded-xl bg-indigo-950/80 border border-indigo-800/60 text-indigo-400 flex items-center justify-center font-bold text-sm group-hover:scale-105 transition-transform">
          TV
        </div>
        <div>
          <h4 class="text-xs font-bold text-neutral-100 group-hover:text-indigo-400 transition-colors">
            TV Shows & Seasons
          </h4>
          <p class="text-[11px] text-neutral-400">
            Episode tracking, season heatmaps, and progress
          </p>
        </div>
      </a>
    </div>
  </div>
</section>
