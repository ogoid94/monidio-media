<script lang="ts">
  import { todayIso } from '$lib/utils/dates';
  import { page } from '$app/stores';
  import {
    api,
    type AnimeDetailResponse,
    type AnimeTmdbComparisonResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import ExternalRatingsRow from '$lib/components/tracking/ExternalRatingsRow.svelte';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import NotesEditor from '$lib/components/tracking/NotesEditor.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import AnimeSeasonComparison from '$lib/components/tracking/AnimeSeasonComparison.svelte';
  import CommunityRating from '$lib/components/tracking/CommunityRating.svelte';
  import TrackingBar from '$lib/components/tracking/TrackingBar.svelte';
  import MediaDetailHero from '$lib/components/tracking/MediaDetailHero.svelte';
  import MediaBentoMeta from '$lib/components/tracking/MediaBentoMeta.svelte';
  import SimilarMediaGrid from '$lib/components/tracking/SimilarMediaGrid.svelte';
  import WhereToWatch from '$lib/components/tracking/WhereToWatch.svelte';
  import LoadingCard from '$lib/components/ui/LoadingCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import BackLink from '$lib/components/ui/BackLink.svelte';
  import { airedAnimeEpisodes, titleCase } from '$lib/utils/media';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';

  let anime: AnimeDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let showMetadata: AnimeTmdbComparisonResponse['show_metadata'] = null;
  let isStandaloneMovie = false;
  let rootAnimePart: { anilist_id: number; display_title: string } | null = null;
  let seasonComparisonRef: AnimeSeasonComparison | null = null;
  let loading = true;
  let error: string | null = null;

  const todayStr = todayIso();
  $: currentYear = new Date().getFullYear();
  $: isUnreleased =
    (anime?.status === 'NOT_YET_RELEASED' && !airedEpisodeCount) ||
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

  $: airedEpisodeCount = anime ? airedAnimeEpisodes(anime) : null;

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
    tracking = null;
    showMetadata = null;
    isStandaloneMovie = false;
    rootAnimePart = null;
    const { data, error: apiErr } = await api.GET('/api/v1/anime/{anilist_id}', {
      params: { path: { anilist_id: id } }
    });
    if (id !== anilistId) return; // another anime was opened meanwhile
    if (apiErr || !data) {
      error = 'Anime entry not found.';
      anime = null;
    } else {
      anime = data;
      await loadTracking(anime.media_id);
      if (id !== anilistId) return;
    }
    loading = false;
  }

  async function loadTracking(mediaId: string) {
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: mediaId } }
    });
    if (data && data.media_id === anime?.media_id) {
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
</script>

<svelte:head>
  <title>{anime ? `${anime.display_title} - Monidio Media` : 'Anime - Monidio Media'}</title>
</svelte:head>

<div class="mb-4 flex flex-wrap items-center gap-3">
  {#if rootAnimePart && rootAnimePart.anilist_id !== anime?.anilist_id}
    <div class="back-pill !gap-2 flex-wrap">
      <a
        href="/anime"
        class="inline-flex items-center gap-1 hover:text-white transition-colors"
      >
        <Icon name="chevron-left" className="w-3.5 h-3.5" />
        <span>Anime</span>
      </a>
      <span class="text-slate-500">/</span>
      <a
        href="/anime/{rootAnimePart.anilist_id}"
        class="font-semibold text-accent-300 hover:text-accent-200 transition-colors"
      >
        {rootAnimePart.display_title}
      </a>
    </div>
  {:else}
    <BackLink fallback="/anime" />
  {/if}
</div>

{#if loading}
  <LoadingCard message="Loading anime details..." />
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
      status={titleCase(anime.status)}
      isAdult={anime.is_adult ?? false}
      subtitle={anime.title_romaji && anime.title_romaji !== anime.display_title ? anime.title_romaji : null}
      overview={anime.synopsis}
      genres={anime.genres ?? []}
    >
      <svelte:fragment slot="breadcrumb">
        {#if rootAnimePart && rootAnimePart.anilist_id !== anime.anilist_id}
          <a
            href="/anime/{rootAnimePart.anilist_id}"
            class="bento-label !text-accent-300 hover:!text-accent-200 transition-colors"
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
      <TrackingBar
        slot="actions"
        mediaId={anime.media_id}
        anilistId={anime.anilist_id}
        {tracking}
        {isUnreleased}
        kind="anime"
        canFollow
        single={isMovieOrSingleStandalone}
        singleEpisode={anime.episodes === 1 ? 1 : null}
        watchCount={isMovieOrSingleStandalone ? movieWatchCount : episodesWatched}
        finished={isAllCompleted}
        markLabel={isStillAiring ? 'Mark Aired Watched' : 'Mark All Watched'}
        canMark={isMovieOrSingleStandalone || (Boolean(airedEpisodeCount) && !isAllAiredWatched)}
        on:change={() => anime && loadTracking(anime.media_id)}
      />

      <!-- Community Ratings Consensus + User Score Row -->
      <svelte:fragment slot="ratings">
        <div class="relative z-20 score-row">
          {#if !isUnreleased}
            <RatingInput
              mediaId={anime.media_id}
              rating={tracking?.title_rating ?? null}
              label="Your Score"
              on:change={() => anime && loadTracking(anime.media_id)}
            />
          {/if}

          <CommunityRating
            provider="anilist"
            url={anime.anilist_url}
            score={anime.anilist_average_score}
            votes={anime.anilist_popularity}
          />
          <CommunityRating
            provider="mal"
            url={anime.mal_url}
            score={anime.mal_score}
            votes={anime.mal_members}
          />
          <CommunityRating
            provider="imdb"
            url={showMetadata?.imdb_url}
            score={showMetadata?.imdb_rating}
            votes={showMetadata?.imdb_votes}
          />
          <CommunityRating
            provider="tmdb"
            url={showMetadata?.tmdb_url}
            score={showMetadata?.tmdb_vote_average}
            votes={showMetadata?.tmdb_vote_count}
          />

          {#if showMetadata?.external_ratings?.length}
            <span
              class="col-span-2 max-sm:pt-1.5 text-[11px] font-semibold text-slate-400"
              title="These ratings cover the whole show, not just this season"
            >
              Whole show
            </span>
            <ExternalRatingsRow ratings={showMetadata.external_ratings} />
          {/if}
        </div>
      </svelte:fragment>
    </MediaDetailHero>

    {#if showMetadata}
      <WhereToWatch kind="tv" tmdbId={showMetadata.tmdb_id} wholeShow />
    {/if}

    <!-- 3-Column Bento Metadata Row -->
    <MediaBentoMeta
      title={anime.display_title}
      trailerUrl={showMetadata?.trailer_url}
      languages={[
        anime.country_of_origin ? `Origin: ${anime.country_of_origin}` : '',
        anime.title_native ?? ''
      ].filter(Boolean)}
      factsTitle="Format & Broadcast"
      facts={[
        { label: 'Format', value: anime.format?.replace('_', ' ') },
        { label: 'Status', value: titleCase(anime.status) },
        { label: 'Episodes', value: anime.episodes },
        { label: 'Runtime', value: anime.duration_min != null ? `${anime.duration_min} min` : null },
        {
          label: 'Season',
          value: [titleCase(anime.season), anime.season_year].filter(Boolean).join(' ')
        },
        { label: 'Source', value: titleCase(anime.source) }
      ]}
      production={[
        { label: 'Studios', items: anime.studios ?? [] },
        { label: 'Countries', items: anime.country_of_origin ? [anime.country_of_origin] : [] }
      ]}
    />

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

    <!-- Personal Notes Editor -->
    <div class="glass-card flat-section p-6">
      <NotesEditor
        mediaId={anime.media_id}
        notes={tracking?.library_entry?.notes ?? null}
        on:saved={() => anime && loadTracking(anime.media_id)}
      />
    </div>

    <!-- Tags Subsection -->
    {#if anime.tags && anime.tags.length > 0}
      <div class="glass-card flat-section p-6 space-y-3.5">
        <h2 class="bento-label">Tags</h2>
        <div class="flex flex-wrap gap-2">
          {#each anime.tags as tag (tag.tag)}
            <span class="meta-chip">
              <span>{tag.tag}</span>
              {#if tag.rank}
                <span class="text-accent-300 text-[10px]">{tag.rank}%</span>
              {/if}
            </span>
          {/each}
        </div>
      </div>
    {/if}

    <!-- More Like This Section -->
    <SimilarMediaGrid items={anime.similar ?? []} kind="anime" />
  </article>
{/if}
