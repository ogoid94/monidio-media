<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type ShowDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import { tilt } from '$lib/actions/tilt';
  import StatusPicker from '$lib/components/tracking/StatusPicker.svelte';
  import FollowToggle from '$lib/components/tracking/FollowToggle.svelte';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import NotesEditor from '$lib/components/tracking/NotesEditor.svelte';
  import ListPicker from '$lib/components/tracking/ListPicker.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';

  let show: ShowDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let resolvingImdb = false;
  let error: string | null = null;
  let markingShow = false;
  let unwatchingShow = false;

  $: todayStr = new Date().toISOString().slice(0, 10);
  $: isUnreleased = (!show?.first_air_date || show.first_air_date > todayStr) && (totalEpisodes ?? 0) === 0;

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
    } else {
      error = `IMDb title ${tconst} could not be matched with a TMDB TV entry.`;
      loading = false;
    }
    resolvingImdb = false;
  }

  async function loadShow(id: number) {
    loading = true;
    error = null;
    const { data, error: apiErr, response } = await api.GET('/api/v1/tv/{tmdb_id}', {
      params: { path: { tmdb_id: id } }
    });
    const redirectedAnilistId =
      response?.headers?.get('x-anilist-id') ||
      (data as any)?.anilist_id ||
      response?.url?.match(/\/anime\/(\d+)/)?.[1];
    if (redirectedAnilistId) {
      goto(`/anime/${redirectedAnilistId}`, { replaceState: true });
      return;
    }

    if (apiErr || !data) {
      error = 'TV show entry not found.';
      show = null;
      loading = false;
    } else {
      show = data;
      loading = false;
      syncMediaStatusInDiscoverState({
        mediaId: show.media_id,
        tmdbId: show.tmdb_id,
        imdbRating: show.imdb_rating,
        tmdbRating: show.tmdb_vote_average
      });
      await loadTracking(show.media_id);
      syncMediaStatusInDiscoverState({
        mediaId: show.media_id,
        tmdbId: show.tmdb_id,
        status: tracking?.library_entry?.status ?? null,
        imdbRating: show.imdb_rating,
        tmdbRating: show.tmdb_vote_average
      });
    }
  }

  async function loadTracking(mediaId: string) {
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: mediaId } }
    });
    if (data) {
      tracking = data;
    }
  }

  $: episodesWatched = tracking?.library_entry?.episodes_watched ?? 0;
  $: totalEpisodes = tracking?.library_entry?.total_episodes ?? show?.number_of_episodes ?? null;
  $: watchedCountsBySeason = (tracking?.watched_counts ?? []).reduce<Record<number, number>>((acc, c) => {
    if (c.season_number != null && c.episode_number != null && c.count > 0) {
      acc[c.season_number] = (acc[c.season_number] ?? 0) + 1;
    }
    return acc;
  }, {});

  async function markWholeShowWatched() {
    if (!show) return;
    markingShow = true;
    await api.POST('/api/v1/watch-events/pass', {
      body: { media_id: show.media_id }
    });
    await loadTracking(show.media_id);
    syncMediaStatusInDiscoverState({
      mediaId: show.media_id,
      tmdbId: show.tmdb_id,
      status: tracking?.library_entry?.status ?? null
    });
    markingShow = false;
  }

  async function unwatchWholeShow() {
    if (!show) return;
    unwatchingShow = true;
    await api.POST('/api/v1/watch-events/unwatch', {
      body: { media_id: show.media_id }
    });
    await loadTracking(show.media_id);
    syncMediaStatusInDiscoverState({
      mediaId: show.media_id,
      tmdbId: show.tmdb_id,
      status: tracking?.library_entry?.status ?? null
    });
    unwatchingShow = false;
  }
</script>

