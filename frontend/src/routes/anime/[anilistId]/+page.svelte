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
    <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7" />
    </svg>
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
    <!-- Header Card -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 flex flex-col md:flex-row gap-6">
      {#if anime.cover_image}
        <img
          src={anime.cover_image}
          alt={anime.display_title}
          class="w-44 md:w-56 rounded-xl object-cover self-center md:self-start border border-neutral-800 shadow-lg"
        />
      {/if}

      <div class="flex-1 space-y-4">
        <div>
          <div class="flex flex-wrap items-center gap-2">
            <h1 class="text-2xl md:text-3xl font-bold text-neutral-100">{anime.display_title}</h1>
            {#if anime.is_adult}
              <span class="px-2 py-0.5 rounded bg-rose-600 text-xs font-bold text-white">18+</span>
            {/if}
          </div>
          {#if anime.title_romaji && anime.title_romaji !== anime.display_title}
            <p class="text-sm text-neutral-400 mt-1">{anime.title_romaji}</p>
          {/if}
        </div>

        <!-- Tracking Bar (Status, Follow, Favourite, Score) -->
        <div class="p-4 rounded-xl bg-neutral-950 border border-neutral-800 flex flex-wrap items-center gap-4">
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

        <!-- Community Ratings (AniList & MAL scores) -->
        <div class="flex flex-wrap gap-2.5 items-center">
          <a
            href={anime.anilist_url}
            target="_blank"
            rel="noopener noreferrer"
            class="px-3.5 py-2 rounded-xl bg-neutral-950 border border-neutral-800 hover:border-sky-500/50 text-xs flex items-center gap-2 transition-colors shadow-sm"
          >
            <span class="font-bold text-sky-400">AniList</span>
            <span class="text-neutral-100 font-semibold">
              {anime.anilist_average_score != null ? `${anime.anilist_average_score}%` : 'N/A'}
            </span>
            {#if anime.anilist_popularity != null}
              <span class="text-neutral-500 text-[11px]">({anime.anilist_popularity.toLocaleString()} pop)</span>
            {/if}
          </a>

          {#if anime.mal_url || anime.mal_score != null}
            <a
              href={anime.mal_url || '#'}
              target="_blank"
              rel="noopener noreferrer"
              class="px-3.5 py-2 rounded-xl bg-neutral-950 border border-neutral-800 hover:border-blue-500/50 text-xs flex items-center gap-2 transition-colors shadow-sm"
            >
              <span class="font-bold text-blue-400">MyAnimeList</span>
              <span class="text-neutral-100 font-semibold">
                {anime.mal_score != null ? `★ ${anime.mal_score.toFixed(2)}` : 'N/A'}
              </span>
              {#if anime.mal_members != null}
                <span class="text-neutral-500 text-[11px]">({anime.mal_members.toLocaleString()} members)</span>
              {/if}
            </a>
          {/if}

          {#if anime.anilist_average_score != null && anime.mal_score != null}
            {@const avgScore = ((anime.anilist_average_score / 10 + anime.mal_score) / 2).toFixed(2)}
            <div class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800/80 text-xs flex items-center gap-2">
              <span class="text-neutral-400 font-medium">Avg Score:</span>
              <span class="text-amber-400 font-bold">★ {avgScore}</span>
              <span class="text-neutral-500 text-[11px]">/ 10</span>
            </div>
          {/if}
        </div>

        <!-- Metadata Pills -->
        <div class="flex flex-wrap gap-2 text-xs text-neutral-300">
          {#if anime.format}
            <span class="px-2.5 py-1 rounded bg-neutral-800">{anime.format}</span>
          {/if}
          {#if anime.status}
            <span class="px-2.5 py-1 rounded bg-neutral-800">{anime.status}</span>
          {/if}
          {#if anime.episodes != null}
            <span class="px-2.5 py-1 rounded bg-neutral-800">{anime.episodes} eps</span>
          {/if}
          {#if anime.duration_min != null}
            <span class="px-2.5 py-1 rounded bg-neutral-800">{anime.duration_min} min</span>
          {/if}
          {#if anime.season || anime.season_year}
            <span class="px-2.5 py-1 rounded bg-neutral-800">
              {anime.season ?? ''} {anime.season_year ?? ''}
            </span>
          {/if}
        </div>

        <!-- Genres & Studios -->
        {#if anime.genres && anime.genres.length > 0}
          <div class="flex flex-wrap gap-1.5">
            {#each anime.genres as g}
              <span class="px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 text-xs">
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
          <p class="text-sm text-neutral-300 whitespace-pre-line leading-relaxed pt-2">
            {anime.synopsis}
          </p>
        {/if}
      </div>
    </div>

    <!-- Personal Notes Editor -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800">
      <NotesEditor
        mediaId={anime.media_id}
        notes={tracking?.library_entry?.notes ?? null}
        on:saved={() => anime && loadTracking(anime.media_id)}
      />
    </div>

    <!-- Episode Progress Grid (T-3) -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 space-y-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="text-lg font-semibold text-neutral-100">Episode Details</h2>
          <p class="text-xs text-neutral-400">
            Watched {tracking?.library_entry?.episodes_watched ?? 0} of {anime.episodes ?? '?'} episodes
          </p>
        </div>
        {#if anime.episodes == null || nextEpNumber <= anime.episodes}
          <button
            type="button"
            on:click={async () => {
              if (!anime) return;
              await api.POST('/api/v1/watch-events', {
                body: { media_id: anime.media_id, episode_number: nextEpNumber }
              });
              await loadTracking(anime.media_id);
            }}
            class="px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition-colors"
          >
            + Mark Ep {nextEpNumber} Watched
          </button>
        {/if}
      </div>

      <EpisodeGrid
        mediaId={anime.media_id}
        totalEpisodes={effectiveTotalEpisodes}
        {watchedCounts}
        episodeRatings={epRatings}
        on:updated={() => anime && loadTracking(anime.media_id)}
      />
    </div>

    <!-- Related Entries (T-3) -->
    {#if anime.relations && anime.relations.length > 0}
      <div class="space-y-3">
        <h2 class="text-lg font-semibold text-neutral-100">Related Entries</h2>
        <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
          {#each anime.relations as rel}
            <a
              href="/anime/{rel.anilist_id}"
              class="p-3 rounded-xl bg-neutral-900 border border-neutral-800 hover:border-indigo-500/50 flex items-center gap-3 transition-colors"
            >
              {#if rel.cover_image}
                <img src={rel.cover_image} alt={rel.display_title ?? ''} class="w-12 h-16 rounded object-cover" />
              {/if}
              <div class="min-w-0 flex-1">
                <span class="text-[10px] font-bold uppercase tracking-wider text-indigo-400">
                  {rel.relation_type}
                </span>
                <p class="text-xs font-semibold text-neutral-200 truncate">
                  {rel.display_title ?? `AniList #${rel.anilist_id}`}
                </p>
                <p class="text-[11px] text-neutral-400">
                  {rel.format ?? 'ANIME'} {rel.season_year ? `· ${rel.season_year}` : ''}
                </p>
              </div>
            </a>
          {/each}
        </div>
      </div>
    {/if}
  </article>
{/if}
