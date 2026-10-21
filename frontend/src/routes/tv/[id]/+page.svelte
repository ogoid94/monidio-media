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
    class="inline-flex items-center gap-1.5 text-xs font-medium text-neutral-400 hover:text-neutral-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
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
    <!-- Hero Header with Wide Epic Landscape Backdrop & Bottom Blur -->
    <div class="relative -mx-4 md:-mx-4 rounded-none sm:rounded-3xl border-y sm:border border-neutral-800/80 bg-neutral-900 shadow-2xl">
      {#if show.backdrop_path}
        <div class="absolute inset-0 z-0 overflow-hidden sm:rounded-3xl pointer-events-none">
          <img
            src="https://image.tmdb.org/t/p/original{show.backdrop_path}"
            alt=""
            class="w-full h-full object-cover object-center opacity-45 scale-105"
          />
          <div class="absolute inset-0 bg-gradient-to-r from-neutral-950/90 via-neutral-900/65 to-neutral-900/40"></div>
          <div class="absolute inset-x-0 bottom-0 h-2/5 bg-gradient-to-t from-neutral-900 via-neutral-900/90 to-transparent backdrop-blur-md"></div>
        </div>
      {/if}

      <div class="relative z-10 p-6 md:p-8 flex flex-col md:flex-row gap-8">
        {#if show.poster_path}
          <img
            src="https://image.tmdb.org/t/p/w500{show.poster_path}"
            alt={show.name}
            class="w-48 md:w-64 rounded-2xl object-cover self-center md:self-start border border-neutral-700/60 shadow-2xl flex-shrink-0"
          />
        {:else}
          <div class="w-48 md:w-64 aspect-[2/3] rounded-2xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 self-center md:self-start flex-shrink-0">
            No Poster
          </div>
        {/if}

        <div class="flex-1 space-y-5">
          <div>
            <div class="flex items-center gap-2 flex-wrap">
              <h1 class="text-3xl md:text-4xl font-extrabold text-neutral-100 tracking-tight">{show.name}</h1>
              {#if show.status}
                <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-neutral-800/80 border border-neutral-700 text-neutral-300">
                  {show.status}
                </span>
              {/if}
              {#if show.type && show.type !== 'Scripted'}
                <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-indigo-950/60 border border-indigo-800/60 text-indigo-300">
                  {show.type}
                </span>
              {/if}
            </div>

            {#if show.tagline}
              <p class="text-sm italic text-indigo-300/80 mt-1 font-medium">"{show.tagline}"</p>
            {/if}

            <p class="text-xs text-neutral-400 mt-2 font-medium flex items-center gap-2 flex-wrap">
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
                <span>·</span><span>{show.networks.join(', ')}</span>
              {/if}
            </p>
          </div>

          <!-- Overall Series Progress Bar -->
          {#if tracking?.library_entry && totalEpisodes}
            <div class="max-w-md p-3.5 rounded-2xl bg-neutral-950/70 border border-neutral-800/80 backdrop-blur-md">
              <ProgressBar
                current={episodesWatched}
                total={totalEpisodes}
                status={tracking.library_entry.status ?? 'watching'}
                showText={true}
              />
            </div>
          {/if}

          <!-- Tracking Controls Row -->
          <div class="relative z-30 p-4 rounded-2xl bg-neutral-950/80 border border-neutral-800 flex flex-wrap items-center gap-4">
            <StatusPicker
              mediaId={show.media_id}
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
              <button
                type="button"
                disabled={markingShow}
                on:click={markWholeShowWatched}
                class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 {episodesWatched > 0 && totalEpisodes != null && episodesWatched >= totalEpisodes
                  ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200 border border-neutral-700'
                  : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
              >
                {markingShow ? '...' : (episodesWatched > 0 && totalEpisodes != null && episodesWatched >= totalEpisodes) ? '+ Rewatch All' : 'Mark All Watched'}
              </button>
              {#if episodesWatched > 0}
                <button
                  type="button"
                  disabled={unwatchingShow}
                  on:click={unwatchWholeShow}
                  class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 bg-rose-950/40 hover:bg-rose-900/60 text-rose-300 border border-rose-800/60"
                  title="Remove all watches for this series"
                >
                  {unwatchingShow ? '...' : 'Unwatch All'}
                </button>
              {/if}
            {/if}
          </div>

          <!-- Up Next Episode Banner -->
          {#if tracking?.library_entry?.next_episode}
            {@const nextEp = tracking.library_entry.next_episode}
            <div class="p-4 rounded-2xl bg-indigo-950/30 border border-indigo-800/40 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
              <div class="text-xs text-neutral-200">
                <span class="font-semibold text-indigo-400">Next Up:</span>
                <span class="font-bold text-neutral-100 ml-1">
                  S{nextEp.season_number ?? 1}E{nextEp.episode_number}
                </span>
                <span class="text-neutral-400 ml-2">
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
                class="px-4 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white transition-colors shadow-sm"
              >
                Mark S{nextEp.season_number ?? 1}E{nextEp.episode_number} Watched
              </button>
            </div>
          {/if}

          <!-- Official Community Ratings, Trailer & Reddit Links -->
          <div class="relative z-10 flex flex-wrap gap-3 items-center">
            <a
              href={show.tmdb_url}
              target="_blank"
              rel="noopener noreferrer"
              class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-cyan-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
            >
              <Icon name="tmdb" className="w-12 h-6 shrink-0" />
              <span class="font-bold text-neutral-100">
                {show.tmdb_vote_average != null ? `${show.tmdb_vote_average.toFixed(1)} / 10` : 'N/A'}
              </span>
              {#if show.tmdb_vote_count != null}
                <span class="text-neutral-400 text-[11px]">({show.tmdb_vote_count.toLocaleString()} votes)</span>
              {/if}
            </a>

            {#if show.imdb_url}
              <a
                href={show.imdb_url}
                target="_blank"
                rel="noopener noreferrer"
                class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-amber-500/50 text-xs flex items-center gap-2.5 transition-colors shadow-sm"
              >
                <Icon name="imdb" className="w-12 h-6 shrink-0" />
                <span class="font-bold text-neutral-100">
                  {show.imdb_rating != null ? `${show.imdb_rating.toFixed(1)} / 10` : 'N/A'}
                </span>
                {#if show.imdb_votes != null}
                  <span class="text-neutral-400 text-[11px]">({show.imdb_votes.toLocaleString()} votes)</span>
                {/if}
              </a>
            {/if}

            {#if show.trailer_url}
              <a
                href={show.trailer_url}
                target="_blank"
                rel="noopener noreferrer"
                class="px-3.5 py-2 rounded-xl bg-rose-600/20 hover:bg-rose-600/30 border border-rose-500/40 text-rose-200 text-xs font-semibold flex items-center gap-2 transition-colors shadow-sm"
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
              class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-orange-500/50 text-neutral-300 hover:text-orange-400 text-xs font-semibold flex items-center gap-2 transition-colors shadow-sm"
            >
              <Icon name="reddit" className="w-4 h-4 text-[#FF4500]" />
              <span>Reddit</span>
            </a>
          </div>

          <!-- Genres -->
          {#if show.genres && show.genres.length > 0}
            <div class="flex flex-wrap gap-1.5">
              {#each show.genres as g}
                <span class="px-3 py-1 rounded-full bg-neutral-800/80 text-neutral-200 border border-neutral-700/60 text-xs font-medium">
                  {g}
                </span>
              {/each}
            </div>
          {/if}

          {#if show.overview}
            <p class="text-sm text-neutral-300 leading-relaxed pt-1 max-w-4xl">
              {show.overview}
            </p>
          {/if}

          {#if show.creators && show.creators.length > 0}
            <p class="text-xs text-neutral-400">
              <span class="font-semibold text-neutral-300">Created by:</span>
              {#each show.creators as c, i}
                {#if i > 0}, {/if}
                {#if c.id}
                  <a href="/actors/{c.id}" class="text-neutral-200 hover:text-indigo-400 underline decoration-neutral-700 hover:decoration-indigo-400 transition-colors">{c.name}</a>
                {:else}
                  <span>{c.name}</span>
                {/if}
              {/each}
            </p>
          {/if}
        </div>
      </div>
    </div>

    <!-- Production & Language Details Subsection -->
    {#if (show.production_companies && show.production_companies.length > 0) || (show.spoken_languages && show.spoken_languages.length > 0)}
      <div class="grid grid-cols-1 md:grid-cols-2 gap-5">
        {#if show.production_companies && show.production_companies.length > 0}
          <div class="p-5 rounded-2xl bg-neutral-900 border border-neutral-800 space-y-2">
            <h2 class="text-xs font-semibold uppercase tracking-wider text-neutral-400">Production Companies</h2>
            <div class="flex flex-wrap gap-1.5 pt-1">
              {#each show.production_companies as comp}
                <span class="px-2.5 py-1 rounded-lg bg-neutral-950 border border-neutral-800 text-neutral-300 text-xs font-medium">
                  {comp.name}
                </span>
              {/each}
            </div>
          </div>
        {/if}

        {#if show.spoken_languages && show.spoken_languages.length > 0}
          <div class="p-5 rounded-2xl bg-neutral-900 border border-neutral-800 space-y-2">
            <h2 class="text-xs font-semibold uppercase tracking-wider text-neutral-400">Audio & Languages</h2>
            <div class="flex flex-wrap gap-1.5 pt-1">
              {#each show.spoken_languages as lang}
                <span class="px-2.5 py-1 rounded-lg bg-neutral-950 border border-neutral-800 text-neutral-300 text-xs font-medium">
                  {lang}
                </span>
              {/each}
            </div>
          </div>
        {/if}
      </div>
    {/if}

    <!-- Personal Notes Editor -->
    <div class="p-6 rounded-2xl bg-neutral-900 border border-neutral-800">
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
          <h2 class="text-lg font-semibold text-neutral-100">Seasons</h2>
          <span class="text-xs text-neutral-400 font-mono">
            {show.seasons.length} seasons
          </span>
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {#each show.seasons as s}
            {@const watchedInSeason = watchedCountsBySeason[s.season_number] ?? 0}
            {@const isCompleted = s.episode_count > 0 && watchedInSeason >= s.episode_count}
            <a
              href="/tv/{show.tmdb_id}/season/{s.season_number}"
              class="group p-3.5 rounded-2xl bg-neutral-900 border border-neutral-800 hover:border-neutral-700 hover:-translate-y-1 transition-all duration-200 flex gap-4 shadow-md"
            >
              <!-- Season Poster -->
              {#if s.poster_path || show.poster_path}
                <img
                  src="https://image.tmdb.org/t/p/w300{s.poster_path || show.poster_path}"
                  alt={s.name}
                  class="w-20 sm:w-24 aspect-[2/3] rounded-xl object-cover border border-neutral-800 shrink-0 shadow-sm group-hover:shadow-indigo-500/10"
                  loading="lazy"
                />
              {:else}
                <div class="w-20 sm:w-24 aspect-[2/3] rounded-xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-[10px] text-neutral-600 shrink-0">
                  No Poster
                </div>
              {/if}

              <div class="flex-1 flex flex-col justify-between min-w-0">
                <div class="space-y-1.5">
                  <div class="flex items-start justify-between gap-2">
                    <h3 class="text-sm font-bold text-neutral-100 group-hover:text-indigo-300 transition-colors truncate">
                      {s.name}
                    </h3>
                    <span class="text-xs text-indigo-400 font-semibold shrink-0">View →</span>
                  </div>
                  <p class="text-[11px] text-neutral-400">
                    {s.episode_count} episodes {s.air_date ? `· ${s.air_date.slice(0, 4)}` : ''}
                  </p>

                  <!-- Season Community Ratings -->
                  <div class="flex flex-wrap items-center gap-2 pt-1">
                    {#if s.tmdb_vote_average != null && s.tmdb_vote_average > 0}
                      <div class="flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-neutral-950/80 border border-neutral-800 text-[11px]" title="TMDB Season Score">
                        <Icon name="tmdb" className="w-11 h-5 shrink-0" />
                        <span class="font-bold text-neutral-200">{s.tmdb_vote_average.toFixed(1)}</span>
                      </div>
                    {/if}
                    {#if s.imdb_rating != null && s.imdb_rating > 0}
                      <div class="flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-neutral-950/80 border border-neutral-800 text-[11px]" title="IMDb Average Episode Score">
                        <Icon name="imdb" className="w-11 h-5 shrink-0" />
                        <span class="font-bold text-neutral-200">{s.imdb_rating.toFixed(1)}</span>
                      </div>
                    {/if}
                  </div>
                </div>

                {#if s.episode_count > 0 && watchedInSeason > 0}
                  <div class="pt-2 border-t border-neutral-800/80">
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
        <h2 class="text-lg font-semibold text-neutral-100">Cast</h2>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each show.cast as c}
            <svelte:element
              this={c.id ? 'a' : 'div'}
              href={c.id ? `/actors/${c.id}` : undefined}
              class="group rounded-2xl bg-neutral-900/90 border border-neutral-800/80 hover:border-neutral-700 hover:shadow-xl hover:-translate-y-1 transition-all duration-300 overflow-hidden flex flex-col"
            >
              <div class="relative aspect-[3/4] bg-neutral-950 overflow-hidden">
                {#if c.profile_path}
                  <img
                    src="https://image.tmdb.org/t/p/w300{c.profile_path}"
                    alt={c.name}
                    class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500 ease-out"
                    loading="lazy"
                  />
                {:else}
                  <div class="w-full h-full flex items-center justify-center text-xs text-neutral-600">
                    No Photo
                  </div>
                {/if}
                <div class="absolute inset-0 bg-gradient-to-t from-neutral-950/80 via-transparent to-transparent pointer-events-none"></div>
              </div>
              <div class="p-3 flex-1 flex flex-col justify-between">
                <p class="text-xs sm:text-sm font-bold text-neutral-100 group-hover:text-indigo-400 transition-colors line-clamp-1">{c.name}</p>
                {#if c.character}
                  <p class="text-xs text-indigo-400/90 font-medium line-clamp-1 mt-0.5">{c.character}</p>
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
          <h2 class="text-lg font-semibold text-neutral-100">More Like This</h2>
          <span class="text-xs text-neutral-400 font-mono">{show.similar.length} shows</span>
        </div>
        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
          {#each show.similar as item (item.tmdb_id)}
            <MediaCard
              kind="tv"
              tmdbId={item.tmdb_id}
              title={item.title}
              releaseYear={item.release_year ?? null}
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
