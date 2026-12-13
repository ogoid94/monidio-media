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
  import MediaDetailHero from '$lib/components/tracking/MediaDetailHero.svelte';
  import MediaBentoMeta from '$lib/components/tracking/MediaBentoMeta.svelte';
  import SimilarMediaGrid from '$lib/components/tracking/SimilarMediaGrid.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';

  let anime: AnimeDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let showMetadata: AnimeTmdbComparisonResponse['show_metadata'] = null;
  let isStandaloneMovie = false;
  let rootAnimePart: { anilist_id: number; display_title: string } | null = null;
  let seasonComparisonRef: AnimeSeasonComparison | null = null;
  let loading = true;
  let error: string | null = null;
  let loggingWatch = false;
  let markingAnime = false;
  let unwatchingAnime = false;
  type AnimeTab = 'details' | 'similar';
  let activeTab: AnimeTab = 'details';

  $: todayStr = new Date().toISOString().slice(0, 10);
  $: currentYear = new Date().getFullYear();
  $: isUnreleased =
    anime?.status === 'NOT_YET_RELEASED' ||
    Boolean(anime?.start_date && anime.start_date.length >= 10 && anime.start_date.slice(0, 10) > todayStr) ||
    Boolean(anime?.start_date && anime.start_date.length === 7 && anime.start_date > todayStr.slice(0, 7)) ||
    Boolean(anime?.start_date && anime.start_date.length === 4 && Number(anime.start_date) > currentYear) ||
    Boolean(!anime?.start_date && anime?.season_year != null && anime.season_year > currentYear);

  $: isStillAiring =
    !isUnreleased &&
    (anime?.status === 'RELEASING' ||
      anime?.status === 'HIATUS' ||
      anime?.next_airing_episode != null ||
      Boolean(anime?.end_date && anime.end_date.length >= 10 && anime.end_date.slice(0, 10) > todayStr));

  $: airedEpisodeCount =
    anime?.status === 'RELEASING' && anime?.next_airing_episode != null
      ? Math.max(0, anime.next_airing_episode - 1)
      : (anime?.episodes ?? null);

  $: anilistId = Number($page.params.anilistId);
  $: if (anilistId) {
    activeTab = 'details';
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

  $: isAllCompleted =
    !isStillAiring &&
    episodesWatched > 0 &&
    anime?.episodes != null &&
    episodesWatched >= anime.episodes;

  $: isAllAiredWatched =
    isStillAiring &&
    airedEpisodeCount != null &&
    airedEpisodeCount > 0 &&
    episodesWatched >= airedEpisodeCount;

  async function loadDetail(id: number) {
    loading = true;
    error = null;
    showMetadata = null;
    isStandaloneMovie = false;
    rootAnimePart = null;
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
      if (anime) {
        syncMediaStatusInDiscoverState({
          mediaId: anime.media_id,
          anilistId: anime.anilist_id,
          status: data.library_entry?.status ?? null
        });
      }
      await seasonComparisonRef?.refresh();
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
    } finally {
      loggingWatch = false;
    }
  }

  async function markWholeAnimeWatched() {
    if (!anime) return;
    markingAnime = true;
    try {
      await api.POST('/api/v1/watch-events/pass', {
        body: { media_id: anime.media_id }
      });
      await loadTracking(anime.media_id);
    } finally {
      markingAnime = false;
    }
  }

  async function unwatchWholeAnime() {
    if (!anime) return;
    unwatchingAnime = true;
    try {
      await api.POST('/api/v1/watch-events/unwatch', {
        body: { media_id: anime.media_id }
      });
      await loadTracking(anime.media_id);
    } finally {
      unwatchingAnime = false;
    }
  }

  $: effectiveTrailerUrl = showMetadata?.trailer_url || null;
</script>

<svelte:head>
  <title>{anime ? `${anime.display_title} — Monidio Media` : 'Anime — Monidio Media'}</title>
</svelte:head>