<svelte:head>
  <title>{show ? `${show.name} — Monidio Media` : 'TV Show Details — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <a
    href="/tv"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-slate-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back to TV Shows
  </a>
</div>

{#if loading}
  <div class="glass-card p-8 text-center text-sm text-slate-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-400 border-t-transparent rounded-full animate-spin"></div>
    <span>{resolvingImdb ? 'Resolving title from IMDb catalog...' : 'Loading TV show details...'}</span>
  </div>
{:else if error || !show}
  <div class="glass-card p-8 border-rose-400/30 text-center text-sm text-rose-300">
    {error ?? 'TV show not found.'}
  </div>
{:else}
  <article class="space-y-7">
    <!-- Hero Card -->
    <div class="glass-card relative z-20 overflow-visible p-6 md:p-7">
      {#if show.backdrop_path}
        <div class="absolute inset-0 rounded-[20px] overflow-hidden pointer-events-none z-0">
          <img
            src="https://image.tmdb.org/t/p/original{show.backdrop_path}"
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
          {#if show.poster_path}
            <img
              src="https://image.tmdb.org/t/p/w500{show.poster_path}"
              alt={show.name}
              class="w-full h-full object-cover select-none"
            />
          {:else}
            <div class="w-full h-full flex items-center justify-center text-xs text-slate-500">
              No Poster
            </div>
          {/if}
        </div>

        <div class="flex-1 min-w-0 space-y-5">
          <div>
            <div class="flex items-center gap-2.5 flex-wrap">
              <h1 class="text-3xl md:text-4xl font-extrabold text-white tracking-tight">
                {show.name}
              </h1>
              {#if show.status}
                <span class="meta-chip">{show.status}</span>
              {/if}
              {#if show.type && show.type !== 'Scripted'}
                <span class="meta-chip !border-indigo-400/35 !bg-indigo-500/15 !text-indigo-200">
                  {show.type}
                </span>
              {/if}
            </div>

            {#if show.tagline}
              <p class="text-sm italic text-indigo-300/85 mt-1 font-medium">"{show.tagline}"</p>
            {/if}

            <p class="text-xs text-slate-400 mt-2 font-mono flex items-center gap-2 flex-wrap">
              {#if show.first_air_date}
                <span>First aired {show.first_air_date.slice(0, 4)}</span>
              {:else if show.release_year}
                <span>{show.release_year}</span>
              {/if}
              {#if show.number_of_seasons}
                <span>·</span><span>{show.number_of_seasons} Seasons</span>
              {/if}
              {#if show.number_of_episodes}
                <span>·</span><span>{show.number_of_episodes} Episodes</span>
              {/if}
              {#if show.networks && show.networks.length > 0}
                <span>·</span><span class="font-sans">{show.networks.join(', ')}</span>
              {/if}
            </p>
          </div>

          <!-- Overall Series Progress Bar -->
          {#if tracking?.library_entry && totalEpisodes}
            <div class="max-w-md glass-inset p-3.5">
              <ProgressBar
                current={episodesWatched}
                total={totalEpisodes}
                status={tracking.library_entry.status ?? 'watching'}
                showText={true}
              />
            </div>
          {/if}

          <!-- Inset Tracker Control Bar -->
          <div class="relative z-30 p-2.5 glass-inset flex flex-wrap items-center gap-2.5">
            <StatusPicker
              mediaId={show.media_id}
              tmdbId={show.tmdb_id}
              status={tracking?.library_entry?.status ?? null}
              {isUnreleased}
              on:change={() => show && loadTracking(show.media_id)}
            />
            <FollowToggle
              mediaId={show.media_id}
              isFollowed={tracking?.library_entry?.is_followed ?? false}
              on:change={() => show && loadTracking(show.media_id)}
            />
            {#if !isUnreleased}
              <RatingInput
                mediaId={show.media_id}
                rating={tracking?.title_rating ?? null}
                label="Series Rating"
                on:change={() => show && loadTracking(show.media_id)}
              />
            {/if}
            <ListPicker
              mediaId={show.media_id}
              listIds={tracking?.list_ids ?? []}
              isFavourite={tracking?.is_favourite ?? false}
              on:change={() => show && loadTracking(show.media_id)}
            />
            {#if !isUnreleased}
              <div class="flex items-center gap-2 sm:ml-auto">
                <button
                  type="button"
                  disabled={markingShow}
                  on:click={markWholeShowWatched}
                  class={episodesWatched > 0 && totalEpisodes != null && episodesWatched >= totalEpisodes
                    ? 'glass-control'
                    : 'btn-primary-action'}
                >
                  {markingShow
                    ? '...'
                    : episodesWatched > 0 && totalEpisodes != null && episodesWatched >= totalEpisodes
                      ? '+ Rewatch All'
                      : 'Mark All Watched'}
                </button>
                {#if episodesWatched > 0}
                  <button
                    type="button"
                    disabled={unwatchingShow}
                    on:click={unwatchWholeShow}
                    class="glass-control !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
                    title="Remove all watches for this series"
                  >
                    {unwatchingShow ? '...' : 'Unwatch All'}
                  </button>
                {/if}
              </div>
            {/if}
          </div>

          <!-- Up Next Episode Banner -->
          {#if tracking?.library_entry?.next_episode}
            {@const nextEp = tracking.library_entry.next_episode}
            <div class="glass-inset p-3.5 !border-indigo-400/35 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
              <div class="text-xs text-slate-200">
                <span class="font-semibold text-indigo-300">Next Up:</span>
                <span class="font-mono font-bold text-white ml-1">
                  S{nextEp.season_number ?? 1}E{nextEp.episode_number}
                </span>
                <span class="font-mono text-slate-400 ml-2">
                  ({episodesWatched} / {totalEpisodes ?? '—'} watched)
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
                  syncMediaStatusInDiscoverState({
                    mediaId: show.media_id,
                    tmdbId: show.tmdb_id,
                    status: tracking?.library_entry?.status ?? null
                  });
                }}
                class="btn-primary-action !h-8"
              >
                Mark S{nextEp.season_number ?? 1}E{nextEp.episode_number} Watched
              </button>
            </div>
          {/if}

          <!-- Community Ratings Consensus Row (hidden while unreleased) -->
          {#if isUnreleased}
            <div class="relative z-10 flex flex-wrap gap-2.5 items-center">
              <span class="meta-chip">Unreleased</span>
            </div>
          {:else}
          <div class="relative z-10 flex flex-wrap gap-2.5 items-center">
            <a
              href={show.tmdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="glass-control hover:!border-cyan-400/50"
            >
              <Icon name="tmdb" className="w-11 h-5 shrink-0" />
              <span class="font-mono font-bold text-white">
                {show.tmdb_vote_average != null ? `${show.tmdb_vote_average.toFixed(1)} / 10` : 'N/A'}
              </span>
              {#if show.tmdb_vote_count != null}
                <span class="font-mono text-slate-400 text-[11px]">({show.tmdb_vote_count.toLocaleString()})</span>
              {/if}
            </a>

            {#if show.imdb_url}
              <a
                href={show.imdb_url}
                target="_blank"
                rel="noopener noreferrer"
                class="glass-control hover:!border-amber-400/50"
              >
                <Icon name="imdb" className="w-11 h-5 shrink-0" />
                <span class="font-mono font-bold text-white">
                  {show.imdb_rating != null ? `${show.imdb_rating.toFixed(1)} / 10` : 'N/A'}
                </span>
                {#if show.imdb_votes != null}
                  <span class="font-mono text-slate-400 text-[11px]">({show.imdb_votes.toLocaleString()})</span>
                {/if}
              </a>
            {/if}
          </div>
          {/if}

          <!-- Genres -->
          {#if show.genres && show.genres.length > 0}
            <div class="flex flex-wrap gap-1.5">
              {#each show.genres as g (g)}
                <span class="meta-chip">{g}</span>
              {/each}
            </div>
          {/if}

          {#if show.overview}
            <p class="text-sm text-slate-300 leading-relaxed pt-1 max-w-4xl">
              {show.overview}
            </p>
          {/if}

          {#if show.creators && show.creators.length > 0}
            <p class="text-xs text-slate-400">
              <span class="font-semibold text-slate-300">Created by:</span>
              {#each show.creators as c, i (c.name + i)}
                {#if i > 0}, {/if}
                {#if c.id}
                  <a
                    href="/actors/{c.id}"
                    class="text-slate-200 hover:text-indigo-300 underline decoration-white/20 hover:decoration-indigo-400 transition-colors"
                  >
                    {c.name}
                  </a>
                {:else}
                  <span>{c.name}</span>
                {/if}
              {/each}
            </p>
          {/if}
        </div>
      </div>
    </div>

    <!-- Tightened, Top-Aligned 3-Column Bento Metadata Row -->
    <div class="grid grid-cols-1 md:grid-cols-3 gap-5 items-stretch">
      <!-- Card 1: Broadcast & Format -->
      <div class="glass-card p-6 flex flex-col justify-start">
        <h2 class="bento-label mb-3.5">Broadcast & Format</h2>
        <div class="space-y-1.5">
          {#if show.status}
            <div class="flex items-center justify-between text-xs py-1">
              <span class="text-slate-400">Status</span>
              <span class="font-semibold text-slate-200">{show.status}</span>
            </div>
          {/if}
          {#if show.type}
            <div class="flex items-center justify-between text-xs py-1">
              <span class="text-slate-400">Type</span>
              <span class="font-semibold text-slate-200">{show.type}</span>
            </div>
          {/if}
          {#if show.number_of_seasons != null}
            <div class="flex items-center justify-between text-xs py-1">
              <span class="text-slate-400">Seasons</span>
              <span class="font-mono font-semibold text-slate-200">{show.number_of_seasons}</span>
            </div>
          {/if}
          {#if show.number_of_episodes != null}
            <div class="flex items-center justify-between text-xs py-1">
              <span class="text-slate-400">Episodes</span>
              <span class="font-mono font-semibold text-slate-200">{show.number_of_episodes}</span>
            </div>
          {/if}
          {#if show.episode_run_time && show.episode_run_time.length > 0}
            <div class="flex items-center justify-between text-xs py-1">
              <span class="text-slate-400">Runtime</span>
              <span class="font-mono font-semibold text-slate-200">{show.episode_run_time[0]} min</span>
            </div>
          {/if}
          {#if show.first_air_date}
            <div class="flex items-center justify-between text-xs py-1">
              <span class="text-slate-400">First Aired</span>
              <span class="font-mono font-semibold text-slate-200">{show.first_air_date}</span>
            </div>
          {/if}
        </div>
      </div>

      <!-- Card 2: Production -->
      <div class="glass-card p-6 flex flex-col justify-start">
        <h2 class="bento-label mb-3.5">Production</h2>
        <div class="space-y-3 text-xs">
          {#if show.networks && show.networks.length > 0}
            <div>
              <span class="text-slate-400 block mb-1.5">Networks</span>
              <div class="flex flex-wrap gap-1.5">
                {#each show.networks as net (net)}
                  <span class="meta-chip">{net}</span>
                {/each}
              </div>
            </div>
          {/if}
          {#if show.production_companies && show.production_companies.length > 0}
            <div>
              <span class="text-slate-400 block mb-1.5">Companies</span>
              <div class="flex flex-wrap gap-1.5">
                {#each show.production_companies as comp (comp.name)}
                  <span class="meta-chip">{comp.name}</span>
                {/each}
              </div>
            </div>
          {/if}
          {#if show.production_countries && show.production_countries.length > 0}
            <div>
              <span class="text-slate-400 block mb-1.5">Countries</span>
              <div class="flex flex-wrap gap-1.5">
                {#each show.production_countries as country (country)}
                  <span class="meta-chip">{country}</span>
                {/each}
              </div>
            </div>
          {/if}
          {#if (!show.networks || show.networks.length === 0) && (!show.production_companies || show.production_companies.length === 0) && (!show.production_countries || show.production_countries.length === 0)}
            <p class="text-slate-500">No network or studio metadata reported.</p>
          {/if}
        </div>
      </div>

      <!-- Card 3: Audio & Languages + Watch & Discuss -->
      <div class="glass-card p-6 flex flex-col justify-start">
        <div>
          <h2 class="bento-label mb-3.5">Audio & Languages</h2>
          {#if show.spoken_languages && show.spoken_languages.length > 0}
            <div class="flex flex-wrap gap-1.5">
              {#each show.spoken_languages as lang (lang)}
                <span class="meta-chip">{lang}</span>
              {/each}
            </div>
          {:else if show.origin_country && show.origin_country.length > 0}
            <div class="flex flex-wrap gap-1.5">
              {#each show.origin_country as oc (oc)}
                <span class="meta-chip">{oc}</span>
              {/each}
            </div>
          {:else}
            <p class="text-xs text-slate-500">No language metadata reported.</p>
          {/if}
        </div>

        <div class="pt-4 mt-4 border-t border-white/[0.07]">
          <span class="bento-label block mb-2.5">Watch & Discuss</span>
          <div class="flex flex-wrap items-center gap-2.5">
            {#if show.trailer_url}
              <a
                href={show.trailer_url}
                target="_blank"
                rel="noopener noreferrer"
                class="glass-control hover:!border-rose-400/50"
              >
                <Icon name="play" className="w-4 h-4 text-rose-400" />
                <span>Watch Trailer</span>
              </a>
            {/if}
            <a
              href={`https://www.google.com/search?q=${encodeURIComponent(`${show.name} reddit`)}`}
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

    <!-- Personal Notes Editor -->
    <div class="glass-card p-6">
      <NotesEditor
        mediaId={show.media_id}
        notes={tracking?.library_entry?.notes ?? null}
        on:saved={() => show && loadTracking(show.media_id)}
      />
    </div>

    <!-- Seasons List with Posters, Ratings, and Progress Bars -->
    {#if show.seasons && show.seasons.length > 0}
      <div class="space-y-4">
        <div class="flex items-center justify-between">
          <h2 class="text-lg font-semibold text-white">Seasons</h2>
          <span class="text-xs text-slate-400 font-mono">
            {show.seasons.length} seasons
          </span>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {#each show.seasons as s (s.season_number)}
            {@const watchedInSeason = watchedCountsBySeason[s.season_number] ?? 0}
            {@const isCompleted = s.episode_count > 0 && watchedInSeason >= s.episode_count}
            <a
              href="/tv/{show.tmdb_id}/season/{s.season_number}"
              class="glass-card-interactive p-3.5 flex gap-4 group hover:-translate-y-1"
            >
              {#if s.poster_path || show.poster_path}
                <img
                  src="https://image.tmdb.org/t/p/w300{s.poster_path || show.poster_path}"
                  alt={s.name}
                  class="w-20 sm:w-24 aspect-[2/3] rounded-[12px] object-cover border border-white/10 shrink-0 shadow-sm"
                  loading="lazy"
                />
              {:else}
                <div class="w-20 sm:w-24 aspect-[2/3] rounded-[12px] bg-[#080a12] border border-white/10 flex items-center justify-center text-[10px] text-slate-600 shrink-0">
                  No Poster
                </div>
              {/if}

              <div class="flex-1 flex flex-col justify-between min-w-0">
                <div class="space-y-1.5">
                  <div class="flex items-start justify-between gap-2">
                    <h3 class="text-sm font-bold text-slate-100 group-hover:text-indigo-300 transition-colors truncate">
                      {s.name}
                    </h3>
                    <span class="text-xs text-indigo-300 font-semibold shrink-0">View →</span>
                  </div>
                  <p class="text-[11px] font-mono text-slate-400">
                    {s.episode_count} episodes {s.air_date ? `· ${s.air_date.slice(0, 4)}` : ''}
                  </p>

                  <!-- Season Community Ratings -->
                  <div class="flex flex-wrap items-center gap-2 pt-1">
                    {#if s.tmdb_vote_average != null && s.tmdb_vote_average > 0}
                      <div class="meta-chip !font-mono" title="TMDB Season Score">
                        <Icon name="tmdb" className="w-10 h-4 shrink-0" />
                        <span class="font-bold text-slate-100">{s.tmdb_vote_average.toFixed(1)}</span>
                      </div>
                    {/if}
                    {#if s.imdb_rating != null && s.imdb_rating > 0}
                      <div class="meta-chip !font-mono" title="IMDb Average Episode Score">
                        <Icon name="imdb" className="w-10 h-4 shrink-0" />
                        <span class="font-bold text-slate-100">{s.imdb_rating.toFixed(1)}</span>
                      </div>
                    {/if}
                  </div>
                </div>

                {#if s.episode_count > 0 && watchedInSeason > 0}
                  <div class="pt-2 border-t border-white/[0.07]">
                    <ProgressBar
                      current={watchedInSeason}
                      total={s.episode_count}
                      status={isCompleted ? 'completed' : 'watching'}
                      showText={true}
                      compact={true}
                    />
                  </div>
                {/if}
              </div>
            </a>
          {/each}
        </div>
      </div>
    {/if}

    <!-- Cast Section with Portrait Cards -->
    {#if show.cast && show.cast.length > 0}
      <div class="space-y-4">
        <h2 class="text-lg font-semibold text-white">Cast</h2>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each show.cast as c, i (c.id ?? c.name + i)}
            <svelte:element
              this={c.id ? 'a' : 'div'}
              href={c.id ? `/actors/${c.id}` : undefined}
              class="glass-card-interactive !rounded-[16px] overflow-hidden flex flex-col group hover:-translate-y-1"
            >
              <div class="relative aspect-[3/4] bg-[#080a12] overflow-hidden">
                {#if c.profile_path}
                  <img
                    src="https://image.tmdb.org/t/p/w300{c.profile_path}"
                    alt={c.name}
                    class="w-full h-full object-cover group-hover:scale-[1.04] transition-transform duration-500 ease-out"
                    loading="lazy"
                  />
                {:else}
                  <div class="w-full h-full flex items-center justify-center text-xs text-slate-600">
                    No Photo
                  </div>
                {/if}
                <div class="absolute inset-0 bg-gradient-to-t from-[#05060b]/80 via-transparent to-transparent pointer-events-none"></div>
              </div>
              <div class="p-3 flex-1 flex flex-col justify-between">
                <p class="text-xs sm:text-sm font-bold text-slate-100 group-hover:text-indigo-300 transition-colors line-clamp-1">
                  {c.name}
                </p>
                {#if c.character}
                  <p class="text-xs text-indigo-300/90 font-medium line-clamp-1 mt-0.5">{c.character}</p>
                {/if}
              </div>
            </svelte:element>
          {/each}
        </div>
      </div>
    {/if}

    <!-- More Like This Section -->
    {#if show.similar && show.similar.length > 0}
      <div class="space-y-4">
        <div class="flex items-center justify-between">
          <h2 class="text-lg font-semibold text-white">More Like This</h2>
          <span class="text-xs text-slate-400 font-mono">{show.similar.length} shows</span>
        </div>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each show.similar as item (item.tmdb_id)}
            <MediaCard
              kind="tv"
              tmdbId={item.tmdb_id}
              title={item.title}
              releaseYear={item.release_year ?? null}
              releaseDate={item.release_date ?? null}
              isUnreleasedOverride={item.is_unreleased ?? null}
              posterPath={item.poster_path ?? null}
              tmdbRating={item.tmdb_vote_average ?? null}
              imdbRating={item.imdb_rating ?? null}
              status={item.library_status ?? null}
            />
          {/each}
        </div>
      </div>
    {/if}
  </article>
{/if}
