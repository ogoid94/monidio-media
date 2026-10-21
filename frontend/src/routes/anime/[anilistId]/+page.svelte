<script lang="ts">
  import { page } from '$app/stores';
  import {
    api,
    type AnimeDetailResponse,
    type AnimeTmdbComparisonResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import StatusPicker from '$lib/components/tracking/StatusPicker.svelte';
  import FollowToggle from '$lib/components/tracking/FollowToggle.svelte';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import NotesEditor from '$lib/components/tracking/NotesEditor.svelte';
  import ListPicker from '$lib/components/tracking/ListPicker.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import AnimeSeasonComparison from '$lib/components/tracking/AnimeSeasonComparison.svelte';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';

  let anime: AnimeDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let showMetadata: AnimeTmdbComparisonResponse['show_metadata'] = null;
  let isStandaloneMovie = false;
  let loading = true;
  let error: string | null = null;
  let loggingWatch = false;
  let markingAnime = false;
  let unwatchingAnime = false;

  $: todayStr = new Date().toISOString().slice(0, 10);
  $: isUnreleased =
    anime?.status === 'NOT_YET_RELEASED' ||
    Boolean(anime?.start_date && anime.start_date.slice(0, 10) > todayStr);

  $: anilistId = Number($page.params.anilistId);
  $: if (anilistId) {
    loadDetail(anilistId);
  }

  $: isMovieOrSingleStandalone =
    anime?.format === 'MOVIE' || isStandaloneMovie;

  $: movieWatchCount = (tracking?.watched_counts ?? []).reduce(
    (sum, c) =>
      c.season_number == null && (c.episode_number == null || c.episode_number === 1)
        ? sum + c.count
        : sum,
    0
  );

  $: watchedCounts = (tracking?.watched_counts ?? []).reduce<Record<number, number>>((acc, c) => {
    if (c.season_number == null && c.episode_number != null) {
      acc[c.episode_number] = c.count;
    }
    return acc;
  }, {});

  $: episodesWatched =
    tracking?.library_entry?.episodes_watched ??
    Object.values(watchedCounts).filter((c) => c > 0).length;

  async function loadDetail(id: number) {
    loading = true;
    error = null;
    showMetadata = null;
    isStandaloneMovie = false;
    const { data, error: apiErr } = await api.GET('/api/v1/anime/{anilist_id}', {
      params: { path: { anilist_id: id } }
    });
    if (apiErr || !data) {
      error = 'Anime entry not found.';
      anime = null;
    } else {
      anime = data;
      await loadTracking(anime.media_id);
    }
    loading = false;
  }

  async function loadTracking(mediaId: string) {
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: mediaId } }
    });
    if (data) {
      tracking = data;
    }
  }

  async function logStandaloneAnimeWatch() {
    if (!anime) return;
    loggingWatch = true;
    try {
      await api.POST('/api/v1/watch-events', {
        body: {
          media_id: anime.media_id,
          season_number: null,
          episode_number: anime.episodes === 1 ? 1 : null
        }
      });
      await loadTracking(anime.media_id);
      syncMediaStatusInDiscoverState({
        mediaId: anime.media_id,
        anilistId: anime.anilist_id,
        status: tracking?.library_entry?.status ?? null
      });
    } finally {
      loggingWatch = false;
    }
  }

  async function markWholeAnimeWatched() {
    if (!anime) return;
    markingAnime = true;
    await api.POST('/api/v1/watch-events/pass', {
      body: { media_id: anime.media_id }
    });
    await loadTracking(anime.media_id);
    syncMediaStatusInDiscoverState({
      mediaId: anime.media_id,
      anilistId: anime.anilist_id,
      status: tracking?.library_entry?.status ?? null
    });
    markingAnime = false;
  }

  async function unwatchWholeAnime() {
    if (!anime) return;
    unwatchingAnime = true;
    await api.POST('/api/v1/watch-events/unwatch', {
      body: { media_id: anime.media_id }
    });
    await loadTracking(anime.media_id);
    syncMediaStatusInDiscoverState({
      mediaId: anime.media_id,
      anilistId: anime.anilist_id,
      status: tracking?.library_entry?.status ?? null
    });
    unwatchingAnime = false;
  }
</script>

