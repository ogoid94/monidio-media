<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type SeasonDetailResponse,
    type MediaTrackingStateResponse
  } from '$lib/api';
  import { tilt } from '$lib/actions/tilt';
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
    const { data, error: apiErr, response } = await api.GET('/api/v1/tv/{tmdb_id}/season/{season_number}', {
      params: {
        path: {
          tmdb_id: id,
          season_number: sNum
        }
      }
    });
    const redirectedAnilistId =
      response?.headers?.get('x-anilist-id') ||
      (data as any)?.anilist_id ||
      response?.url?.match(/\/anime\/(\d+)/)?.[1];
    if (redirectedAnilistId) {
      goto(`/anime/${redirectedAnilistId}/season/${sNum}`, { replaceState: true });
      return;
    }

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
    class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-slate-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back to {season ? season.show_name : 'Series'}
  </a>
</div>

{#if loading}
  <div class="glass-card p-8 text-center text-sm text-slate-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-400 border-t-transparent rounded-full animate-spin"></div>
    <span>Loading season episodes...</span>
  </div>
{:else if error || !season}
  <div class="glass-card p-8 border-rose-400/30 text-center text-sm text-rose-300">
    {error ?? 'Season not found.'}
  </div>
{:else}
  <article class="space-y-7">
    <!-- Season Hero Card -->
    <div class="glass-card relative z-20 overflow-visible p-6 md:p-7">
      {#if season.backdrop_path}
        <div class="absolute inset-0 rounded-[20px] overflow-hidden pointer-events-none z-0">
          <img
            src="https://image.tmdb.org/t/p/original{season.backdrop_path}"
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

      <div class="relative z-10 flex flex-col md:flex-row gap-6">
        <!-- Interactive 3D Tilt Poster -->
        <div
          use:tilt
          class="w-36 md:w-44 aspect-[2/3] rounded-[16px] overflow-hidden border border-white/15 shadow-2xl shrink-0 relative self-center md:self-start bg-[#080a12]"
        >
          {#if season.poster_path}
            <img
              src="https://image.tmdb.org/t/p/w300{season.poster_path}"
              alt={season.name}
              class="w-full h-full object-cover select-none"
            />
          {:else}
            <div class="w-full h-full flex items-center justify-center text-xs font-mono text-slate-500">
              S{season.season_number}
            </div>
          {/if}
        </div>

        <div class="flex-1 min-w-0 space-y-4">
          <div>
            <a
              href="/tv/{season.tmdb_id}"
              class="bento-label !text-indigo-300 hover:!text-indigo-200 transition-colors"
            >
              ← {season.show_name}
            </a>
            <h1 class="text-2xl md:text-3xl font-extrabold text-white mt-1 tracking-tight">
              {season.name || `Season ${season.season_number}`}
            </h1>
            <p class="text-xs font-mono text-slate-400 mt-1">
              {#if season.air_date}Premiered {season.air_date} · {/if}
              {season.episodes?.length ?? 0} Episodes
            </p>
          </div>

          <!-- Season Progress Bar -->
          {#if season.episodes && season.episodes.length > 0}
            <div class="max-w-md glass-inset p-3">
              <ProgressBar
                current={watchedEpisodeCount}
                total={season.episodes.length}
                status={isAllWatched ? 'completed' : 'watching'}
                showText={true}
              />
            </div>
          {/if}

          <!-- Inset Tracker Control Bar -->
          <div class="relative z-30 p-2.5 glass-inset flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              disabled={markingSeason}
              on:click={markSeasonWatched}
              class={isAllWatched ? 'glass-control' : 'btn-primary-action'}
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
                class="glass-control !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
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
              title="Search Reddit discussions"
              aria-label="Search Reddit discussions"
              class="glass-control !w-9 !px-0 hover:!border-orange-400/50 sm:ml-auto"
            >
              <Icon name="reddit" className="w-4 h-4 text-[#FF4500]" />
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

    <!-- Episodes Detailed List -->
    <div class="space-y-4">
      <div class="flex items-center justify-between">
        <div>
          <h2 class="text-lg font-semibold text-white">Episode Details</h2>
          <p class="text-xs text-slate-400">
            Ratings, overview, countdowns, and tracking status per episode
          </p>
        </div>
      </div>

      {#if season.episodes && season.episodes.length > 0}
        <div class="space-y-3">
          {#each season.episodes as ep (ep.episode_number)}
            {@const count = watchedCounts[ep.episode_number] ?? 0}
            {@const isWatched = count > 0}
            {@const released = isReleased(ep.air_date)}
            {@const isFirstUnreleased = ep.episode_number === firstUnreleasedEpNum}
            {@const daysLeft = isFirstUnreleased ? getDaysUntil(ep.air_date) : null}

            <div
              id={`episode-${ep.episode_number}`}
              class="glass-card relative focus-within:z-30 p-4 transition-all duration-200 flex flex-col md:flex-row gap-5 {released
                ? isWatched
                  ? '!border-emerald-400/25'
                  : ''
                : '!border-dashed opacity-75'}"
            >
              {#if ep.still_path}
                <div class="relative w-full md:w-52 aspect-video rounded-[12px] overflow-hidden border border-white/10 shrink-0 bg-[#080a12]">
                  <img
                    src="https://image.tmdb.org/t/p/w300{ep.still_path}"
                    alt={ep.name}
                    class="w-full h-full object-cover {released ? '' : 'filter grayscale opacity-60'}"
                  />
                  {#if !released}
                    <div class="absolute inset-0 bg-black/50 flex items-center justify-center">
                      <span class="text-[10px] font-semibold text-slate-200 uppercase tracking-wider bg-black/70 px-2 py-1 rounded-[6px] border border-white/15">
                        Unreleased
                      </span>
                    </div>
                  {/if}
                </div>
              {:else}
                <div class="w-full md:w-52 aspect-video rounded-[12px] bg-[#080a12] border border-white/10 flex items-center justify-center text-xs font-mono text-slate-500 shrink-0">
                  Ep {ep.episode_number}
                </div>
              {/if}

              <div class="flex-1 flex flex-col justify-between space-y-3">
                <div class="space-y-1.5">
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <div class="flex items-center gap-2 flex-wrap">
                      <h3 class="text-sm font-semibold {released ? 'text-white' : 'text-slate-400'}">
                        <span class="text-indigo-300 font-mono">E{ep.episode_number}</span> · {ep.name}
                      </h3>

                      {#if isWatched}
                        <span class="px-2 py-0.5 rounded-[6px] bg-emerald-500/15 border border-emerald-400/30 text-emerald-300 text-[10px] font-mono font-semibold">
                          {count > 1 ? `✓ ${count}×` : '✓ Watched'}
                        </span>
                      {/if}

                      {#if isFirstUnreleased && daysLeft !== null}
                        <span class="px-2.5 py-0.5 rounded-full bg-indigo-500/20 border border-indigo-400/40 text-indigo-300 text-xs font-semibold animate-pulse">
                          {#if daysLeft === 0}
                            Releases today
                          {:else if daysLeft === 1}
                            Releases tomorrow
                          {:else}
                            Releases in {daysLeft} days
                          {/if}
                        </span>
                      {:else if !released}
                        <span class="meta-chip !text-[10px] !text-slate-400">
                          Unreleased
                        </span>
                      {/if}
                    </div>

                    <!-- Episode Scores (TMDB & IMDb) -->
                    {#if released}
                      <div class="flex items-center gap-2">
                        {#if ep.tmdb_vote_average != null}
                          <div class="meta-chip !font-mono" title="TMDB Episode Score">
                            <Icon name="tmdb" className="w-9 h-4 shrink-0" />
                            <span class="font-bold text-slate-100">{ep.tmdb_vote_average.toFixed(1)}</span>
                          </div>
                        {/if}
                        {#if ep.imdb_rating != null}
                          <div class="meta-chip !font-mono" title="IMDb Episode Score">
                            <Icon name="imdb" className="w-9 h-4 shrink-0" />
                            <span class="font-bold text-slate-100">{ep.imdb_rating.toFixed(1)}</span>
                            {#if ep.imdb_votes}
                              <span class="text-[10px] text-slate-400">({ep.imdb_votes.toLocaleString()})</span>
                            {/if}
                          </div>
                        {/if}
                      </div>
                    {/if}
                  </div>

                  <p class="text-[11px] font-mono text-slate-400">
                    {#if ep.air_date}{ep.air_date}{/if}
                    {#if ep.runtime} · {ep.runtime} min{/if}
                  </p>

                  {#if ep.overview}
                    <p class="text-xs text-slate-300 leading-relaxed line-clamp-3 md:line-clamp-none">
                      {ep.overview}
                    </p>
                  {/if}
                </div>

                <!-- Episode Tracking, Reddit & Personal Rating Row -->
                {#if released}
                  <div class="pt-2.5 border-t border-white/[0.08] flex flex-wrap items-center justify-between gap-3">
                    <div class="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={busyEps[ep.episode_number]}
                        on:click={() => logEpisodeWatch(ep.episode_number)}
                        class={isWatched ? 'glass-control !h-8' : 'btn-primary-action !h-8'}
                      >
                        {busyEps[ep.episode_number] ? '...' : isWatched ? `+ Rewatch (${count}×)` : 'Mark Watched'}
                      </button>

                      {#if isWatched}
                        <button
                          type="button"
                          disabled={busyEps[ep.episode_number]}
                          on:click={() => unwatchEpisode(ep.episode_number)}
                          class="glass-control !h-8 !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
                        >
                          Unwatch
                        </button>
                      {/if}

                      <a
                        href={`https://www.google.com/search?q=${encodeURIComponent(`${season.show_name} season ${season.season_number} episode ${ep.episode_number} reddit`)}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        title="Search Reddit episode discussion on Google"
                        class="glass-control !h-8 !w-8 !px-0 hover:!border-orange-400/50"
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
                  <div class="pt-2 border-t border-white/[0.06] text-[11px] text-slate-500 italic">
                    Airs on {ep.air_date ?? 'a future date'} — tracking available upon release
                  </div>
                {/if}
              </div>
            </div>
          {/each}
        </div>
      {:else}
        <div class="glass-card p-8 text-center text-xs text-slate-500">
          No episode details available for this season.
        </div>
      {/if}
    </div>
  </article>
{/if}
