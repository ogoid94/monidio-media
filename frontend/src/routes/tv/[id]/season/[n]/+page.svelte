<script lang="ts">
  import { page } from '$app/stores';
  import {
    api,
    type SeasonDetailResponse,
    type MediaTrackingStateResponse,
    type EpisodeItem
  } from '$lib/api';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import EpisodeScoreHeatmap from '$lib/components/tracking/EpisodeScoreHeatmap.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';

  let season: SeasonDetailResponse | null = null;
  let tracking: MediaTrackingStateResponse | null = null;
  let loading = true;
  let error: string | null = null;
  let markingSeason = false;
  let busyEps: Record<number, boolean> = {};

  const todayStr = new Date().toISOString().slice(0, 10);

  $: tmdbId = Number($page.params.id);
  $: seasonNumber = Number($page.params.n);
  $: if (tmdbId && !isNaN(seasonNumber)) {
    loadSeason(tmdbId, seasonNumber);
  }

  $: seasonRating = (tracking?.season_ratings ?? []).find(
    (r) => r.season_number === seasonNumber
  )?.rating ?? null;

  $: watchedCounts = (tracking?.watched_counts ?? []).reduce<Record<number, number>>((acc, c) => {
    if (c.season_number === seasonNumber && c.episode_number != null) {
      acc[c.episode_number] = c.count;
    }
    return acc;
  }, {});

  $: epRatings = (tracking?.episode_ratings ?? []).reduce<Record<number, number>>((acc, r) => {
    if (r.season_number === seasonNumber && r.episode_number != null) {
      acc[r.episode_number] = r.rating;
    }
    return acc;
  }, {});

  $: watchedEpisodeCount = season?.episodes?.filter(
    (ep) => (watchedCounts[ep.episode_number] ?? 0) > 0
  ).length ?? 0;

  $: isAllWatched = season?.episodes && season.episodes.length > 0 && watchedEpisodeCount === season.episodes.length;

  function isReleased(airDate: string | null | undefined): boolean {
    if (!airDate) return false;
    return airDate <= todayStr;
  }

  function getDaysUntil(airDate: string | null | undefined): number | null {
    if (!airDate) return null;
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const target = new Date(airDate.slice(0, 10) + 'T00:00:00');
    if (isNaN(target.getTime())) return null;
    const diff = target.getTime() - today.getTime();
    const days = Math.ceil(diff / (1000 * 60 * 60 * 24));
    return days >= 0 ? days : null;
  }

  $: firstUnreleasedEpNum = (season?.episodes ?? []).find(
    (ep) => !isReleased(ep.air_date)
  )?.episode_number ?? null;

  async function loadSeason(id: number, sNum: number) {
    loading = true;
    error = null;
    const { data, error: apiErr } = await api.GET('/api/v1/tv/{tmdb_id}/season/{season_number}', {
      params: {
        path: {
          tmdb_id: id,
          season_number: sNum
        }
      }
    });
    if (apiErr || !data) {
      error = 'Season details not found.';
      season = null;
    } else {
      season = data;
      await loadTracking(season.media_id);
    }
    loading = false;
  }

  async function loadTracking(mediaId: string) {
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: mediaId } }
    });
    if (data) {
      tracking = data;
      syncMediaStatusInDiscoverState({
        mediaId,
        tmdbId,
        status: data.library_entry?.status ?? null
      });
    }
  }

  let unwatchingSeason = false;

  async function markSeasonWatched() {
    if (!season?.episodes || !season.media_id) return;
    markingSeason = true;
    try {
      const unwatched = season.episodes.filter(
        (ep) => (watchedCounts[ep.episode_number] ?? 0) === 0 && isReleased(ep.air_date)
      );
      const toMark =
        unwatched.length > 0
          ? unwatched
          : season.episodes.filter((ep) => isReleased(ep.air_date));
      if (toMark.length > 0) {
        await api.POST('/api/v1/watch-events/bulk', {
          body: {
            items: toMark.map((ep) => ({
              media_id: season!.media_id,
              season_number: season!.season_number,
              episode_number: ep.episode_number
            }))
          }
        });
      }
      await loadTracking(season.media_id);
    } finally {
      markingSeason = false;
    }
  }

  async function unwatchSeason() {
    if (!season?.episodes || !season.media_id) return;
    unwatchingSeason = true;
    try {
      await api.POST('/api/v1/watch-events/unwatch', {
        body: {
          media_id: season.media_id,
          season_number: season.season_number,
          episode_numbers: season.episodes.map((ep) => ep.episode_number)
        }
      });
      await loadTracking(season.media_id);
    } finally {
      unwatchingSeason = false;
    }
  }

  async function unwatchEpisode(epNum: number) {
    if (!season?.media_id) return;
    busyEps = { ...busyEps, [epNum]: true };
    try {
      await api.POST('/api/v1/watch-events/unwatch', {
        body: {
          media_id: season.media_id,
          season_number: season.season_number,
          episode_number: epNum
        }
      });
      await loadTracking(season.media_id);
    } finally {
      busyEps = { ...busyEps, [epNum]: false };
    }
  }

  async function logEpisodeWatch(epNum: number) {
    if (!season?.media_id) return;
    busyEps = { ...busyEps, [epNum]: true };
    try {
      await api.POST('/api/v1/watch-events', {
        body: {
          media_id: season.media_id,
          season_number: season.season_number,
          episode_number: epNum
        }
      });
      await loadTracking(season.media_id);
    } finally {
      busyEps = { ...busyEps, [epNum]: false };
    }
  }

  function scrollToEpisode(epNum: number) {
    const el = document.getElementById(`episode-${epNum}`);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      el.classList.add('ring-2', 'ring-indigo-500');
      setTimeout(() => el.classList.remove('ring-2', 'ring-indigo-500'), 2000);
    }
  }