<svelte:head>
  <title>{anime ? `${anime.display_title} — Monidio Media` : 'Anime — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <a
    href="/anime"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-neutral-400 hover:text-neutral-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back to Anime
  </a>
</div>

{#if loading}
  <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-sm text-neutral-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin"></div>
    <span>Loading anime details...</span>
  </div>
{:else if error || !anime}
  <div class="p-8 rounded-2xl bg-rose-950/20 border border-rose-900/40 text-center text-sm text-rose-300">
    {error ?? 'Not found'}
  </div>
{:else}
  <article class="space-y-8">
    <!-- Hero Header with Wide Landscape Banner & Bottom Blur -->
    <div class="relative -mx-4 md:-mx-4 rounded-none sm:rounded-3xl border-y sm:border border-neutral-800/80 bg-neutral-900 shadow-2xl">
      {#if anime.banner_image}
        <div class="absolute inset-0 z-0 overflow-hidden sm:rounded-3xl pointer-events-none">
          <img
            src={anime.banner_image}
            alt=""
            class="w-full h-full object-cover object-center opacity-45 scale-105"
          />
          <div class="absolute inset-0 bg-gradient-to-r from-neutral-950/90 via-neutral-900/65 to-neutral-900/40"></div>
          <div class="absolute inset-x-0 bottom-0 h-2/5 bg-gradient-to-t from-neutral-900 via-neutral-900/90 to-transparent backdrop-blur-md"></div>
        </div>
      {/if}

      <div class="relative z-10 p-6 md:p-8 flex flex-col md:flex-row gap-8">
        {#if anime.cover_image}
          <img
            src={anime.cover_image}
            alt={anime.display_title}
            class="w-48 md:w-64 rounded-2xl object-cover self-center md:self-start border border-neutral-700/60 shadow-2xl flex-shrink-0"
          />
        {/if}

        <div class="flex-1 space-y-5">
          <div>
            <div class="flex flex-wrap items-center gap-2">
              <h1 class="text-3xl md:text-4xl font-extrabold text-neutral-100 tracking-tight">{anime.display_title}</h1>
              {#if anime.is_adult}
                <span class="px-2 py-0.5 rounded-md bg-rose-600 text-xs font-bold text-white shadow-sm">18+</span>
              {/if}
              {#if anime.status}
                <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-neutral-800/80 border border-neutral-700 text-neutral-300">
                  {anime.status}
                </span>
              {/if}
            </div>
            {#if anime.title_romaji && anime.title_romaji !== anime.display_title}
              <p class="text-sm text-neutral-400 mt-1">{anime.title_romaji}</p>
            {/if}
            {#if anime.title_english && anime.title_english !== anime.display_title}
              <p class="text-xs text-neutral-500">{anime.title_english}</p>
            {/if}
          </div>

          <!-- Overall Entry Progress Bar (for multi-episode TV/OVA entries, hidden for standalone movies) -->
          {#if !isMovieOrSingleStandalone && tracking?.library_entry && anime.episodes}
            <div class="max-w-md p-3.5 rounded-2xl bg-neutral-950/70 border border-neutral-800/80 backdrop-blur-md">
              <ProgressBar
                current={episodesWatched}
                total={anime.episodes}
                status={tracking.library_entry.status ?? 'watching'}
                showText={true}
              />
            </div>
          {/if}

          <!-- Tracking Bar (Status, Follow, Score, List, + Movie Watch Button) -->
          <div class="relative z-30 p-4 rounded-2xl bg-neutral-950/80 border border-neutral-800 flex flex-wrap items-center gap-4">
            <StatusPicker
              mediaId={anime.media_id}
              status={tracking?.library_entry?.status ?? null}
              {isUnreleased}
              on:change={() => anime && loadTracking(anime.media_id)}
            />
            <FollowToggle
              mediaId={anime.media_id}
              isFollowed={tracking?.library_entry?.is_followed ?? false}
              on:change={() => anime && loadTracking(anime.media_id)}
            />
            {#if !isUnreleased}
              <RatingInput
                mediaId={anime.media_id}
                rating={tracking?.title_rating ?? null}
                label="Score"
                on:change={() => anime && loadTracking(anime.media_id)}
              />
            {/if}
            <ListPicker
              mediaId={anime.media_id}
              listIds={tracking?.list_ids ?? []}
              isFavourite={tracking?.is_favourite ?? false}
              on:change={() => anime && loadTracking(anime.media_id)}
            />
            {#if !isUnreleased}
              {#if isMovieOrSingleStandalone}
                <button
                  type="button"
                  disabled={loggingWatch}
                  on:click={logStandaloneAnimeWatch}
                  class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 {movieWatchCount > 0
                    ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200 border border-neutral-700'
                    : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
                >
                  {loggingWatch
                    ? '...'
                    : movieWatchCount > 0
                      ? `+ Rewatch (${movieWatchCount}×)`
                      : 'Mark Watched'}
                </button>
                {#if movieWatchCount > 0}
                  <button
                    type="button"
                    disabled={unwatchingAnime}
                    on:click={unwatchWholeAnime}
                    class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 bg-rose-950/40 hover:bg-rose-900/60 text-rose-300 border border-rose-800/60"
                    title="Remove all watches for this movie"
                  >
                    {unwatchingAnime ? '...' : 'Unwatch'}
                  </button>
                {/if}
              {:else}
                <button
                  type="button"
                  disabled={markingAnime}
                  on:click={markWholeAnimeWatched}
                  class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 {episodesWatched > 0 && anime.episodes != null && episodesWatched >= anime.episodes
                    ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200 border border-neutral-700'
                    : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
                >
                  {markingAnime ? '...' : (episodesWatched > 0 && anime.episodes != null && episodesWatched >= anime.episodes) ? '+ Rewatch All' : 'Mark All Watched'}
                </button>
                {#if episodesWatched > 0}
                  <button
                    type="button"
                    disabled={unwatchingAnime}
                    on:click={unwatchWholeAnime}
                    class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 bg-rose-950/40 hover:bg-rose-900/60 text-rose-300 border border-rose-800/60"
                    title="Remove all watches for this series"
                  >
                    {unwatchingAnime ? '...' : 'Unwatch All'}
                  </button>
                {/if}
              {/if}
            {/if}
          </div>

          <!-- Community Badges: [AniList] [MAL] [IMDb] [TMDB] + Trailer & Reddit Links -->
          <div class="relative z-10 flex flex-wrap gap-3 items-center">
            <a
              href={anime.anilist_url}
              target="_blank"
              rel="noopener noreferrer"
              class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-sky-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
            >
              <Icon name="anilist" className="w-6 h-6 shrink-0" />
              <span class="font-bold text-neutral-100">
                {anime.anilist_average_score != null ? `${anime.anilist_average_score}%` : 'N/A'}
              </span>
              {#if anime.anilist_popularity != null}
                <span class="text-neutral-400 text-[11px]">({anime.anilist_popularity.toLocaleString()} pop)</span>
              {/if}
            </a>

            {#if anime.mal_url || anime.mal_score != null}
              <a
                href={anime.mal_url || '#'}
                target="_blank"
                rel="noopener noreferrer"
                class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-blue-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
              >
                <Icon name="mal" className="w-6 h-6 shrink-0" />
                <span class="font-bold text-neutral-100">
                  {anime.mal_score != null ? `★ ${anime.mal_score.toFixed(2)}` : 'N/A'}
                </span>
                {#if anime.mal_members != null}
                  <span class="text-neutral-400 text-[11px]">({anime.mal_members.toLocaleString()} members)</span>
                {/if}
              </a>
            {/if}

            {#if showMetadata?.imdb_url || showMetadata?.imdb_rating != null}
              <a
                href={showMetadata?.imdb_url || '#'}
                target="_blank"
                rel="noopener noreferrer"
                class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-amber-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
              >
                <Icon name="imdb" className="w-12 h-6 shrink-0" />
                <span class="font-bold text-neutral-100">
                  {showMetadata?.imdb_rating != null ? `★ ${showMetadata.imdb_rating.toFixed(1)}` : 'N/A'}
                </span>
                {#if showMetadata?.imdb_votes != null}
                  <span class="text-neutral-400 text-[11px]">({showMetadata.imdb_votes.toLocaleString()} votes)</span>
                {/if}
              </a>
            {/if}

            {#if showMetadata?.tmdb_url || showMetadata?.tmdb_vote_average != null}
              <a
                href={showMetadata?.tmdb_url || '#'}
                target="_blank"
                rel="noopener noreferrer"
                class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-cyan-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
              >
                <Icon name="tmdb" className="w-12 h-6 shrink-0" />
                <span class="font-bold text-neutral-100">
                  {showMetadata?.tmdb_vote_average != null ? `★ ${showMetadata.tmdb_vote_average.toFixed(1)}` : 'N/A'}
                </span>
                {#if showMetadata?.tmdb_vote_count != null}
                  <span class="text-neutral-400 text-[11px]">({showMetadata.tmdb_vote_count.toLocaleString()} votes)</span>
                {/if}
              </a>
            {/if}

            {#if anime.trailer_url || showMetadata?.trailer_url}
              <a
                href={anime.trailer_url || showMetadata?.trailer_url}
                target="_blank"
                rel="noopener noreferrer"
                class="px-3.5 py-2 rounded-xl bg-rose-600/20 hover:bg-rose-600/30 border border-rose-500/40 text-rose-200 text-xs font-semibold flex items-center gap-2 transition-colors shadow-sm"
              >
                <Icon name="play" className="w-4 h-4 text-rose-400" />
                <span>Watch Trailer</span>
              </a>
            {/if}

            <a
              href={`https://www.google.com/search?q=${encodeURIComponent(`${anime.display_title} reddit`)}`}
              target="_blank"
              rel="noopener noreferrer"
              title="Search Reddit discussions on Google"
              class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-orange-500/50 text-neutral-300 hover:text-orange-400 text-xs font-semibold flex items-center gap-2 transition-colors shadow-sm"
            >
              <Icon name="reddit" className="w-4 h-4 text-[#FF4500]" />
              <span>Reddit</span>
            </a>
          </div>

          <!-- Metadata Pills -->
          <div class="flex flex-wrap gap-2 text-xs text-neutral-300">
            {#if anime.format}
              <span class="px-3 py-1 rounded-full bg-neutral-800/80 border border-neutral-700/60 font-medium">{anime.format}</span>
            {/if}
            {#if anime.episodes != null}
              <span class="px-3 py-1 rounded-full bg-neutral-800/80 border border-neutral-700/60 font-medium">{anime.episodes} eps</span>
            {/if}
            {#if anime.duration_min != null}
              <span class="px-3 py-1 rounded-full bg-neutral-800/80 border border-neutral-700/60 font-medium">{anime.duration_min} min</span>
            {/if}
            {#if anime.season || anime.season_year}
              <span class="px-3 py-1 rounded-full bg-neutral-800/80 border border-neutral-700/60 font-medium">
                {anime.season ?? ''} {anime.season_year ?? ''}
              </span>
            {/if}
            {#if anime.source}
              <span class="px-3 py-1 rounded-full bg-neutral-800/80 border border-neutral-700/60 font-medium">Source: {anime.source}</span>
            {/if}
          </div>

          <!-- Genres & Studios -->
          {#if anime.genres && anime.genres.length > 0}
            <div class="flex flex-wrap gap-1.5">
              {#each anime.genres as g}
                <span class="px-2.5 py-0.5 rounded-full bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 text-xs font-medium">
                  {g}
                </span>
              {/each}
            </div>
          {/if}

          {#if anime.studios && anime.studios.length > 0}
            <p class="text-xs text-neutral-400">
              <span class="font-semibold text-neutral-300">Studios:</span> {anime.studios.join(', ')}
            </p>
          {/if}

          {#if anime.synopsis}
            <div class="text-sm text-neutral-300 leading-relaxed pt-1 max-w-4xl space-y-2">
              {@html anime.synopsis}
            </div>
          {/if}
        </div>
      </div>
    </div>

    <!-- Season-First Navigation Hierarchy & Deduplicated Related Strip -->
    <AnimeSeasonComparison
      {anilistId}
      focalTitle={anime.display_title}
      focalFormat={anime.format ?? null}
      focalCoverImage={anime.cover_image ?? null}
      focalEpisodes={anime.episodes ?? null}
      focalMalScore={anime.mal_score ?? null}
      focalAnilistScore={anime.anilist_average_score ?? null}
      focalEpisodesWatched={episodesWatched}
      focalLibraryStatus={tracking?.library_entry?.status ?? null}
      bind:showMetadata
      bind:isStandaloneMovie
    />

    <!-- Personal Notes Editor -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800">
      <NotesEditor
        mediaId={anime.media_id}
        notes={tracking?.library_entry?.notes ?? null}
        on:saved={() => anime && loadTracking(anime.media_id)}
      />
    </div>

    <!-- Tags Subsection -->
    {#if anime.tags && anime.tags.length > 0}
      <div class="p-6 rounded-3xl bg-neutral-900 border border-neutral-800 space-y-3">
        <h2 class="text-sm font-semibold uppercase tracking-wider text-neutral-400">Tags</h2>
        <div class="flex flex-wrap gap-2">
          {#each anime.tags as tag}
            <span class="px-2.5 py-1 rounded-lg bg-neutral-950 border border-neutral-800 text-xs text-neutral-300">
              {tag.tag}
              {#if tag.rank}
                <span class="text-indigo-400 text-[10px] ml-1">{tag.rank}%</span>
              {/if}
            </span>
          {/each}
        </div>
      </div>
    {/if}

    <!-- More Like This Section -->
    {#if anime.similar && anime.similar.length > 0}
      <div class="space-y-4">
        <div class="flex items-center justify-between">
          <h2 class="text-lg font-semibold text-neutral-100">More Like This</h2>
          <span class="text-xs text-neutral-400 font-mono">{anime.similar.length} anime</span>
        </div>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each anime.similar as item (item.anilist_id)}
            <MediaCard
              kind="anime"
              mediaId={item.media_id}
              anilistId={item.anilist_id}
              title={item.display_title}
              releaseYear={item.season_year ?? null}
              posterPath={item.cover_image ?? null}
              malScore={item.mal_score ?? null}
              anilistScore={item.anilist_average_score ?? null}
              status={item.library_status ?? null}
              isAdult={item.is_adult ?? false}
              airingStatus={item.status ?? null}
            />
          {/each}
        </div>
      </div>
    {/if}
  </article>
{/if}
