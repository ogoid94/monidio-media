<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type ShowDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import StatusPicker from '$lib/components/tracking/StatusPicker.svelte';
  import FollowToggle from '$lib/components/tracking/FollowToggle.svelte';
  import FavouriteButton from '$lib/components/tracking/FavouriteButton.svelte';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import NotesEditor from '$lib/components/tracking/NotesEditor.svelte';
  import ListPicker from '$lib/components/tracking/ListPicker.svelte';

  let show: ShowDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let resolvingImdb = false;
  let error: string | null = null;

  $: rawId = $page.params.id;
  $: if (rawId) {
    if (rawId.startsWith('tt')) {
      resolveImdbAndLoad(rawId);
    } else {
      const num = Number(rawId);
      if (!isNaN(num) && num > 0) {
        loadShow(num);
      } else {
        error = 'Invalid TV show identifier.';
        loading = false;
      }
    }
  }

  async function resolveImdbAndLoad(tconst: string) {
    loading = true;
    resolvingImdb = true;
    error = null;
    const { data } = await api.GET('/api/v1/imdb/posters', {
      params: {
        query: {
          tconst: [tconst],
          section: 'tv'
        }
      }
    });
    const resolved = data?.posters?.[tconst];
    if (resolved && resolved.tmdb_id) {
      goto(`/tv/${resolved.tmdb_id}`, { replaceState: true });
      await loadShow(resolved.tmdb_id);
    } else if (resolved?.is_anime) {
      error = `IMDb title ${tconst} is an anime and tracked in the Anime catalog.`;
      loading = false;
    } else {
      error = `IMDb title ${tconst} could not be matched with a TMDB TV entry.`;
      loading = false;
    }
    resolvingImdb = false;
  }

  async function loadShow(id: number) {
    loading = true;
    error = null;
    const { data, error: apiErr } = await api.GET('/api/v1/tv/{tmdb_id}', {
      params: { path: { tmdb_id: id } }
    });
    if (apiErr || !data) {
      error = 'TV show entry not found.';
      show = null;
    } else {
      show = data;
      await loadTracking(show.media_id);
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
  <title>{show ? `${show.name} — Monidio Media` : 'TV Show Details — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <a
    href="/tv"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-neutral-400 hover:text-neutral-200 transition-colors"
  >
    <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7" />
    </svg>
    Back to TV Shows
  </a>
</div>

{#if loading}
  <div class="p-8 rounded-2xl bg-neutral-900/90 border border-neutral-800 text-center text-sm text-neutral-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin"></div>
    <span>{resolvingImdb ? 'Resolving title from IMDb catalog...' : 'Loading TV show details...'}</span>
  </div>
{:else if error || !show}
  <div class="p-8 rounded-xl bg-rose-950/20 border border-rose-900/40 text-center text-sm text-rose-300">
    {error ?? 'TV show not found.'}
  </div>
{:else}
  <article class="space-y-8">
    <!-- Header Card -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800 flex flex-col md:flex-row gap-6">
      {#if show.poster_path}
        <img
          src="https://image.tmdb.org/t/p/w500{show.poster_path}"
          alt={show.name}
          class="w-44 md:w-56 rounded-xl object-cover self-center md:self-start border border-neutral-800 shadow-lg"
        />
      {:else}
        <div class="w-44 md:w-56 aspect-[2/3] rounded-xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 self-center md:self-start">
          No Poster
        </div>
      {/if}

      <div class="flex-1 space-y-4">
        <div>
          <h1 class="text-2xl md:text-3xl font-bold text-neutral-100">{show.name}</h1>
          <p class="text-sm text-neutral-400 mt-1">
            {#if show.release_year}{show.release_year}{/if}
            {#if show.status} · {show.status}{/if}
            {#if show.networks && show.networks.length > 0} · {show.networks.join(', ')}{/if}
          </p>
        </div>

        <!-- Tracking Controls -->
        <div class="p-4 rounded-xl bg-neutral-950 border border-neutral-800 flex flex-wrap items-center gap-4">
          <StatusPicker
            mediaId={show.media_id}
            status={tracking?.library_entry?.status ?? null}
            on:change={() => show && loadTracking(show.media_id)}
          />
          <FollowToggle
            mediaId={show.media_id}
            isFollowed={tracking?.library_entry?.is_followed ?? false}
            on:change={() => show && loadTracking(show.media_id)}
          />
          <FavouriteButton
            mediaId={show.media_id}
            isFavourite={tracking?.is_favourite ?? false}
            on:change={() => show && loadTracking(show.media_id)}
          />
          <RatingInput
            mediaId={show.media_id}
            rating={tracking?.title_rating ?? null}
            label="Series Rating"
            on:change={() => show && loadTracking(show.media_id)}
          />
          <ListPicker
            mediaId={show.media_id}
            listIds={tracking?.list_ids ?? []}
            on:change={() => show && loadTracking(show.media_id)}
          />
        </div>

        {#if tracking?.library_entry?.next_episode}
          {@const nextEp = tracking.library_entry.next_episode}
          <div class="p-3 rounded-xl bg-indigo-950/30 border border-indigo-800/40 flex items-center justify-between gap-3">
            <div class="text-xs text-neutral-200">
              <span class="font-semibold text-indigo-400">Next Episode:</span>
              S{nextEp.season_number ?? 1}E{nextEp.episode_number}
              <span class="text-neutral-400 ml-2">
                ({tracking.library_entry.episodes_watched} / {tracking.library_entry.total_episodes ?? '—'} watched)
              </span>
            </div>
            <button
              type="button"
              on:click={async () => {
                if (!show) return;
                await api.POST('/api/v1/watch-events', {
                  body: {
                    media_id: show.media_id,
                    season_number: nextEp.season_number ?? 1,
                    episode_number: nextEp.episode_number
                  }
                });
                await loadTracking(show.media_id);
              }}
              class="px-3 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition-colors"
            >
              Mark S{nextEp.season_number ?? 1}E{nextEp.episode_number} Watched
            </button>
          </div>
        {/if}

        <!-- Community Ratings & External Links (T-13) -->
        <div class="flex flex-wrap gap-3">
          <a
            href={show.tmdb_url}
            target="_blank"
            rel="noopener noreferrer"
            class="px-3.5 py-2 rounded-lg bg-neutral-950 border border-neutral-800 hover:border-emerald-500/50 text-xs flex items-center gap-2 transition-colors"
          >
            <span class="font-semibold text-emerald-400">TMDB</span>
            <span class="text-neutral-200">
              {show.tmdb_vote_average != null ? `${show.tmdb_vote_average.toFixed(1)} / 10` : 'N/A'}
            </span>
            {#if show.tmdb_vote_count != null}
              <span class="text-neutral-400">({show.tmdb_vote_count.toLocaleString()} votes)</span>
            {/if}
          </a>

          {#if show.imdb_url}
            <a
              href={show.imdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="px-3.5 py-2 rounded-lg bg-neutral-950 border border-neutral-800 hover:border-amber-500/50 text-xs flex items-center gap-2 transition-colors"
            >
              <span class="font-semibold text-amber-400">IMDb</span>
              <span class="text-neutral-200">
                {show.imdb_rating != null ? `${show.imdb_rating.toFixed(1)} / 10` : 'N/A'}
              </span>
              {#if show.imdb_votes != null}
                <span class="text-neutral-400">({show.imdb_votes.toLocaleString()} votes)</span>
              {/if}
            </a>
          {/if}
        </div>

        <!-- Genres & Overview -->
        {#if show.genres && show.genres.length > 0}
          <div class="flex flex-wrap gap-1.5">
            {#each show.genres as g}
              <span class="px-2.5 py-0.5 rounded-full bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 text-xs">
                {g}
              </span>
            {/each}
          </div>
        {/if}

        {#if show.overview}
          <p class="text-sm text-neutral-300 leading-relaxed pt-2">
            {show.overview}
          </p>
        {/if}
      </div>
    </div>

    <!-- Personal Notes Editor -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800">
      <NotesEditor
        mediaId={show.media_id}
        notes={tracking?.library_entry?.notes ?? null}
        on:saved={() => show && loadTracking(show.media_id)}
      />
    </div>

    <!-- Seasons List -->
    {#if show.seasons && show.seasons.length > 0}
      <div class="space-y-4">
        <h2 class="text-lg font-semibold text-neutral-100">Seasons</h2>
        <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
          {#each show.seasons as s}
            <a
              href="/tv/{show.tmdb_id}/season/{s.season_number}"
              class="p-4 rounded-xl bg-neutral-900 border border-neutral-800 hover:border-indigo-500/50 flex items-center justify-between transition-colors"
            >
              <div>
                <p class="text-xs font-semibold text-neutral-100">{s.name}</p>
                <p class="text-[11px] text-neutral-400 mt-0.5">
                  {s.episode_count} episodes {s.air_date ? `· ${s.air_date.slice(0, 4)}` : ''}
                </p>
              </div>
              <span class="text-xs text-indigo-400 font-semibold">View →</span>
            </a>
          {/each}
        </div>
      </div>
    {/if}
  </article>
{/if}