</script>

<svelte:head>
  <title>{season ? `${season.show_name} — ${season.name} — Monidio Media` : 'Season Details — Monidio Media'}</title>
</svelte:head>

<div class="mb-4">
  <a
    href="/tv/{tmdbId}"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-neutral-400 hover:text-neutral-200 transition-colors"
  >
    <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
      <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7" />
    </svg>
    Back to {season ? season.show_name : 'Series'}
  </a>
</div>

{#if loading}
  <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-sm text-neutral-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-500 border-t-transparent rounded-full animate-spin"></div>
    <span>Loading season episodes...</span>
  </div>
{:else if error || !season}
  <div class="p-8 rounded-2xl bg-rose-950/20 border border-rose-900/40 text-center text-sm text-rose-300">
    {error ?? 'Season not found.'}
  </div>
{:else}
  <article class="space-y-8">
    <!-- Season Hero Card (with Wide Epic Landscape Backdrop & Bottom Blur) -->
    <div class="relative -mx-4 md:-mx-4 rounded-none sm:rounded-3xl border-y sm:border border-neutral-800/80 bg-neutral-900 shadow-2xl">
      {#if season.backdrop_path}
        <div class="absolute inset-0 z-0 overflow-hidden sm:rounded-3xl pointer-events-none">
          <img
            src="https://image.tmdb.org/t/p/original{season.backdrop_path}"
            alt=""
            class="w-full h-full object-cover object-center opacity-45 scale-105"
          />
          <div class="absolute inset-0 bg-gradient-to-r from-neutral-950/90 via-neutral-900/65 to-neutral-900/40"></div>
          <div class="absolute inset-x-0 bottom-0 h-2/5 bg-gradient-to-t from-neutral-900 via-neutral-900/90 to-transparent backdrop-blur-md"></div>
        </div>
      {/if}

      <div class="relative z-10 p-6 md:p-8 flex flex-col md:flex-row gap-6">
        {#if season.poster_path}
          <img
            src="https://image.tmdb.org/t/p/w300{season.poster_path}"
            alt={season.name}
            class="w-36 md:w-44 rounded-2xl object-cover self-center md:self-start border border-neutral-700/60 shadow-2xl"
          />
        {:else}
          <div class="w-36 md:w-44 aspect-[2/3] rounded-2xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 self-center md:self-start">
            S{season.season_number}
          </div>
        {/if}

        <div class="flex-1 space-y-4">
          <div>
            <a
              href="/tv/{season.tmdb_id}"
              class="text-xs font-semibold uppercase tracking-wider text-indigo-400 hover:text-indigo-300 transition-colors"
            >
              ← {season.show_name}
            </a>
            <h1 class="text-2xl md:text-3xl font-bold text-neutral-100 mt-1">
              {season.name || `Season ${season.season_number}`}
            </h1>
            <p class="text-xs text-neutral-400 mt-1">
              {#if season.air_date}Premiered {season.air_date} · {/if}
              {season.episodes?.length ?? 0} Episodes
            </p>
          </div>

          <!-- Season Progress Bar -->
          {#if season.episodes && season.episodes.length > 0}
            <div class="max-w-md pt-1">
              <ProgressBar
                current={watchedEpisodeCount}
                total={season.episodes.length}
                status={isAllWatched ? 'completed' : 'watching'}
                showText={true}
              />
            </div>
          {/if}

          <!-- Controls: Mark Season as Watched + Season Rating + Reddit Season Link -->
          <div class="p-4 rounded-xl bg-neutral-950/80 backdrop-blur-md border border-neutral-800 flex flex-wrap items-center gap-4">
            <button
              type="button"
              disabled={markingSeason}
              on:click={markSeasonWatched}
              class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm flex items-center gap-2 disabled:opacity-50 {isAllWatched
                ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200 border border-neutral-700'
                : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
            >
              {#if markingSeason}
                <span class="animate-spin text-xs">⟳</span>
                <span>Marking...</span>
              {:else if isAllWatched}
                <span class="text-emerald-400 font-bold">✓</span>
                <span>Season Watched (+ Rewatch All)</span>
              {:else}
                <span class="font-bold">✓</span>
                <span>Mark Season as Watched ({season.episodes ? season.episodes.length - watchedEpisodeCount : 0} left)</span>
              {/if}
            </button>

            {#if watchedEpisodeCount > 0}
              <button
                type="button"
                disabled={unwatchingSeason}
                on:click={unwatchSeason}
                class="px-3.5 py-2 rounded-xl text-xs font-semibold bg-rose-950/40 hover:bg-rose-900/50 border border-rose-800/50 text-rose-300 transition-colors disabled:opacity-50"
              >
                {unwatchingSeason ? 'Unwatching...' : 'Unwatch Season'}
              </button>
            {/if}

            <RatingInput
              mediaId={season.media_id}
              seasonNumber={season.season_number}
              rating={seasonRating}
              label="Season Rating"
              on:change={() => season && loadTracking(season.media_id)}
            />

            <a
              href={`https://www.google.com/search?q=${encodeURIComponent(`${season.show_name} season ${season.season_number} reddit`)}`}
              target="_blank"
              rel="noopener noreferrer"
              title="Search Reddit discussions on Google"
              class="px-3.5 py-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-orange-500/50 text-neutral-300 hover:text-orange-400 text-xs font-semibold flex items-center gap-2 transition-colors shadow-sm ml-auto"
            >
              <Icon name="reddit" className="w-4 h-4 text-[#FF4500]" />
              <span>Reddit Season</span>
            </a>
          </div>
        </div>
      </div>
    </div>

    <!-- Episode Score Heatmap -->
    {#if season.episodes && season.episodes.length > 0}
      <EpisodeScoreHeatmap
        episodes={season.episodes}
        on:select={(e) => scrollToEpisode(e.detail)}
      />
    {/if}

    <!-- Episodes Detailed List with Distinct Released vs Unreleased Styling -->
    <div class="space-y-4">
      <div class="flex items-center justify-between">
        <div>
          <h2 class="text-lg font-semibold text-neutral-100">Episode Details</h2>
          <p class="text-xs text-neutral-400">
            Ratings, overview, countdowns, and tracking status per episode
          </p>
        </div>
      </div>

      {#if season.episodes && season.episodes.length > 0}
        <div class="space-y-3">
          {#each season.episodes as ep}
            {@const count = watchedCounts[ep.episode_number] ?? 0}
            {@const isWatched = count > 0}
            {@const released = isReleased(ep.air_date)}
            {@const isFirstUnreleased = ep.episode_number === firstUnreleasedEpNum}
            {@const daysLeft = isFirstUnreleased ? getDaysUntil(ep.air_date) : null}

            <div
              id={`episode-${ep.episode_number}`}
              class="p-4 rounded-2xl border transition-all duration-200 flex flex-col md:flex-row gap-5
                {released
                  ? isWatched
                    ? 'border-neutral-800 bg-neutral-900/95'
                    : 'border-neutral-800/80 bg-neutral-900'
                  : 'border-dashed border-neutral-800 bg-neutral-950/60 opacity-80'}"
            >
              {#if ep.still_path}
                <div class="relative w-full md:w-52 aspect-video rounded-xl overflow-hidden border border-neutral-800 flex-shrink-0">
                  <img
                    src="https://image.tmdb.org/t/p/w300{ep.still_path}"
                    alt={ep.name}
                    class="w-full h-full object-cover {released ? '' : 'filter grayscale opacity-60'}"
                  />
                  {#if !released}
                    <div class="absolute inset-0 bg-black/40 flex items-center justify-center">
                      <span class="text-[10px] font-semibold text-neutral-300 uppercase tracking-wider bg-black/60 px-2 py-1 rounded">
                        Unreleased
                      </span>
                    </div>
                  {/if}
                </div>
              {:else}
                <div class="w-full md:w-52 aspect-video rounded-xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 flex-shrink-0">
                  Ep {ep.episode_number}
                </div>
              {/if}

              <div class="flex-1 flex flex-col justify-between space-y-3">
                <div class="space-y-1.5">
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <div class="flex items-center gap-2 flex-wrap">
                      <h3 class="text-sm font-semibold {released ? 'text-neutral-100' : 'text-neutral-400'}">
                        <span class="text-indigo-400 font-mono">E{ep.episode_number}</span> · {ep.name}
                      </h3>

                      <!-- Countdown badge only for the first unreleased episode -->
                      {#if isFirstUnreleased && daysLeft !== null}
                        <span class="px-2.5 py-0.5 rounded-full bg-indigo-500/20 border border-indigo-500/40 text-indigo-300 text-xs font-semibold animate-pulse">
                          {#if daysLeft === 0}
                            Releases today
                          {:else if daysLeft === 1}
                            Releases tomorrow
                          {:else}
                            Releases in {daysLeft} days
                          {/if}
                        </span>
                      {:else if !released}
                        <span class="px-2 py-0.5 rounded-full bg-neutral-800 border border-neutral-700 text-neutral-400 text-[10px] font-medium">
                          Unreleased
                        </span>
                      {/if}
                    </div>

                    <!-- Episode Scores (TMDB & IMDb) -->
                    {#if released}
                      <div class="flex items-center gap-2">
                        {#if ep.tmdb_vote_average != null}
                          <div class="flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-neutral-950/80 border border-neutral-800 text-[11px]" title="TMDB Episode Score">
                            <Icon name="tmdb" className="w-9 h-4 shrink-0" />
                            <span class="font-bold text-neutral-200">{ep.tmdb_vote_average.toFixed(1)}</span>
                          </div>
                        {/if}
                        {#if ep.imdb_rating != null}
                          <div class="flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-neutral-950/80 border border-neutral-800 text-[11px]" title="IMDb Episode Score">
                            <Icon name="imdb" className="w-9 h-4 shrink-0" />
                            <span class="font-bold text-neutral-200">{ep.imdb_rating.toFixed(1)}</span>
                            {#if ep.imdb_votes}
                              <span class="text-[10px] text-neutral-400">({ep.imdb_votes.toLocaleString()})</span>
                            {/if}
                          </div>
                        {/if}
                      </div>
                    {/if}
                  </div>

                  <p class="text-[11px] text-neutral-400">
                    {#if ep.air_date}{ep.air_date}{/if}
                    {#if ep.runtime} · {ep.runtime} min{/if}
                  </p>

                  {#if ep.overview}
                    <p class="text-xs text-neutral-300 leading-relaxed line-clamp-3 md:line-clamp-none">
                      {ep.overview}
                    </p>
                  {/if}
                </div>

                <!-- Episode Tracking, Reddit & Personal Rating Row (disabled for unreleased) -->
                {#if released}
                  <div class="pt-2 border-t border-neutral-800/70 flex flex-wrap items-center justify-between gap-3">
                    <div class="flex items-center gap-2.5">
                      <button
                        type="button"
                        disabled={busyEps[ep.episode_number]}
                        on:click={() => logEpisodeWatch(ep.episode_number)}
                        class="px-3.5 py-1.5 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 {isWatched
                          ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200 border border-neutral-700'
                          : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
                      >
                        {busyEps[ep.episode_number] ? '...' : isWatched ? `+ Rewatch (${count}×)` : 'Mark Watched'}
                      </button>

                      {#if isWatched}
                        <span class="px-2 py-0.5 rounded-full text-[11px] font-medium bg-emerald-950/60 border border-emerald-800/50 text-emerald-400">
                          Watched
                        </span>
                        <button
                          type="button"
                          disabled={busyEps[ep.episode_number]}
                          on:click={() => unwatchEpisode(ep.episode_number)}
                          class="px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-rose-950/40 hover:bg-rose-900/50 border border-rose-800/50 text-rose-300 transition-colors disabled:opacity-50"
                        >
                          Unwatch
                        </button>
                      {/if}

                      <a
                        href={`https://www.google.com/search?q=${encodeURIComponent(`${season.show_name} season ${season.season_number} episode ${ep.episode_number} reddit`)}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        title="Search Reddit episode discussion on Google"
                        class="p-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-orange-500/50 text-neutral-400 hover:text-orange-400 transition-colors shadow-sm"
                      >
                        <Icon name="reddit" className="w-3.5 h-3.5 text-[#FF4500]" />
                      </a>
                    </div>

                    <RatingInput
                      mediaId={season.media_id}
                      seasonNumber={season.season_number}
                      episodeNumber={ep.episode_number}
                      rating={epRatings[ep.episode_number] ?? null}
                      label="Score"
                      on:change={() => season && loadTracking(season.media_id)}
                    />
                  </div>
                {:else}
                  <div class="pt-2 border-t border-neutral-800/50 text-[11px] text-neutral-500 italic">
                    Airs on {ep.air_date ?? 'a future date'} — tracking available upon release
                  </div>
                {/if}
              </div>
            </div>
          {/each}
        </div>
      {:else}
        <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-xs text-neutral-500">
          No episode details available for this season.
        </div>
      {/if}
    </div>
  </article>
{/if}
