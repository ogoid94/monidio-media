<script lang="ts">
  import { page } from '$app/stores';
  import {
    api,
    type AnimeDetailResponse,
    type AnimeTmdbComparisonResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import { tilt } from '$lib/actions/tilt';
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

  $: effectiveTrailerUrl = anime?.trailer_url || showMetadata?.trailer_url || null;
</script>

<svelte:head>
  <title>{anime ? `${anime.display_title} — Monidio Media` : 'Anime — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <a
    href="/anime"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-slate-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back to Anime
  </a>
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
    <div class="glass-card relative z-20 overflow-visible p-6 md:p-7">
      {#if anime.banner_image}
        <div class="absolute inset-0 rounded-[20px] overflow-hidden pointer-events-none z-0">
          <img
            src={anime.banner_image}
            alt=""
            class="absolute right-0 top-0 w-full md:w-[72%] h-full object-cover object-center opacity-45"
          />
          <div
            class="absolute inset-0"
            style="background: linear-gradient(90deg, #0b0e18 0%, #0b0e18 26%, rgba(11, 14, 24, 0.72) 58%, rgba(11, 14, 24, 0.25) 100%);"
          ></div>
          <div
            class="absolute inset-0"
            style="background: linear-gradient(0deg, #0b0e18 0%, rgba(11, 14, 24, 0.45) 40%, transparent 100%);"
          ></div>
        </div>
      {/if}

      <div class="relative z-10 flex flex-col md:flex-row gap-7">
        <!-- Interactive 3D Tilt Poster (2:3, no overlay buttons) -->
        <div
          use:tilt
          class="w-48 md:w-[230px] aspect-[2/3] rounded-[16px] overflow-hidden border border-white/15 shadow-2xl shrink-0 relative self-center md:self-start bg-[#080a12]"
        >
          {#if anime.cover_image}
            <img
              src={anime.cover_image}
              alt={anime.display_title}
              class="w-full h-full object-cover select-none"
            />
          {:else}
            <div class="w-full h-full flex items-center justify-center text-xs text-slate-500">
              No Cover
            </div>
          {/if}
        </div>

        <div class="flex-1 min-w-0 space-y-5">
          <div>
            <div class="flex flex-wrap items-center gap-2.5">
              <h1 class="text-3xl md:text-4xl font-extrabold text-white tracking-tight">
                {anime.display_title}
              </h1>
              {#if anime.is_adult}
                <span class="px-2 py-0.5 rounded-[6px] bg-rose-600/80 border border-white/20 text-xs font-bold text-white shadow-sm">
                  18+
                </span>
              {/if}
              {#if anime.status}
                <span class="meta-chip">{anime.status}</span>
              {/if}
            </div>
            {#if anime.title_romaji && anime.title_romaji !== anime.display_title}
              <p class="text-sm text-slate-400 mt-1">{anime.title_romaji}</p>
            {/if}
            {#if anime.title_english && anime.title_english !== anime.display_title}
              <p class="text-xs text-slate-500">{anime.title_english}</p>
            {/if}
          </div>

          <!-- Overall Entry Progress Bar (for multi-episode TV/OVA entries, hidden for standalone movies) -->
          {#if !isMovieOrSingleStandalone && tracking?.library_entry && anime.episodes}
            <div class="max-w-md glass-inset p-3.5">
              <ProgressBar
                current={episodesWatched}
                total={anime.episodes}
                status={tracking.library_entry.status ?? 'watching'}
                showText={true}
              />
            </div>
          {/if}

          <!-- Inset Tracker Control Bar -->
          <div class="relative z-30 p-2.5 glass-inset flex flex-wrap items-center gap-2.5">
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
              <div class="flex items-center gap-2 sm:ml-auto">
                {#if isMovieOrSingleStandalone}
                  <button
                    type="button"
                    disabled={loggingWatch}
                    on:click={logStandaloneAnimeWatch}
                    class={movieWatchCount > 0 ? 'glass-control' : 'btn-primary-action'}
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
                    disabled={markingAnime}
                    on:click={markWholeAnimeWatched}
                    class={episodesWatched > 0 && anime.episodes != null && episodesWatched >= anime.episodes
                      ? 'glass-control'
                      : 'btn-primary-action'}
                  >
                    {markingAnime
                      ? '...'
                      : episodesWatched > 0 && anime.episodes != null && episodesWatched >= anime.episodes
                        ? '+ Rewatch All'
                        : 'Mark All Watched'}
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

          <!-- Community Ratings Consensus Row (Clean: only official rating badges) -->
          <div class="relative z-10 flex flex-wrap gap-2.5 items-center">
            <a
              href={anime.anilist_url}
              target="_blank"
              rel="noopener noreferrer"
              class="glass-control hover:!border-sky-400/50"
            >
              <Icon name="anilist" className="w-5 h-5 shrink-0" />
              <span class="font-mono font-bold text-white">
                {anime.anilist_average_score != null ? `${anime.anilist_average_score}%` : 'N/A'}
              </span>
              {#if anime.anilist_popularity != null}
                <span class="font-mono text-slate-400 text-[11px]">({anime.anilist_popularity.toLocaleString()})</span>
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
                <span class="font-mono font-bold text-white">
                  {anime.mal_score != null ? `★ ${anime.mal_score.toFixed(2)}` : 'N/A'}
                </span>
                {#if anime.mal_members != null}
                  <span class="font-mono text-slate-400 text-[11px]">({anime.mal_members.toLocaleString()})</span>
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
                <span class="font-mono font-bold text-white">
                  {showMetadata?.imdb_rating != null ? `★ ${showMetadata.imdb_rating.toFixed(1)}` : 'N/A'}
                </span>
                {#if showMetadata?.imdb_votes != null}
                  <span class="font-mono text-slate-400 text-[11px]">({showMetadata.imdb_votes.toLocaleString()})</span>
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
                <span class="font-mono font-bold text-white">
                  {showMetadata?.tmdb_vote_average != null ? `★ ${showMetadata.tmdb_vote_average.toFixed(1)}` : 'N/A'}
                </span>
                {#if showMetadata?.tmdb_vote_count != null}
                  <span class="font-mono text-slate-400 text-[11px]">({showMetadata.tmdb_vote_count.toLocaleString()})</span>
                {/if}
              </a>
            {/if}
          </div>

          <!-- Genres -->
          {#if anime.genres && anime.genres.length > 0}
            <div class="flex flex-wrap gap-1.5">
              {#each anime.genres as g (g)}
                <span class="meta-chip">{g}</span>
              {/each}
            </div>
          {/if}

          {#if anime.synopsis}
            <p class="text-sm text-slate-300 leading-relaxed pt-1 max-w-4xl whitespace-pre-line">
              {anime.synopsis}
            </p>
          {/if}
        </div>
      </div>
    </div>

    <!-- Tightened, Top-Aligned 3-Column Bento Metadata Row -->
    <div class="grid grid-cols-1 md:grid-cols-3 gap-5 items-stretch">
      <!-- Card 1: Format & Broadcast -->
      <div class="glass-card p-6 flex flex-col justify-start">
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
              <span class="font-mono font-semibold text-slate-200">{anime.episodes}</span>
            </div>
          {/if}
          {#if anime.duration_min != null}
            <div class="flex items-center justify-between text-xs py-1">
              <span class="text-slate-400">Runtime</span>
              <span class="font-mono font-semibold text-slate-200">{anime.duration_min} min</span>
            </div>
          {/if}
          {#if anime.season || anime.season_year}
            <div class="flex items-center justify-between text-xs py-1">
              <span class="text-slate-400">Season</span>
              <span class="font-mono font-semibold text-slate-200">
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
      </div>

      <!-- Card 2: Production -->
      <div class="glass-card p-6 flex flex-col justify-start">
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
      </div>

      <!-- Card 3: Audio & Languages + Watch & Discuss -->
      <div class="glass-card p-6 flex flex-col justify-start">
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
                <span class="text-indigo-300 font-mono text-[10px]">{tag.rank}%</span>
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
          <h2 class="text-lg font-semibold text-white">More Like This</h2>
          <span class="text-xs text-slate-400 font-mono">{anime.similar.length} anime</span>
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
