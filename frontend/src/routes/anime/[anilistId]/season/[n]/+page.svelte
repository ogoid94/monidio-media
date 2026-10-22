<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import {
    api,
    type AnimeDetailResponse,
    type AnimeTmdbComparisonResponse,
    type ComparisonSeasonPartItem,
    type EpisodeItem,
    type EpisodeRangeSpan,
    type MappedEpisodeRef,
    type MediaTrackingStateResponse,
    type TmdbEpisodeComparisonItem
  } from '$lib/api';
  import { tilt } from '$lib/actions/tilt';
  import RatingInput from '$lib/components/tracking/RatingInput.svelte';
  import EpisodeScoreHeatmap from '$lib/components/tracking/EpisodeScoreHeatmap.svelte';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';

  let anime: AnimeDetailResponse | null = null;
  let comparison: AnimeTmdbComparisonResponse | null = null;
  let trackingByMediaId: Record<string, MediaTrackingStateResponse> = {};
  let loading = true;
  let error: string | null = null;
  let markingSeason = false;
  let busyKeys: Record<string, boolean> = {};
  let lastLoadedKey = '';

  const todayStr = new Date().toISOString().slice(0, 10);

  $: anilistId = Number($page.params.anilistId);
  $: seasonNumber = Number($page.params.n);
  $: partParam = $page.url.searchParams.get('part');
  $: selectedPartAnilistId = partParam && !isNaN(Number(partParam)) ? Number(partParam) : null;
  $: preferredTmdbParam = $page.url.searchParams.get('tmdb_id');
  $: preferredTmdbId =
    preferredTmdbParam && !isNaN(Number(preferredTmdbParam)) ? Number(preferredTmdbParam) : null;

  // Guard with loadKey so toggling ?part= never triggers a network reload
  $: loadKey = `${anilistId}:${seasonNumber}:${preferredTmdbId ?? ''}`;
  $: if (anilistId && !isNaN(seasonNumber) && loadKey !== lastLoadedKey) {
    lastLoadedKey = loadKey;
    loadAnimeSeason(anilistId, seasonNumber, preferredTmdbId);
  }

  function isReleased(airDate: string | null | undefined): boolean {
    if (!airDate) return true;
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

  function formatPosterUrl(path: string | null | undefined): string | null {
    if (!path) return null;
    return path.startsWith('http') ? path : `https://image.tmdb.org/t/p/w300${path}`;
  }

  function formatBackdropUrl(path: string | null | undefined): string | null {
    if (!path) return null;
    return path.startsWith('http') ? path : `https://image.tmdb.org/t/p/original${path}`;
  }

  function formatEpisodeSpans(spans?: EpisodeRangeSpan[] | null, prefix = 'Episodes'): string {
    if (!spans || spans.length === 0) return 'Unmapped';
    const body = spans
      .map((s) =>
        s.end === null || s.end === undefined
          ? `${s.start}+`
          : s.start === s.end
            ? `${s.start}`
            : `${s.start}–${s.end}`
      )
      .join(', ');
    return prefix ? `${prefix} ${body}` : body;
  }

  function episodeInSpans(epNum: number, spans?: EpisodeRangeSpan[] | null): boolean {
    if (!spans || spans.length === 0) return false;
    return spans.some((s) => epNum >= s.start && (s.end == null || epNum <= s.end));
  }

  function getShortPartTitle(part: ComparisonSeasonPartItem | null | undefined): string {
    if (!part) return '';
    const raw = (part.display_title || part.part_label || '').trim();
    const baseShow = (comparison?.show_metadata?.name || anime?.display_title || '').trim();
    let shortened = raw;
    if (
      baseShow &&
      shortened.toLowerCase().startsWith(baseShow.toLowerCase()) &&
      shortened.length > baseShow.length
    ) {
      shortened = shortened.slice(baseShow.length).replace(/^[\s:\-–—·]+/, '').trim();
    }
    const colonIdx = shortened.indexOf(':');
    if (colonIdx !== -1 && /^part\s+[ivx\d]+$/i.test(shortened.slice(0, colonIdx).trim())) {
      const afterColon = shortened.slice(colonIdx + 1).trim();
      if (afterColon) shortened = afterColon;
    }
    return shortened || part.part_label || raw;
  }

  async function loadAnimeSeason(aid: number, sNum: number, tmdbId: number | null) {
    loading = true;
    error = null;
    try {
      const [animeRes, compRes] = await Promise.all([
        api.GET('/api/v1/anime/{anilist_id}', {
          params: { path: { anilist_id: aid } }
        }),
        api.GET('/api/v1/anime/{anilist_id}/tmdb-comparison', {
          params: {
            path: { anilist_id: aid },
            query: tmdbId ? { tmdb_id: tmdbId } : undefined
          }
        })
      ]);

      if (animeRes.error || !animeRes.data) {
        error = 'Anime entry not found.';
        anime = null;
        comparison = null;
        return;
      }

      anime = animeRes.data;
      comparison = compRes.data ?? null;

      await loadAllSeasonTracking();
    } catch (e: unknown) {
      error = e instanceof Error ? e.message : 'Failed to load anime season details.';
    } finally {
      loading = false;
    }
  }

  function resolveMediaIdForAnilist(aid: number, explicitMediaId?: string | null): string | null {
    if (explicitMediaId) return explicitMediaId;
    const fromPart = seasonParts.find((p) => p.anilist_id === aid)?.media_id;
    if (fromPart) return fromPart;
    const fromEntry = (comparison?.anime_entries ?? []).find((e) => e.anilist_id === aid)?.media_id;
    if (fromEntry) return fromEntry;
    if (anime && anime.anilist_id === aid) return anime.media_id;
    return null;
  }

  async function loadAllSeasonTracking() {
    const mediaIds = new Set<string>();
    if (anime?.media_id) mediaIds.add(anime.media_id);

    for (const mSeason of comparison?.main_seasons ?? []) {
      if (mSeason.season_number === seasonNumber) {
        for (const p of mSeason.parts ?? []) {
          if (p.media_id) mediaIds.add(p.media_id);
        }
        for (const ep of mSeason.episodes ?? []) {
          for (const ref of ep.mapped_anilist_episodes ?? []) {
            if (ref.media_id) mediaIds.add(ref.media_id);
          }
        }
      }
    }

    if (seasonNumber === 0 && comparison?.specials_season) {
      for (const p of comparison.specials_season.parts ?? []) {
        if (p.media_id) mediaIds.add(p.media_id);
      }
      for (const ep of comparison.specials_season.episodes ?? []) {
        for (const ref of ep.mapped_anilist_episodes ?? []) {
          if (ref.media_id) mediaIds.add(ref.media_id);
        }
      }
    }

    for (const entry of comparison?.anime_entries ?? []) {
      if (entry.media_id) mediaIds.add(entry.media_id);
    }

    const entries = await Promise.all(
      Array.from(mediaIds).map(async (mid) => {
        const { data } = await api.GET('/api/v1/tracking/{media_id}', {
          params: { path: { media_id: mid } }
        });
        return [mid, data] as const;
      })
    );

    const nextMap: Record<string, MediaTrackingStateResponse> = {};
    for (const [mid, data] of entries) {
      if (data) nextMap[mid] = data;
    }
    trackingByMediaId = nextMap;
  }

  async function refreshTrackingForMedia(mediaId: string) {
    const { data } = await api.GET('/api/v1/tracking/{media_id}', {
      params: { path: { media_id: mediaId } }
    });
    if (data) {
      trackingByMediaId = {
        ...trackingByMediaId,
        [mediaId]: data
      };
      syncMediaStatusInDiscoverState({
        mediaId,
        status: data.library_entry?.status ?? null
      });
    }
  }

  $: mainSeason =
    seasonNumber > 0
      ? (comparison?.main_seasons ?? []).find((s) => s.season_number === seasonNumber) ?? null
      : null;

  $: specialsSeason = seasonNumber === 0 ? (comparison?.specials_season ?? null) : null;

  $: isUnmappedFallback =
    !mainSeason &&
    !specialsSeason &&
    seasonNumber === 1 &&
    (comparison?.main_seasons ?? []).length === 0 &&
    anime !== null;

  $: seasonParts = ((): ComparisonSeasonPartItem[] => {
    if (mainSeason) return mainSeason.parts ?? [];
    if (specialsSeason) return specialsSeason.parts ?? [];
    if (isUnmappedFallback && anime) {
      const total = anime.episodes ?? 12;
      return [
        {
          anilist_id: anime.anilist_id,
          media_id: anime.media_id,
          part_label: 'Season 1',
          display_title: anime.display_title,
          tmdb_episode_spans: [{ start: 1, end: total }],
          anilist_episode_spans: [{ start: 1, end: total }],
          episode_count: total,
          mal_score: anime.mal_score ?? null,
          anilist_score: anime.anilist_average_score ?? null,
          mal_url: anime.mal_url ?? null,
          anilist_url: anime.anilist_url,
          is_focal: true,
          is_conflicting: false,
          episodes_watched: 0,
          library_status: null
        }
      ];
    }
    return [];
  })();

  $: allSeasonEpisodes = ((): TmdbEpisodeComparisonItem[] => {
    if (mainSeason && (mainSeason.episodes ?? []).length > 0) {
      return mainSeason.episodes ?? [];
    }
    if (specialsSeason && (specialsSeason.episodes ?? []).length > 0) {
      return specialsSeason.episodes ?? [];
    }
    if (isUnmappedFallback && anime) {
      const focalWatched = trackingByMediaId[anime.media_id]?.watched_counts ?? [];
      const maxWatched = focalWatched.reduce(
        (max, c) => Math.max(max, c.episode_number ?? 0),
        0
      );
      const total = anime.episodes ?? Math.max(maxWatched, 12);
      return Array.from({ length: total }, (_, idx) => {
        const epNum = idx + 1;
        return {
          season_number: 1,
          episode_number: epNum,
          name: `Episode ${epNum}`,
          overview: null,
          air_date: null,
          runtime: anime?.duration_min ?? null,
          still_path: null,
          vote_average: null,
          tmdb_vote_average: null,
          imdb_rating: null,
          imdb_votes: null,
          is_mapped: true,
          is_conflicting: false,
          fallback_media_id: anime!.media_id,
          mapped_anilist_episodes: [
            {
              anilist_id: anime!.anilist_id,
              season_number: null,
              episode_number: epNum,
              media_id: anime!.media_id,
              display_title: anime!.display_title
            }
          ]
        };
      });
    }
    return [];
  })();

  $: activePart =
    selectedPartAnilistId != null
      ? seasonParts.find((p) => p.anilist_id === selectedPartAnilistId) ?? null
      : null;

  $: displayedEpisodes = ((): TmdbEpisodeComparisonItem[] => {
    if (!activePart) return allSeasonEpisodes;
    return allSeasonEpisodes.filter(
      (ep) =>
        (ep.mapped_anilist_episodes ?? []).some((m) => m.anilist_id === activePart.anilist_id) ||
        episodeInSpans(ep.episode_number, activePart.tmdb_episode_spans)
    );
  })();

  $: heatmapEpisodes = displayedEpisodes as unknown as EpisodeItem[];

  $: seasonName = mainSeason
    ? mainSeason.name
    : specialsSeason
      ? specialsSeason.name
      : anime?.display_title ?? `Season ${seasonNumber}`;

  $: seasonPosterUrl = formatPosterUrl(
    mainSeason?.poster_path ??
      specialsSeason?.poster_path ??
      comparison?.show_metadata?.poster_path ??
      anime?.cover_image
  );

  $: seasonBackdropUrl = formatBackdropUrl(
    comparison?.show_metadata?.backdrop_path ?? anime?.banner_image
  );

  $: activeEntryPart = activePart ?? (seasonParts.length === 1 ? seasonParts[0] : null);
  $: activeEntryMediaId = activeEntryPart
    ? resolveMediaIdForAnilist(activeEntryPart.anilist_id, activeEntryPart.media_id)
    : (anime?.media_id ?? null);
  $: activeRatingSeasonNumber = null;
  $: activeEntryRating = activeEntryMediaId
    ? (trackingByMediaId[activeEntryMediaId]?.title_rating ?? null)
    : null;

  $: ratingLabel = activePart
    ? 'Part Rating'
    : activeEntryPart
      ? 'Entry Rating'
      : 'Season Rating';

  $: markWatchedNoun = activePart
    ? seasonNumber === 0
      ? 'Special'
      : 'Part'
    : 'Season';

  let unwatchingSeason = false;

  function getWatchCount(ref: MappedEpisodeRef): number {
    const mid = resolveMediaIdForAnilist(ref.anilist_id, ref.media_id);
    if (!mid) return 0;
    const counts = trackingByMediaId[mid]?.watched_counts ?? [];
    const found = counts.find(
      (c) => c.season_number == null && c.episode_number === ref.episode_number
    );
    return found?.count ?? 0;
  }

  function getEpisodeRating(ref: MappedEpisodeRef): number | null {
    const mid = resolveMediaIdForAnilist(ref.anilist_id, ref.media_id);
    if (!mid) return null;
    const ratings = trackingByMediaId[mid]?.episode_ratings ?? [];
    const found = ratings.find(
      (r) => r.season_number == null && r.episode_number === ref.episode_number
    );
    return found?.rating ?? null;
  }

  function getFilteredRefsForEpisode(ep: TmdbEpisodeComparisonItem): MappedEpisodeRef[] {
    const refs = ep.mapped_anilist_episodes ?? [];
    if (activePart) {
      const partRefs = refs.filter((r) => r.anilist_id === activePart.anilist_id);
      if (partRefs.length > 0) return partRefs;
    }
    if (refs.length > 0) return refs;

    if (anime) {
      return [
        {
          anilist_id: anime.anilist_id,
          season_number: null,
          episode_number: ep.episode_number,
          media_id: ep.fallback_media_id ?? anime.media_id,
          display_title: anime.display_title
        }
      ];
    }
    return [];
  }

  function isEpisodeWatched(ep: TmdbEpisodeComparisonItem): boolean {
    const refs = getFilteredRefsForEpisode(ep);
    if (refs.length === 0) return false;
    return refs.every((r) => getWatchCount(r) > 0);
  }

  $: trackableEpisodes = displayedEpisodes.filter(
    (ep) => getFilteredRefsForEpisode(ep).length > 0
  );

  $: watchedEpisodeCount = trackableEpisodes.filter((ep) => isEpisodeWatched(ep)).length;
  $: isAllWatched =
    trackableEpisodes.length > 0 && watchedEpisodeCount === trackableEpisodes.length;

  $: firstUnreleasedEpNum =
    displayedEpisodes.find((ep) => !isReleased(ep.air_date))?.episode_number ?? null;

  async function logMappedEpisodeWatch(ref: MappedEpisodeRef) {
    const mid = resolveMediaIdForAnilist(ref.anilist_id, ref.media_id);
    if (!mid) return;
    const key = `${ref.anilist_id}-${ref.episode_number}`;
    busyKeys = { ...busyKeys, [key]: true };
    try {
      const { response } = await api.POST('/api/v1/watch-events', {
        body: {
          media_id: mid,
          season_number: null,
          episode_number: ref.episode_number
        }
      });
      if (response.ok) {
        await refreshTrackingForMedia(mid);
      }
    } finally {
      busyKeys = { ...busyKeys, [key]: false };
    }
  }

  async function unwatchMappedEpisode(ref: MappedEpisodeRef) {
    const mid = resolveMediaIdForAnilist(ref.anilist_id, ref.media_id);
    if (!mid) return;
    const key = `${ref.anilist_id}-${ref.episode_number}`;
    busyKeys = { ...busyKeys, [key]: true };
    try {
      const { response } = await api.POST('/api/v1/watch-events/unwatch', {
        body: {
          media_id: mid,
          season_number: null,
          episode_number: ref.episode_number
        }
      });
      if (response.ok) {
        await refreshTrackingForMedia(mid);
      }
    } finally {
      busyKeys = { ...busyKeys, [key]: false };
    }
  }

  async function markDisplayedEpisodesWatched() {
    if (trackableEpisodes.length === 0) return;
    markingSeason = true;
    try {
      const releasedTrackable = trackableEpisodes.filter((ep) => isReleased(ep.air_date));
      const unwatched = releasedTrackable.filter((ep) => !isEpisodeWatched(ep));
      const targetEps = unwatched.length > 0 ? unwatched : releasedTrackable;

      const items: Array<{
        media_id: string;
        season_number: null;
        episode_number: number;
      }> = [];
      const seen = new Set<string>();
      const touchedMediaIds = new Set<string>();

      for (const ep of targetEps) {
        for (const ref of getFilteredRefsForEpisode(ep)) {
          const mid = resolveMediaIdForAnilist(ref.anilist_id, ref.media_id);
          if (!mid) continue;
          const dedupeKey = `${mid}:${ref.episode_number}`;
          if (!seen.has(dedupeKey)) {
            seen.add(dedupeKey);
            touchedMediaIds.add(mid);
            items.push({
              media_id: mid,
              season_number: null,
              episode_number: ref.episode_number
            });
          }
        }
      }

      if (items.length > 0) {
        await api.POST('/api/v1/watch-events/bulk', {
          body: { items }
        });
      }

      await Promise.all(Array.from(touchedMediaIds).map((mid) => refreshTrackingForMedia(mid)));
    } finally {
      markingSeason = false;
    }
  }

  async function unwatchDisplayedEpisodes() {
    if (trackableEpisodes.length === 0) return;
    unwatchingSeason = true;
    try {
      const byMedia = new Map<string, Set<number>>();
      for (const ep of trackableEpisodes) {
        for (const ref of getFilteredRefsForEpisode(ep)) {
          const mid = resolveMediaIdForAnilist(ref.anilist_id, ref.media_id);
          if (!mid) continue;
          if (!byMedia.has(mid)) byMedia.set(mid, new Set());
          byMedia.get(mid)!.add(ref.episode_number);
        }
      }

      for (const [mid, epSet] of byMedia.entries()) {
        await api.POST('/api/v1/watch-events/unwatch', {
          body: {
            media_id: mid,
            season_number: null,
            episode_numbers: Array.from(epSet)
          }
        });
        await refreshTrackingForMedia(mid);
      }
    } finally {
      unwatchingSeason = false;
    }
  }

  async function clearPartFilter() {
    const params = new URLSearchParams($page.url.searchParams);
    params.delete('part');
    const qs = params.toString();
    await goto(`/anime/${anilistId}/season/${seasonNumber}${qs ? `?${qs}` : ''}`, {
      noScroll: true,
      keepFocus: true
    });
  }

  async function selectPartFilter(partAnilistId: number) {
    const params = new URLSearchParams($page.url.searchParams);
    params.set('part', String(partAnilistId));
    await goto(`/anime/${anilistId}/season/${seasonNumber}?${params.toString()}`, {
      noScroll: true,
      keepFocus: true
    });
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
  <title>
    {anime
      ? `${anime.display_title} — ${seasonName} — Monidio Media`
      : 'Anime Season — Monidio Media'}
  </title>
</svelte:head>

<div class="mb-4">
  <a
    href="/anime/{anilistId}"
    class="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-slate-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back to {anime ? anime.display_title : 'Anime'}
  </a>
</div>

{#if loading}
  <div class="glass-card p-8 text-center text-sm text-slate-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-indigo-400 border-t-transparent rounded-full animate-spin"></div>
    <span>Loading anime season episodes...</span>
  </div>
{:else if error || (!mainSeason && !specialsSeason && !isUnmappedFallback)}
  <div class="glass-card p-8 border-rose-400/30 text-center text-sm text-rose-300">
    {error ?? 'Season not found for this anime entry.'}
  </div>
{:else}
  <article class="space-y-7">
    <!-- Season Hero Card -->
    <div class="glass-card relative z-20 overflow-visible p-6 md:p-7">
      {#if seasonBackdropUrl}
        <div class="absolute inset-0 rounded-[20px] overflow-hidden pointer-events-none z-0">
          <img
            src={seasonBackdropUrl}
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
          {#if seasonPosterUrl}
            <img
              src={seasonPosterUrl}
              alt={seasonName}
              class="w-full h-full object-cover select-none"
            />
          {:else}
            <div class="w-full h-full flex items-center justify-center text-xs font-mono text-slate-500">
              S{seasonNumber}
            </div>
          {/if}
        </div>

        <div class="flex-1 min-w-0 space-y-4">
          <div>
            <a
              href="/anime/{anilistId}"
              class="bento-label !text-indigo-300 hover:!text-indigo-200 transition-colors"
            >
              ← {comparison?.show_metadata?.name ?? anime?.display_title}
            </a>
            <h1 class="text-2xl md:text-3xl font-extrabold text-white mt-1 tracking-tight">
              {seasonName}
              {#if activePart}
                <span class="text-indigo-300 font-semibold">
                  · {activePart.display_title || activePart.part_label}
                </span>
              {/if}
            </h1>
            <p class="text-xs font-mono text-slate-400 mt-1">
              {#if mainSeason?.air_date}Premiered {mainSeason.air_date} · {/if}
              {displayedEpisodes.length} {displayedEpisodes.length === 1 ? 'Episode' : 'Episodes'}
              {#if seasonParts.length > 1 && !activePart}
                · {seasonParts.length} Anime Parts
              {/if}
            </p>
          </div>

          <!-- Community Rating Badges -->
          <div class="flex flex-wrap items-center gap-2.5">
            {#if mainSeason?.tmdb_score != null}
              <span class="glass-control !font-mono !text-cyan-300">
                <Icon name="tmdb" className="w-11 h-5 shrink-0" />
                <span>★ {mainSeason.tmdb_score.toFixed(1)}</span>
              </span>
            {/if}
            {#if mainSeason?.imdb_score != null}
              <span class="glass-control !font-mono !text-amber-300">
                <Icon name="imdb" className="w-11 h-5 shrink-0" />
                <span>★ {mainSeason.imdb_score.toFixed(1)}</span>
              </span>
            {/if}
            {#if activeEntryPart?.mal_score != null}
              <span class="glass-control !font-mono !text-indigo-200">
                <Icon name="mal" className="w-5 h-5 shrink-0" />
                <span>★ {activeEntryPart.mal_score.toFixed(2)}</span>
              </span>
            {/if}
            {#if activeEntryPart?.anilist_score != null}
              <span class="glass-control !font-mono !text-sky-300">
                <Icon name="anilist" className="w-5 h-5 shrink-0" />
                <span>{activeEntryPart.anilist_score}%</span>
              </span>
            {/if}
          </div>

          <!-- Season / Part Progress Bar -->
          {#if trackableEpisodes.length > 0}
            <div class="max-w-md glass-inset p-3">
              <ProgressBar
                current={watchedEpisodeCount}
                total={trackableEpisodes.length}
                status={isAllWatched ? 'completed' : 'watching'}
                showText={true}
              />
            </div>
          {/if}

          <!-- Inset Tracker Control Bar -->
          <div class="relative z-30 p-2.5 glass-inset flex flex-wrap items-center gap-2.5">
            {#if trackableEpisodes.length > 0}
              <button
                type="button"
                disabled={markingSeason}
                on:click={markDisplayedEpisodesWatched}
                class={isAllWatched ? 'glass-control' : 'btn-primary-action'}
              >
                {#if markingSeason}
                  <span class="animate-spin text-xs">⟳</span>
                  <span>Marking...</span>
                {:else if isAllWatched}
                  <span class="text-emerald-400 font-bold">✓</span>
                  <span>{markWatchedNoun} Watched (+ Rewatch All)</span>
                {:else}
                  <span class="font-bold">✓</span>
                  <span>
                    Mark {markWatchedNoun} as Watched ({trackableEpisodes.length - watchedEpisodeCount} left)
                  </span>
                {/if}
              </button>
            {/if}

            {#if watchedEpisodeCount > 0}
              <button
                type="button"
                disabled={unwatchingSeason}
                on:click={unwatchDisplayedEpisodes}
                class="glass-control !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
              >
                {unwatchingSeason ? 'Unwatching...' : `Unwatch ${markWatchedNoun}`}
              </button>
            {/if}

            {#if activeEntryMediaId}
              <RatingInput
                mediaId={activeEntryMediaId}
                seasonNumber={activeRatingSeasonNumber}
                episodeNumber={null}
                rating={activeEntryRating}
                label={ratingLabel}
                on:change={() => activeEntryMediaId && refreshTrackingForMedia(activeEntryMediaId)}
              />
            {/if}

            <a
              href={`https://www.google.com/search?q=${encodeURIComponent(`${comparison?.show_metadata?.name ?? anime?.display_title} season ${seasonNumber} reddit`)}`}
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

    <!-- Part Filter Banner (?part={partAnilistId}) & Multi-Part Switcher -->
    {#if activePart}
      <div class="glass-inset p-4 !border-indigo-400/40 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div class="flex items-center gap-2.5 text-xs text-slate-200">
          <span class="px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/40 font-bold uppercase text-[10px]">
            Filtered View
          </span>
          <span class="font-semibold">
            Filtered to <span class="font-mono">{formatEpisodeSpans(activePart.tmdb_episode_spans, 'Ep')}</span> ({getShortPartTitle(activePart)})
          </span>
        </div>
        <button
          type="button"
          on:click={clearPartFilter}
          class="glass-control self-start sm:self-auto"
        >
          Show all {allSeasonEpisodes.length} episodes
        </button>
      </div>
    {:else if seasonParts.length > 1}
      <div class="glass-inset p-2.5 flex items-center gap-2 flex-wrap text-xs">
        <span class="bento-label px-2">Filter by Part:</span>
        <button
          type="button"
          on:click={clearPartFilter}
          class="glass-control glass-control-active !h-8"
        >
          All <span class="font-mono">({allSeasonEpisodes.length})</span>
        </button>
        {#each seasonParts as p (p.anilist_id)}
          <button
            type="button"
            on:click={() => selectPartFilter(p.anilist_id)}
            class="glass-control !h-8"
          >
            {seasonNumber === 0 ? getShortPartTitle(p) : p.part_label} <span class="font-mono text-slate-400">({formatEpisodeSpans(p.tmdb_episode_spans, 'Ep')})</span>
          </button>
        {/each}
      </div>
    {/if}

    <!-- Episode Score Heatmap -->
    {#if heatmapEpisodes.length >= 2 && !isUnmappedFallback}
      <EpisodeScoreHeatmap
        episodes={heatmapEpisodes}
        on:select={(e) => scrollToEpisode(e.detail)}
      />
    {/if}

    <!-- Episodes Detailed List -->
    <div class="space-y-4">
      <div class="flex items-center justify-between">
        <div>
          <h2 class="text-lg font-semibold text-white">Episode Details</h2>
          <p class="text-xs text-slate-400">
            Ratings, overview, countdowns, and progress tracking per episode
          </p>
        </div>
      </div>

      {#if displayedEpisodes.length > 0}
        <div class="space-y-3">
          {#each displayedEpisodes as ep (ep.episode_number)}
            {@const refs = getFilteredRefsForEpisode(ep)}
            {@const isWatched = isEpisodeWatched(ep)}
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

                      {#if ep.is_mapped && refs.length > 0}
                        {#each refs as ref (`${ref.anilist_id}-${ref.episode_number}`)}
                          <span class="px-2 py-0.5 rounded-[6px] bg-indigo-500/15 border border-indigo-400/30 text-indigo-300 text-[10px] font-mono font-semibold">
                            AL Ep {ref.episode_number}
                          </span>
                        {/each}
                      {/if}

                      {#if isWatched}
                        <span class="px-2 py-0.5 rounded-[6px] bg-emerald-500/15 border border-emerald-400/30 text-emerald-300 text-[10px] font-mono font-semibold">
                          ✓ Watched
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

                    <!-- Episode Community Scores (TMDB & IMDb) -->
                    {#if released}
                      <div class="flex items-center gap-2">
                        {#if ep.tmdb_vote_average != null}
                          <div class="meta-chip !font-mono" title="TMDB Episode Score">
                            <Icon name="tmdb" className="w-10 h-4 shrink-0" />
                            <span class="font-bold text-slate-100">{ep.tmdb_vote_average.toFixed(1)}</span>
                          </div>
                        {/if}
                        {#if ep.imdb_rating != null}
                          <div class="meta-chip !font-mono" title="IMDb Episode Score">
                            <Icon name="imdb" className="w-10 h-4 shrink-0" />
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

                <!-- Canonical / Universal Anime Episode Tracking & Rating Row -->
                {#if !released}
                  <div class="pt-2 border-t border-white/[0.06] text-[11px] text-slate-500 italic">
                    Airs on {ep.air_date ?? 'a future date'} — tracking available upon release
                  </div>
                {:else if refs.length > 0}
                  <div class="pt-2.5 border-t border-white/[0.08] space-y-2">
                    {#each refs as ref (`${ref.anilist_id}-${ref.episode_number}`)}
                      {@const targetMediaId = resolveMediaIdForAnilist(ref.anilist_id, ref.media_id)}
                      {@const count = getWatchCount(ref)}
                      {@const epRating = getEpisodeRating(ref)}
                      {@const key = `${ref.anilist_id}-${ref.episode_number}`}

                      {#if targetMediaId}
                        <div class="flex flex-wrap items-center justify-between gap-3">
                          <div class="flex items-center gap-2">
                            <button
                              type="button"
                              disabled={busyKeys[key]}
                              on:click={() => logMappedEpisodeWatch(ref)}
                              class={count > 0 ? 'glass-control !h-8' : 'btn-primary-action !h-8'}
                            >
                              {#if busyKeys[key]}
                                ...
                              {:else if count > 0}
                                + Rewatch{refs.length > 1 ? ` Ep ${ref.episode_number}` : ''} ({count}×)
                              {:else}
                                Mark Watched{refs.length > 1 ? ` (AL Ep ${ref.episode_number})` : ''}
                              {/if}
                            </button>

                            {#if count > 0}
                              <button
                                type="button"
                                disabled={busyKeys[key]}
                                on:click={() => unwatchMappedEpisode(ref)}
                                class="glass-control !h-8 !text-rose-300 !border-rose-400/30 hover:!bg-rose-500/15"
                              >
                                Unwatch
                              </button>
                            {/if}

                            <a
                              href={`https://www.google.com/search?q=${encodeURIComponent(`${comparison?.show_metadata?.name ?? anime?.display_title} season ${seasonNumber} episode ${ep.episode_number} reddit`)}`}
                              target="_blank"
                              rel="noopener noreferrer"
                              title="Search Reddit episode discussion on Google"
                              class="glass-control !h-8 !w-8 !px-0 hover:!border-orange-400/50"
                            >
                              <Icon name="reddit" className="w-3.5 h-3.5 text-[#FF4500]" />
                            </a>
                          </div>

                          <RatingInput
                            mediaId={targetMediaId}
                            seasonNumber={null}
                            episodeNumber={ref.episode_number}
                            rating={epRating}
                            label={refs.length > 1 ? `AL Ep ${ref.episode_number} Score` : 'Score'}
                            on:change={() => refreshTrackingForMedia(targetMediaId)}
                          />
                        </div>
                      {/if}
                    {/each}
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