<div class="mb-4 flex flex-wrap items-center gap-4">
  <a
    href="/anime"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-slate-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back to Anime
  </a>
  {#if rootAnimePart && rootAnimePart.anilist_id !== anime?.anilist_id}
    <a
      href="/anime/{rootAnimePart.anilist_id}"
      class="inline-flex items-center gap-1.5 text-xs font-semibold text-indigo-300 hover:text-indigo-200 transition-colors"
    >
      <Icon name="chevron-left" className="w-4 h-4" />
      Main Series: {rootAnimePart.display_title}
    </a>
  {/if}
</div>

{#if loading}
  <div class="glass-card p-8 text-center text-sm text-slate-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-400 border-t-transparent rounded-full animate-spin"></div>
    <span>Loading anime details...</span>
  </div>
{:else if error || !anime}
  <div class="glass-card p-8 border-rose-400/30 text-center text-sm text-rose-300">
    {error ?? 'Not found'}
  </div>
{:else}
  <article class="space-y-7">
    <!-- Hero Card -->
    <MediaDetailHero
      title={anime.display_title}
      posterPath={anime.cover_image}
      backdropPath={anime.banner_image}
      status={anime.status}
      isAdult={anime.is_adult ?? false}
      subtitle={anime.title_romaji && anime.title_romaji !== anime.display_title ? anime.title_romaji : null}
      overview={anime.synopsis}
      genres={anime.genres ?? []}
    >
      <svelte:fragment slot="breadcrumb">
        {#if rootAnimePart && rootAnimePart.anilist_id !== anime.anilist_id}
          <a
            href="/anime/{rootAnimePart.anilist_id}"
            class="bento-label !text-indigo-300 hover:!text-indigo-200 transition-colors"
          >
            ← Main Series: {rootAnimePart.display_title}
          </a>
        {/if}
      </svelte:fragment>

      <svelte:fragment slot="meta-top">
        {#if anime.title_english && anime.title_english !== anime.display_title}
          <p class="text-xs text-slate-500 mt-0.5">{anime.title_english}</p>
        {/if}
      </svelte:fragment>

      <!-- Overall Entry Progress Bar -->
      <svelte:fragment slot="progress">
        {#if !isMovieOrSingleStandalone && tracking?.library_entry && (anime.episodes || airedEpisodeCount)}
          <div class="max-w-md glass-inset p-3.5">
            <ProgressBar
              current={episodesWatched}
              total={anime.episodes ?? airedEpisodeCount}
              status={tracking.library_entry.status ?? 'watching'}
              showText={true}
            />
          </div>
        {/if}
      </svelte:fragment>

      <!-- Inset Tracker Control Bar -->
      <div slot="actions" class="relative z-30 p-2.5 glass-inset flex flex-wrap items-center gap-2.5">
        <StatusPicker
          mediaId={anime.media_id}
          anilistId={anime.anilist_id}
          status={tracking?.library_entry?.status ?? null}
          {isUnreleased}
          on:change={() => anime && loadTracking(anime.media_id)}
        />
        <FollowToggle
          mediaId={anime.media_id}
          isFollowed={tracking?.library_entry?.is_followed ?? false}
          on:change={() => anime && loadTracking(anime.media_id)}
        />
        <ListPicker
          mediaId={anime.media_id}
          listIds={tracking?.list_ids ?? []}
          isFavourite={tracking?.is_favourite ?? false}
          on:change={() => anime && loadTracking(anime.media_id)}
        />
        {#if !isUnreleased}
          <div class="flex items-center gap-2 w-full sm:w-auto sm:ml-auto">
            {#if isMovieOrSingleStandalone}
              <button
                type="button"
                disabled={loggingWatch}
                on:click={logStandaloneAnimeWatch}
                class="flex-1 sm:flex-initial {movieWatchCount > 0 ? 'glass-control' : 'btn-primary-action'}"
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
                  class="glass-control !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
                  title="Remove all watches for this movie"
                >
                  {unwatchingAnime ? '...' : 'Unwatch'}
                </button>
              {/if}
            {:else}
              <button
                type="button"
                disabled={markingAnime || isAllAiredWatched}
                on:click={markWholeAnimeWatched}
                class="flex-1 sm:flex-initial {isAllCompleted || isAllAiredWatched ? 'glass-control' : 'btn-primary-action'}"
              >
                {#if markingAnime}
                  ...
                {:else if isAllCompleted}
                  + Rewatch All
                {:else if isAllAiredWatched}
                  ✓ Up to Date
                {:else if isStillAiring}
                  Mark Aired Watched
                {:else}
                  Mark All Watched
                {/if}
              </button>
              {#if episodesWatched > 0}
                <button
                  type="button"
                  disabled={unwatchingAnime}
                  on:click={unwatchWholeAnime}
                  class="glass-control !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
                  title="Remove all watches for this series"
                >
                  {unwatchingAnime ? '...' : 'Unwatch All'}
                </button>
              {/if}
            {/if}
          </div>
        {/if}
      </div>

      <!-- Community Ratings Consensus + User Score Row -->
      <svelte:fragment slot="ratings">
        <div class="relative z-20 flex flex-wrap gap-2.5 items-center">
          {#if !isUnreleased}
            <RatingInput
              mediaId={anime.media_id}
              rating={tracking?.title_rating ?? null}
              label="Your Score"
              on:change={() => anime && loadTracking(anime.media_id)}
            />
          {/if}

          <a
            href={anime.anilist_url}
            target="_blank"
            rel="noopener noreferrer"
            class="glass-control hover:!border-sky-400/50"
          >
            <Icon name="anilist" className="w-5 h-5 shrink-0" />
            <span class="font-bold text-white">
              {anime.anilist_average_score != null ? `${anime.anilist_average_score}%` : 'N/A'}
            </span>
            {#if anime.anilist_popularity != null}
              <span class="text-slate-400 text-[11px]">({anime.anilist_popularity.toLocaleString()})</span>
            {/if}
          </a>

          {#if anime.mal_url || anime.mal_score != null}
            <a
              href={anime.mal_url || '#'}
              target="_blank"
              rel="noopener noreferrer"
              class="glass-control hover:!border-indigo-400/50"
            >
              <Icon name="mal" className="w-5 h-5 shrink-0" />
              <span class="font-bold text-white">
                {anime.mal_score != null ? `★ ${anime.mal_score.toFixed(2)}` : 'N/A'}
              </span>
              {#if anime.mal_members != null}
                <span class="text-slate-400 text-[11px]">({anime.mal_members.toLocaleString()})</span>
              {/if}
            </a>
          {/if}

          {#if showMetadata?.imdb_url || showMetadata?.imdb_rating != null}
            <a
              href={showMetadata?.imdb_url || '#'}
              target="_blank"
              rel="noopener noreferrer"
              class="glass-control hover:!border-amber-400/50"
            >
              <Icon name="imdb" className="w-11 h-5 shrink-0" />
              <span class="font-bold text-white">
                {showMetadata?.imdb_rating != null ? `★ ${showMetadata.imdb_rating.toFixed(1)}` : 'N/A'}
              </span>
              {#if showMetadata?.imdb_votes != null}
                <span class="text-slate-400 text-[11px]">({showMetadata.imdb_votes.toLocaleString()})</span>
              {/if}
            </a>
          {/if}

          {#if showMetadata?.tmdb_url || showMetadata?.tmdb_vote_average != null}
            <a
              href={showMetadata?.tmdb_url || '#'}
              target="_blank"
              rel="noopener noreferrer"
              class="glass-control hover:!border-cyan-400/50"
            >
              <Icon name="tmdb" className="w-11 h-5 shrink-0" />
              <span class="font-bold text-white">
                {showMetadata?.tmdb_vote_average != null ? `★ ${showMetadata.tmdb_vote_average.toFixed(1)}` : 'N/A'}
              </span>
              {#if showMetadata?.tmdb_vote_count != null}
                <span class="text-slate-400 text-[11px]">({showMetadata.tmdb_vote_count.toLocaleString()})</span>
              {/if}
            </a>
          {/if}
        </div>
      </svelte:fragment>
    </MediaDetailHero>

    <!-- Season-First Navigation Hierarchy & Deduplicated Related Strip (always visible) -->
    <AnimeSeasonComparison
      bind:this={seasonComparisonRef}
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
      bind:rootAnimePart
    />

    <!-- Editorial Underline Tabs for Secondary Details -->
    <div class="flex items-center gap-6 border-b border-white/10 pt-2 overflow-x-auto" role="tablist">
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === 'details'}
        on:click={() => (activeTab = 'details')}
        class="pb-2.5 text-sm font-semibold border-b-2 transition-colors whitespace-nowrap -mb-px {activeTab === 'details'
          ? 'border-indigo-400 text-white'
          : 'border-transparent text-slate-400 hover:text-slate-200'}"
      >
        Details & Notes
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === 'similar'}
        on:click={() => (activeTab = 'similar')}
        class="pb-2.5 text-sm font-semibold border-b-2 transition-colors whitespace-nowrap -mb-px {activeTab === 'similar'
          ? 'border-indigo-400 text-white'
          : 'border-transparent text-slate-400 hover:text-slate-200'}"
      >
        More Like This {#if anime.similar && anime.similar.length > 0}<span class="text-xs text-slate-500 ml-1">({anime.similar.length})</span>{/if}
      </button>
    </div>

    {#if activeTab === 'details'}
      <!-- 3-Column Bento Metadata Row -->
      <MediaBentoMeta
        title={anime.display_title}
        trailerUrl={effectiveTrailerUrl}
        originCountry={anime.country_of_origin}
      >
        <!-- Card 1: Format & Broadcast -->
        <svelte:fragment slot="card-1">
          <h2 class="bento-label mb-3.5">Format & Broadcast</h2>
          <div class="space-y-1.5">
            {#if anime.format}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Format</span>
                <span class="font-semibold text-slate-200">{anime.format}</span>
              </div>
            {/if}
            {#if anime.status}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Status</span>
                <span class="font-semibold text-slate-200">{anime.status}</span>
              </div>
            {/if}
            {#if anime.episodes != null}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Episodes</span>
                <span class="font-semibold text-slate-200">{anime.episodes}</span>
              </div>
            {/if}
            {#if anime.duration_min != null}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Runtime</span>
                <span class="font-semibold text-slate-200">{anime.duration_min} min</span>
              </div>
            {/if}
            {#if anime.season || anime.season_year}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Season</span>
                <span class="font-semibold text-slate-200">
                  {anime.season ?? ''} {anime.season_year ?? ''}
                </span>
              </div>
            {/if}
            {#if anime.source}
              <div class="flex items-center justify-between text-xs py-1">
                <span class="text-slate-400">Source</span>
                <span class="font-semibold text-slate-200">{anime.source}</span>
              </div>
            {/if}
          </div>
        </svelte:fragment>

        <!-- Card 2: Production -->
        <svelte:fragment slot="card-2">
          <h2 class="bento-label mb-3.5">Production</h2>
          <div class="space-y-3 text-xs">
            {#if anime.studios && anime.studios.length > 0}
              <div>
                <span class="text-slate-400 block mb-1.5">Studios</span>
                <div class="flex flex-wrap gap-1.5">
                  {#each anime.studios as studio (studio)}
                    <span class="meta-chip">{studio}</span>
                  {/each}
                </div>
              </div>
            {/if}
            {#if anime.country_of_origin}
              <div>
                <span class="text-slate-400 block mb-1.5">Countries</span>
                <div class="flex flex-wrap gap-1.5">
                  <span class="meta-chip">{anime.country_of_origin}</span>
                </div>
              </div>
            {/if}
            {#if (!anime.studios || anime.studios.length === 0) && !anime.country_of_origin}
              <p class="text-slate-500">No studio metadata reported.</p>
            {/if}
          </div>
        </svelte:fragment>

        <!-- Card 3: Audio & Languages + Watch & Discuss -->
        <svelte:fragment slot="card-3">
          <div>
            <h2 class="bento-label mb-3.5">Audio & Languages</h2>
            <div class="flex flex-wrap gap-1.5">
              {#if anime.country_of_origin}
                <span class="meta-chip">Origin: {anime.country_of_origin}</span>
              {/if}
              {#if anime.title_native}
                <span class="meta-chip">{anime.title_native}</span>
              {/if}
              {#if !anime.country_of_origin && !anime.title_native}
                <span class="meta-chip">JP</span>
              {/if}
            </div>
          </div>

          <div class="pt-4 mt-4 border-t border-white/[0.07]">
            <span class="bento-label block mb-2.5">Watch & Discuss</span>
            <div class="flex flex-wrap items-center gap-2.5">
              {#if effectiveTrailerUrl}
                <a
                  href={effectiveTrailerUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  class="glass-control hover:!border-rose-400/50"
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
                class="glass-control hover:!border-orange-400/50"
              >
                <Icon name="reddit" className="w-4 h-4 text-[#FF4500]" />
                <span>Reddit</span>
              </a>
            </div>
          </div>
        </svelte:fragment>
      </MediaBentoMeta>

      <!-- Personal Notes Editor -->
      <div class="glass-card p-6">
        <NotesEditor
          mediaId={anime.media_id}
          notes={tracking?.library_entry?.notes ?? null}
          on:saved={() => anime && loadTracking(anime.media_id)}
        />
      </div>

      <!-- Tags Subsection -->
      {#if anime.tags && anime.tags.length > 0}
        <div class="glass-card p-6 space-y-3.5">
          <h2 class="bento-label">Tags</h2>
          <div class="flex flex-wrap gap-2">
            {#each anime.tags as tag (tag.tag)}
              <span class="meta-chip">
                <span>{tag.tag}</span>
                {#if tag.rank}
                  <span class="text-indigo-300 text-[10px]">{tag.rank}%</span>
                {/if}
              </span>
            {/each}
          </div>
        </div>
      {/if}
    {:else if activeTab === 'similar'}
      {#if anime.similar && anime.similar.length > 0}
        <SimilarMediaGrid items={anime.similar} kind="anime" />
      {:else}
        <div class="glass-card p-8 text-center text-sm text-slate-400">
          No similar anime found yet.
        </div>
      {/if}
    {/if}
  </article>
{/if}
