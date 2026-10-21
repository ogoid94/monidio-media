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

  // Resolve current season model from main_seasons, specials_season, or unmapped fallback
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

  // Focal canonical anime media_id for entry-level or season-level rating
  $: activeEntryPart = activePart ?? (seasonParts.length === 1 ? seasonParts[0] : null);
  $: activeEntryMediaId = activeEntryPart
    ? resolveMediaIdForAnilist(activeEntryPart.anilist_id, activeEntryPart.media_id)
    : (anime?.media_id ?? null);
  $: activeRatingSeasonNumber = null;
  $: activeEntryRating = activeEntryMediaId
    ? (trackingByMediaId[activeEntryMediaId]?.title_rating ?? null)
    : null;

  // Concise, non-repetitive labels for rating & mark-watched controls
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

    // Universal fallback for unmapped TMDB episodes (e.g. Season 0 specials)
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
      el.classList.add('ring-2', 'ring-sky-500');
      setTimeout(() => el.classList.remove('ring-2', 'ring-sky-500'), 2000);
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
    class="inline-flex items-center gap-1.5 text-xs font-medium text-neutral-400 hover:text-neutral-200 transition-colors"
  >
    <Icon name="chevron-left" className="w-4 h-4" />
    Back to {anime ? anime.display_title : 'Anime'}
  </a>
</div>

