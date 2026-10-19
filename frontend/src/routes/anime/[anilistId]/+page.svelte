<script lang="ts">
  import { page } from '$app/stores';
  import {
    api,
    type AnimeDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import StatusPicker from '$lib/components/tracking/StatusPicker.svelte';
  import FollowToggle from '$lib/components/tracking/FollowToggle.svelte';
  import FavouriteButton from '$lib/components/tracking/FavouriteButton.svelte';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import NotesEditor from '$lib/components/tracking/NotesEditor.svelte';
  import EpisodeGrid from '$lib/components/tracking/EpisodeGrid.svelte';
  import ListPicker from '$lib/components/tracking/ListPicker.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import AnimeSeasonComparison from '$lib/components/tracking/AnimeSeasonComparison.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  let anime: AnimeDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let error: string | null = null;

  $: anilistId = Number($page.params.anilistId);
  $: if (anilistId) {
    loadDetail(anilistId);
  }

  $: watchedCounts = (tracking?.watched_counts ?? []).reduce<Record<number, number>>((acc, c) => {
    if (c.episode_number != null) {
      acc[c.episode_number] = c.count;
    }
    return acc;
  }, {});

  $: maxWatchedEp = Object.keys(watchedCounts).reduce(
    (max, k) => Math.max(max, Number(k)),
    0
  );
  $: nextEpNumber = tracking?.library_entry?.next_episode?.episode_number ?? maxWatchedEp + 1;
  $: effectiveTotalEpisodes = anime?.episodes ?? Math.max(maxWatchedEp + 1, nextEpNumber, 12);
  $: episodesWatched = tracking?.library_entry?.episodes_watched ?? Object.values(watchedCounts).filter(c => c > 0).length;

  $: epRatings = (tracking?.episode_ratings ?? []).reduce<Record<number, number>>((acc, r) => {
    if (r.episode_number != null) {
      acc[r.episode_number] = r.rating;
    }
    return acc;
  }, {});

  async function loadDetail(id: number) {
    loading = true;
    error = null;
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
    <!-- Hero Header with Wide Landscape Banner -->
    <div class="relative rounded-3xl overflow-hidden border border-neutral-800/80 bg-neutral-900 shadow-2xl">
      {#if anime.banner_image}
        <div class="absolute inset-0 z-0">
          <img
            src={anime.banner_image}
            alt=""
            class="w-full h-full object-cover opacity-25 filter blur-xs scale-105"
          />
          <div class="absolute inset-0 bg-gradient-to-t from-neutral-900 via-neutral-900/80 to-neutral-900/40"></div>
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

          <!-- Overall Series Progress Bar -->
          {#if tracking?.library_entry && anime.episodes}
            <div class="max-w-md p-3.5 rounded-2xl bg-neutral-950/70 border border-neutral-800/80 backdrop-blur-md">
              <ProgressBar
                current={episodesWatched}
                total={anime.episodes}
                status={tracking.library_entry.status ?? 'watching'}
                showText={true}
              />
            </div>
          {/if}

          <!-- Tracking Bar (Status, Follow, Favourite, Score) -->
          <div class="p-4 rounded-2xl bg-neutral-950/80 backdrop-blur-md border border-neutral-800 flex flex-wrap items-center gap-4">
            <StatusPicker
              mediaId={anime.media_id}
              status={tracking?.library_entry?.status ?? null}
              on:change={() => anime && loadTracking(anime.media_id)}
            />
            <FollowToggle
              mediaId={anime.media_id}
              isFollowed={tracking?.library_entry?.is_followed ?? false}
              on:change={() => anime && loadTracking(anime.media_id)}
            />
            <FavouriteButton
              mediaId={anime.media_id}
              isFavourite={tracking?.is_favourite ?? false}
              on:change={() => anime && loadTracking(anime.media_id)}
            />
            <RatingInput
              mediaId={anime.media_id}
              rating={tracking?.title_rating ?? null}
              label="Score"
              on:change={() => anime && loadTracking(anime.media_id)}
            />
            <ListPicker
              mediaId={anime.media_id}
              listIds={tracking?.list_ids ?? []}
              on:change={() => anime && loadTracking(anime.media_id)}
            />
          </div>

          <!-- Official Community Ratings (AniList & MAL brand badges) -->
          <div class="flex flex-wrap gap-3 items-center">
            <a
              href={anime.anilist_url}
              target="_blank"
              rel="noopener noreferrer"
              class="px-3.5 py-2 rounded-xl bg-neutral-950/80 backdrop-blur-md border border-neutral-800 hover:border-sky-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
            >
              <Icon name="anilist" className="w-5 h-5" />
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
                class="px-3.5 py-2 rounded-xl bg-neutral-950/80 backdrop-blur-md border border-neutral-800 hover:border-blue-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
              >
                <Icon name="mal" className="w-8 h-4" />
                <span class="font-bold text-neutral-100">
                  {anime.mal_score != null ? `★ ${anime.mal_score.toFixed(2)}` : 'N/A'}
                </span>
                {#if anime.mal_members != null}
                  <span class="text-neutral-400 text-[11px]">({anime.mal_members.toLocaleString()} members)</span>
                {/if}
              </a>
            {/if}

            {#if anime.anilist_average_score != null && anime.mal_score != null}
              {@const avgScore = ((anime.anilist_average_score / 10 + anime.mal_score) / 2).toFixed(2)}
              <div class="px-3.5 py-2 rounded-xl bg-neutral-950/80 backdrop-blur-md border border-neutral-800/80 text-xs flex items-center gap-2">
                <span class="text-neutral-400 font-medium">Avg:</span>
                <span class="text-amber-400 font-bold">★ {avgScore}</span>
                <span class="text-neutral-500 text-[11px]">/ 10</span>
              </div>
            {/if}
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

    <!-- AniBridge Season & Cour Comparison -->
    <AnimeSeasonComparison
      {anilistId}
      focalMediaId={anime.media_id}
      {watchedCounts}
      episodeRatings={epRatings}
      on:updated={() => anime && loadTracking(anime.media_id)}
    />

    <!-- Episode Tracking Grid -->
    <div class="p-6 rounded-3xl bg-neutral-900 border border-neutral-800 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h2 class="text-lg font-semibold text-neutral-100">Episodes</h2>
        <span class="text-xs text-neutral-400">
          Click an episode number to mark watched; click again for rewatch.
        </span>
      </div>
      <EpisodeGrid
        mediaId={anime.media_id}
        totalEpisodes={effectiveTotalEpisodes}
        watchedCounts={watchedCounts}
        episodeRatings={epRatings}
        on:updated={() => anime && loadTracking(anime.media_id)}
      />
    </div>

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

    <!-- Related Anime Links -->
    {#if anime.relations && anime.relations.length > 0}
      <div class="space-y-4">
        <h2 class="text-lg font-semibold text-neutral-100">Related Anime</h2>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-3">
          {#each anime.relations as rel}
            <a
              href="/anime/{rel.anilist_id}"
              class="p-3 rounded-2xl bg-neutral-900 border border-neutral-800 hover:border-neutral-700 hover:-translate-y-1 transition-all duration-200 flex flex-col gap-2 shadow-md group"
            >
              <div class="aspect-[2/3] rounded-xl bg-neutral-950 overflow-hidden relative">
                {#if rel.cover_image}
                  <img
                    src={rel.cover_image}
                    alt={rel.display_title}
                    class="w-full h-full object-cover group-hover:scale-105 transition-transform"
                  />
                {:else}
                  <div class="w-full h-full flex items-center justify-center text-xs text-neutral-600">
                    No Cover
                  </div>
                {/if}
                <span class="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded bg-neutral-900/90 border border-neutral-700/80 text-[10px] font-bold text-neutral-300">
                  {rel.relation_type}
                </span>
              </div>
              <div>
                <p class="text-xs font-semibold text-neutral-200 line-clamp-1 group-hover:text-indigo-400">
                  {rel.display_title}
                </p>
                {#if rel.format}
                  <p class="text-[10px] text-neutral-500 mt-0.5">{rel.format}</p>
                {/if}
              </div>
            </a>
          {/each}
        </div>
      </div>
    {/if}
  </article>
{/if}