{#if loading}
  <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-sm text-neutral-400 flex flex-col items-center justify-center gap-2">
    <div class="w-6 h-6 border-2 border-sky-500 border-t-transparent rounded-full animate-spin"></div>
    <span>Loading anime season episodes...</span>
  </div>
{:else if error || (!mainSeason && !specialsSeason && !isUnmappedFallback)}
  <div class="p-8 rounded-2xl bg-rose-950/20 border border-rose-900/40 text-center text-sm text-rose-300">
    {error ?? 'Season not found for this anime entry.'}
  </div>
{:else}
  <article class="space-y-8">
    <!-- Season Hero Card (with Wide Epic Landscape Backdrop & Bottom Blur) -->
    <div class="relative -mx-4 md:-mx-4 rounded-none sm:rounded-3xl border-y sm:border border-neutral-800/80 bg-neutral-900 shadow-2xl">
      {#if seasonBackdropUrl}
        <div class="absolute inset-0 z-0 overflow-hidden sm:rounded-3xl pointer-events-none">
          <img
            src={seasonBackdropUrl}
            alt=""
            class="w-full h-full object-cover object-center opacity-45 scale-105"
          />
          <div class="absolute inset-0 bg-gradient-to-r from-neutral-950/90 via-neutral-900/65 to-neutral-900/40"></div>
          <div class="absolute inset-x-0 bottom-0 h-2/5 bg-gradient-to-t from-neutral-900 via-neutral-900/90 to-transparent backdrop-blur-md"></div>
        </div>
      {/if}

      <div class="relative z-10 p-6 md:p-8 flex flex-col md:flex-row gap-6">
        {#if seasonPosterUrl}
          <img
            src={seasonPosterUrl}
            alt={seasonName}
            class="w-36 md:w-44 rounded-2xl object-cover self-center md:self-start border border-neutral-700/60 shadow-2xl shrink-0"
          />
        {:else}
          <div class="w-36 md:w-44 aspect-[2/3] rounded-2xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 self-center md:self-start shrink-0">
            S{seasonNumber}
          </div>
        {/if}

        <div class="flex-1 space-y-4">
          <div>
            <a
              href="/anime/{anilistId}"
              class="text-xs font-semibold uppercase tracking-wider text-sky-400 hover:text-sky-300 transition-colors"
            >
              ← {comparison?.show_metadata?.name ?? anime?.display_title}
            </a>
            <!-- Full Part / Special Title Appears Once Here -->
            <h1 class="text-2xl md:text-3xl font-bold text-neutral-100 mt-1">
              {seasonName}
              {#if activePart}
                <span class="text-sky-400 font-semibold">
                  · {activePart.display_title || activePart.part_label}
                </span>
              {/if}
            </h1>
            <p class="text-xs text-neutral-400 mt-1">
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
              <span class="px-2.5 py-1 rounded-lg bg-neutral-950/80 border border-neutral-800 text-neutral-100 text-xs font-semibold inline-flex items-center gap-2">
                <Icon name="tmdb" className="w-12 h-6 shrink-0" />
                <span>★ {mainSeason.tmdb_score.toFixed(1)}</span>
              </span>
            {/if}
            {#if mainSeason?.imdb_score != null}
              <span class="px-2.5 py-1 rounded-lg bg-neutral-950/80 border border-neutral-800 text-neutral-100 text-xs font-semibold inline-flex items-center gap-2">
                <Icon name="imdb" className="w-12 h-6 shrink-0" />
                <span>★ {mainSeason.imdb_score.toFixed(1)}</span>
              </span>
            {/if}
            {#if activeEntryPart?.mal_score != null}
              <span class="px-2.5 py-1 rounded-lg bg-neutral-950/80 border border-neutral-800 text-neutral-100 text-xs font-semibold inline-flex items-center gap-2">
                <Icon name="mal" className="w-6 h-6 shrink-0" />
                <span>★ {activeEntryPart.mal_score.toFixed(2)}</span>
              </span>
            {/if}
            {#if activeEntryPart?.anilist_score != null}
              <span class="px-2.5 py-1 rounded-lg bg-neutral-950/80 border border-neutral-800 text-neutral-100 text-xs font-semibold inline-flex items-center gap-2">
                <Icon name="anilist" className="w-6 h-6 shrink-0" />
                <span>{activeEntryPart.anilist_score}%</span>
              </span>
            {/if}
          </div>

          <!-- Season / Part Progress Bar -->
          {#if trackableEpisodes.length > 0}
            <div class="max-w-md pt-1">
              <ProgressBar
                current={watchedEpisodeCount}
                total={trackableEpisodes.length}
                status={isAllWatched ? 'completed' : 'watching'}
                showText={true}
              />
            </div>
          {/if}

          <!-- Controls: Concise Context-Aware Button + Concise Rating Label + Reddit Season Link -->
          <div class="p-4 rounded-xl bg-neutral-950/80 backdrop-blur-md border border-neutral-800 flex flex-wrap items-center gap-4">
            {#if trackableEpisodes.length > 0}
              <button
                type="button"
                disabled={markingSeason}
                on:click={markDisplayedEpisodesWatched}
                class="px-4 py-2 rounded-xl text-xs font-semibold transition-all shadow-sm flex items-center gap-2 disabled:opacity-50 {isAllWatched
                  ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200 border border-neutral-700'
                  : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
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
                class="px-3.5 py-2 rounded-xl text-xs font-semibold bg-rose-950/40 hover:bg-rose-900/50 border border-rose-800/50 text-rose-300 transition-colors disabled:opacity-50"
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

    <!-- Part Filter Banner (?part={partAnilistId}) & Multi-Part Switcher -->
    {#if activePart}
      <div class="p-4 rounded-2xl bg-sky-950/30 border border-sky-500/40 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div class="flex items-center gap-2.5 text-xs text-sky-200">
          <span class="px-2 py-0.5 rounded-full bg-sky-500/20 text-sky-300 border border-sky-500/40 font-bold uppercase text-[10px]">
            Filtered View
          </span>
          <span class="font-semibold">
            Filtered to {formatEpisodeSpans(activePart.tmdb_episode_spans, 'Ep')} ({getShortPartTitle(activePart)})
          </span>
        </div>
        <button
          type="button"
          on:click={clearPartFilter}
          class="px-3.5 py-1.5 rounded-xl bg-neutral-900 hover:bg-neutral-800 border border-sky-500/40 text-xs font-semibold text-sky-300 transition-colors self-start sm:self-auto"
        >
          Show all {allSeasonEpisodes.length} episodes
        </button>
      </div>
    {:else if seasonParts.length > 1}
      <div class="flex items-center gap-2 flex-wrap text-xs bg-neutral-900 p-3 rounded-2xl border border-neutral-800">
        <span class="text-neutral-400 font-semibold mr-1">Filter by Part:</span>
        <button
          type="button"
          on:click={clearPartFilter}
          class="px-3 py-1 rounded-lg bg-sky-600 text-white font-semibold"
        >
          All ({allSeasonEpisodes.length} episodes)
        </button>
        {#each seasonParts as p (p.anilist_id)}
          <button
            type="button"
            on:click={() => selectPartFilter(p.anilist_id)}
            class="px-3 py-1 rounded-lg bg-neutral-950 hover:bg-neutral-800 text-neutral-300 border border-neutral-800 font-medium transition-colors"
          >
            {seasonNumber === 0 ? getShortPartTitle(p) : p.part_label} ({formatEpisodeSpans(p.tmdb_episode_spans, 'Ep')})
          </button>
        {/each}
      </div>
    {/if}

    <!-- Episode Score Heatmap (hidden when fewer than 2 episodes are displayed) -->
    {#if heatmapEpisodes.length >= 2 && !isUnmappedFallback}
      <EpisodeScoreHeatmap
        episodes={heatmapEpisodes}
        on:select={(e) => scrollToEpisode(e.detail)}
      />
    {/if}

    <!-- Episodes Detailed List with Canonical & Universal Anime Tracking -->
    <div class="space-y-4">
      <div class="flex items-center justify-between">
        <div>
          <h2 class="text-lg font-semibold text-neutral-100">Episode Details</h2>
          <p class="text-xs text-neutral-400">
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
                <div class="w-full md:w-52 aspect-video rounded-xl bg-neutral-950 border border-neutral-800 flex items-center justify-center text-xs text-neutral-600 flex-shrink-0 font-mono">
                  Ep {ep.episode_number}
                </div>
              {/if}

              <div class="flex-1 flex flex-col justify-between space-y-3">
                <div class="space-y-1.5">
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <div class="flex items-center gap-2 flex-wrap">
                      <h3 class="text-sm font-semibold {released ? 'text-neutral-100' : 'text-neutral-400'}">
                        <span class="text-sky-400 font-mono">E{ep.episode_number}</span> · {ep.name}
                      </h3>

                      <!-- Concise AL Ep X Badge (never repeats the full anime title) -->
                      {#if ep.is_mapped && refs.length > 0}
                        {#each refs as ref (`${ref.anilist_id}-${ref.episode_number}`)}
                          <span class="px-2 py-0.5 rounded-md bg-sky-500/15 border border-sky-500/30 text-sky-300 text-[10px] font-mono font-semibold">
                            AL Ep {ref.episode_number}
                          </span>
                        {/each}
                      {/if}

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
                        <span class="px-2.5 py-0.5 rounded-full bg-neutral-800 border border-neutral-700 text-neutral-400 text-[10px] font-medium">
                          Unreleased
                        </span>
                      {/if}
                    </div>

                    <!-- Episode Community Scores (TMDB & IMDb) -->
                    {#if released}
                      <div class="flex items-center gap-2">
                        {#if ep.tmdb_vote_average != null}
                          <div class="flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-neutral-950/80 border border-neutral-800 text-[11px]" title="TMDB Episode Score">
                            <Icon name="tmdb" className="w-11 h-5 shrink-0" />
                            <span class="font-bold text-neutral-200">{ep.tmdb_vote_average.toFixed(1)}</span>
                          </div>
                        {/if}
                        {#if ep.imdb_rating != null}
                          <div class="flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-neutral-950/80 border border-neutral-800 text-[11px]" title="IMDb Episode Score">
                            <Icon name="imdb" className="w-11 h-5 shrink-0" />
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

                <!-- Canonical / Universal Anime Episode Tracking & Rating Row -->
                {#if !released}
                  <div class="pt-2 border-t border-neutral-800/50 text-[11px] text-neutral-500 italic">
                    Airs on {ep.air_date ?? 'a future date'} — tracking available upon release
                  </div>
                {:else if refs.length > 0}
                  <div class="pt-2 border-t border-neutral-800/70 space-y-2">
                    {#each refs as ref (`${ref.anilist_id}-${ref.episode_number}`)}
                      {@const targetMediaId = resolveMediaIdForAnilist(ref.anilist_id, ref.media_id)}
                      {@const count = getWatchCount(ref)}
                      {@const epRating = getEpisodeRating(ref)}
                      {@const key = `${ref.anilist_id}-${ref.episode_number}`}

                      {#if targetMediaId}
                        <div class="flex flex-wrap items-center justify-between gap-3">
                          <div class="flex items-center gap-2.5">
                            <button
                              type="button"
                              disabled={busyKeys[key]}
                              on:click={() => logMappedEpisodeWatch(ref)}
                              class="px-3.5 py-1.5 rounded-xl text-xs font-semibold transition-all shadow-sm disabled:opacity-50 {count > 0
                                ? 'bg-neutral-800 hover:bg-neutral-700 text-neutral-200 border border-neutral-700'
                                : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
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
                              <span class="px-2 py-0.5 rounded-full text-[11px] font-medium bg-emerald-950/60 border border-emerald-800/50 text-emerald-400">
                                Watched
                              </span>
                              <button
                                type="button"
                                disabled={busyKeys[key]}
                                on:click={() => unwatchMappedEpisode(ref)}
                                class="px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-rose-950/40 hover:bg-rose-900/50 border border-rose-800/50 text-rose-300 transition-colors disabled:opacity-50"
                              >
                                Unwatch
                              </button>
                            {/if}

                            <a
                              href={`https://www.google.com/search?q=${encodeURIComponent(`${comparison?.show_metadata?.name ?? anime?.display_title} season ${seasonNumber} episode ${ep.episode_number} reddit`)}`}
                              target="_blank"
                              rel="noopener noreferrer"
                              title="Search Reddit episode discussion on Google"
                              class="p-2 rounded-xl bg-neutral-950/80 border border-neutral-800 hover:border-orange-500/50 text-neutral-400 hover:text-orange-400 transition-colors shadow-sm"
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
        <div class="p-8 rounded-2xl bg-neutral-900 border border-neutral-800 text-center text-xs text-neutral-500">
          No episode details available for this season.
        </div>
      {/if}
    </div>
  </article>
{/if}
