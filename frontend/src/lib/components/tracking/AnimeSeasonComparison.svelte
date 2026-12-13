<script lang="ts">
  import {
    api,
    type AnimeTmdbComparisonResponse
  } from '$lib/api';
  import ProgressBar from '$lib/components/tracking/ProgressBar.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { tmdbImageUrl } from '$lib/utils/media';
  import { formatShortDate } from '$lib/utils/dates';
  import { formatEpisodeSpans } from '$lib/utils/episodes';

  export let anilistId: number;
  export let focalTitle: string = 'Season 1';
  export let focalFormat: string | null = null;
  export let focalCoverImage: string | null = null;
  export let focalEpisodes: number | null = null;
  export let focalEpisodesWatched: number = 0;
  export let focalLibraryStatus: string | null = null;
  export let focalMalScore: number | null = null;
  export let focalAnilistScore: number | null = null;
  export let showMetadata: AnimeTmdbComparisonResponse['show_metadata'] = null;
  export let isStandaloneMovie: boolean = false;
  export let rootAnimePart: { anilist_id: number; display_title: string } | null = null;

  let comparison: AnimeTmdbComparisonResponse | null = null;
  let loading = true;
  let error: string | null = null;
  let selectedTmdbId: number | null = null;

  let expandedSeasons: Record<number, boolean> = {};
  let s0Expanded = false;
  let showAllRelated = false;
  let showDatasetTooltip = false;

  function buildSeasonHref(seasonNum: number, partAnilistId?: number | null): string {
    const params = new URLSearchParams();
    if (partAnilistId != null) {
      params.set('part', String(partAnilistId));
    }
    if (comparison?.has_conflicting_tmdb_shows && selectedTmdbId != null) {
      params.set('tmdb_id', String(selectedTmdbId));
    }
    const qs = params.toString();
    return `/anime/${anilistId}/season/${seasonNum}${qs ? `?${qs}` : ''}`;
  }

  let lastAnilistId: number | null = null;
  let lastSyncKey: string | null = null;

  $: if (anilistId && anilistId !== lastAnilistId) {
    lastAnilistId = anilistId;
    lastSyncKey = `${anilistId}:${focalEpisodesWatched}:${focalLibraryStatus ?? ''}`;
    selectedTmdbId = null;
    loadComparison(anilistId, null, false);
  }

  $: {
    const nextSyncKey = `${anilistId}:${focalEpisodesWatched}:${focalLibraryStatus ?? ''}`;
    if (anilistId && lastAnilistId === anilistId && lastSyncKey !== null && nextSyncKey !== lastSyncKey) {
      lastSyncKey = nextSyncKey;
      loadComparison(anilistId, selectedTmdbId, true);
    }
  }

  export async function refresh() {
    if (anilistId) {
      await loadComparison(anilistId, selectedTmdbId, true);
    }
  }

  $: {
    const parts = comparison?.franchise_collection?.parts ?? [];
    const s1Part =
      (comparison?.main_seasons ?? []).find((s) => s.season_number === 1)?.parts?.[0] ?? null;
    const rootCandidate =
      parts.find((p) => (p.format ?? '').toUpperCase() === 'TV') ??
      (s1Part
        ? {
            anilist_id: s1Part.anilist_id,
            display_title:
              s1Part.display_title || comparison?.show_metadata?.name || 'Main Series'
          }
        : null) ??
      parts[0] ??
      null;
    rootAnimePart =
      rootCandidate && rootCandidate.anilist_id !== anilistId
        ? { anilist_id: rootCandidate.anilist_id, display_title: rootCandidate.display_title }
        : null;
  }

  async function loadComparison(
    aid: number,
    preferredId: number | null,
    preserveUiState = false
  ) {
    if (!preserveUiState) {
      loading = true;
    }
    error = null;
    try {
      const { data, error: apiErr } = await api.GET('/api/v1/anime/{anilist_id}/tmdb-comparison', {
        params: {
          path: { anilist_id: aid },
          query: preferredId ? { tmdb_id: preferredId } : undefined
        }
      });
      if (apiErr || !data) {
        if (!preserveUiState) {
          error = 'Unable to load season mapping data.';
          comparison = null;
          showMetadata = null;
        }
      } else {
        comparison = data;
        showMetadata = data.show_metadata ?? null;
        isStandaloneMovie =
          Boolean(data.is_standalone_movie) || focalFormat === 'MOVIE';
        if (data.selected_tmdb_id !== undefined) {
          selectedTmdbId = data.selected_tmdb_id ?? null;
        }
        if (!preserveUiState) {
          const initialExpanded: Record<number, boolean> = {};
          for (const s of data.main_seasons ?? []) {
            if (s.is_multi_part && (s.parts ?? []).some((p) => p.is_focal)) {
              initialExpanded[s.season_number] = true;
            }
          }
          expandedSeasons = initialExpanded;
          s0Expanded = Boolean(data.specials_season?.auto_expand);
          showAllRelated = false;
        }
      }
    } catch (e: unknown) {
      if (!preserveUiState) {
        error = e instanceof Error ? e.message : 'Network error while fetching season comparison.';
        comparison = null;
        showMetadata = null;
      }
    } finally {
      if (!preserveUiState) {
        loading = false;
      }
    }
  }

  function handleSelectTmdbShow(tmdbId: number) {
    selectedTmdbId = tmdbId;
    loadComparison(anilistId, tmdbId);
  }

  function toggleSeason(seasonNum: number) {
    expandedSeasons = {
      ...expandedSeasons,
      [seasonNum]: !expandedSeasons[seasonNum]
    };
  }

  $: mainSeasons = comparison?.main_seasons ?? [];
  $: specialsSeason = comparison?.specials_season ?? null;
  $: otherRelated = comparison?.other_related_entries ?? [];
  $: visibleRelated = showAllRelated ? otherRelated : otherRelated.slice(0, 6);
  $: hiddenRelatedCount = Math.max(0, otherRelated.length - 6);
  $: updatedDateLabel = formatShortDate(comparison?.dataset_status?.last_updated_at);
</script>

<div class="glass-card p-5 md:p-6 space-y-6">
  <!-- Header & Dataset Updated Indicator -->
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-4 border-b border-white/[0.08]">
    <div class="space-y-1">
      <div class="flex items-center gap-3 flex-wrap">
        <h2 class="text-lg font-bold text-white">
          {isStandaloneMovie ? 'Franchise & Related Anime' : 'Seasons & Anime Mapping'}
        </h2>
        {#if rootAnimePart}
          <a
            href="/anime/{rootAnimePart.anilist_id}"
            class="glass-control !h-7 !px-2.5 !text-[11px] !border-indigo-400/40 !text-indigo-200"
          >
            <Icon name="chevron-left" className="w-3.5 h-3.5" />
            <span>Main Page: {rootAnimePart.display_title}</span>
          </a>
        {/if}
      </div>
      <p class="text-xs text-slate-400">
        {isStandaloneMovie
          ? 'Related entries, movies, and spin-offs in this franchise.'
          : 'Select a season to view its episodes, community ratings, and track your progress.'}
      </p>
    </div>

    {#if comparison?.dataset_status}
      <div class="relative flex items-center gap-2 text-xs text-slate-400 self-start sm:self-auto">
        <span>
          Updated: <strong class="text-slate-200 font-mono font-medium">{updatedDateLabel ?? 'Latest'}</strong>
        </span>
        <button
          type="button"
          aria-label="AniBridge dataset details"
          on:click={() => (showDatasetTooltip = !showDatasetTooltip)}
          class="w-6 h-6 rounded-full bg-white/[0.06] hover:bg-white/[0.12] text-slate-200 border border-white/10 inline-flex items-center justify-center text-[11px] font-mono font-bold transition-colors"
        >
          i
        </button>

        {#if showDatasetTooltip}
          <div class="glass-popover absolute left-0 sm:left-auto sm:right-0 top-8 z-30 w-64 p-3 text-[11px] text-slate-300 space-y-1">
            <div class="font-semibold text-indigo-300 flex items-center justify-between">
              <span>AniBridge Dataset</span>
              <span class="uppercase text-[10px] font-mono px-1.5 py-0.5 rounded bg-white/[0.06] border border-white/10">
                {comparison.dataset_status.state}
              </span>
            </div>
            {#if comparison.dataset_status.schema_version}
              <p class="text-slate-400 font-mono">Schema: v{comparison.dataset_status.schema_version}</p>
            {/if}
            {#if comparison.dataset_status.dataset_version}
              <p class="text-slate-400 font-mono truncate">Release: {comparison.dataset_status.dataset_version}</p>
            {/if}
          </div>
        {/if}
      </div>
    {/if}
  </div>

  {#if comparison?.dataset_status.state === 'degraded' && comparison.dataset_status.last_refresh_error}
    <div class="p-3.5 rounded-[14px] bg-amber-500/10 border border-amber-400/30 text-xs text-amber-200">
      Last AniBridge dataset refresh failed ({comparison.dataset_status.last_refresh_error}); using cached mappings.
    </div>
  {/if}

  {#if loading}
    <div class="p-8 text-center text-sm text-slate-400 flex flex-col items-center justify-center gap-2">
      <div class="w-6 h-6 border-2 border-indigo-400 border-t-transparent rounded-full animate-spin"></div>
      <span>Loading seasons and episode mappings...</span>
    </div>
  {:else if error}
    <div class="p-4 rounded-[14px] bg-rose-500/10 border border-rose-400/30 text-xs text-rose-300">
      {error}
    </div>
  {:else if comparison}
    {#if !isStandaloneMovie}
      <!-- Conflicting TMDB Shows Disambiguation Bar -->
      {#if comparison.has_conflicting_tmdb_shows}
        <div class="glass-inset p-4 border-amber-400/30 space-y-2.5">
          <div class="text-xs font-semibold text-amber-300">
            Multiple TMDB shows map to this anime franchise. Select a show:
          </div>
          <div class="flex flex-wrap gap-2">
            {#each comparison.tmdb_shows ?? [] as show (show.tmdb_id)}
              <button
                type="button"
                on:click={() => handleSelectTmdbShow(show.tmdb_id)}
                class="glass-control {selectedTmdbId === show.tmdb_id ? 'glass-control-active' : ''}"
              >
                {show.name} <span class="font-mono text-[11px] opacity-75">(TMDB #{show.tmdb_id})</span>
              </button>
            {/each}
          </div>
        </div>
      {/if}

      <!-- Main Season Rows (S1..Sn) -->
      {#if mainSeasons.length > 0}
        <div class="space-y-3">
          {#each mainSeasons as season (season.season_number)}
            {@const posterUrl = tmdbImageUrl(season.poster_path ?? showMetadata?.poster_path)}
            {@const isExpanded = Boolean(expandedSeasons[season.season_number])}
            {@const hasFocalPart = (season.parts ?? []).some((p) => p.is_focal)}

            <div
              class="glass-inset overflow-hidden transition-all {hasFocalPart
                ? '!border-indigo-400/45 ring-1 ring-indigo-500/20'
                : 'hover:border-white/15'}"
            >
              {#if !season.is_multi_part}
                <!-- Single-Part Season Row: Entire Card Clickable -->
                <a
                  href={buildSeasonHref(season.season_number)}
                  class="p-3.5 sm:p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4 group hover:bg-white/[0.03] transition-colors"
                >
                  <div class="flex items-center gap-3.5 min-w-0">
                    <div class="w-8 h-8 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/40 flex items-center justify-center text-xs font-extrabold font-mono shrink-0">
                      {season.season_number}
                    </div>

                    {#if posterUrl}
                      <img
                        src={posterUrl}
                        alt={season.name}
                        class="w-12 h-[72px] rounded-[10px] object-cover border border-white/10 shrink-0"
                      />
                    {:else}
                      <div class="w-12 h-[72px] rounded-[10px] bg-black/40 border border-white/10 flex items-center justify-center text-[10px] font-mono text-slate-500 shrink-0">
                        S{season.season_number}
                      </div>
                    {/if}

                    <div class="min-w-0 space-y-1">
                      <div class="flex items-center gap-2 flex-wrap">
                        <span class="text-sm sm:text-base font-bold text-slate-100 group-hover:text-indigo-300 transition-colors truncate">
                          {season.name}
                        </span>
                        {#if hasFocalPart}
                          <span class="text-[10px] px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/35 font-bold uppercase">
                            Current
                          </span>
                        {/if}
                      </div>
                      <p class="text-xs text-slate-400">
                        <span class="font-mono">{season.episode_count}</span> episodes
                        {#if season.parts?.[0]?.display_title && season.parts[0].display_title !== season.name}
                          <span class="text-slate-500">· {season.parts[0].display_title}</span>
                        {/if}
                      </p>
                      {#if season.episode_count > 0 && (season.episodes_watched ?? 0) > 0}
                        <div class="pt-1.5 w-full max-w-[12rem] sm:w-64">
                          <ProgressBar
                            current={season.episodes_watched ?? 0}
                            total={season.episode_count}
                            status={(season.episodes_watched ?? 0) >= season.episode_count ? 'completed' : 'watching'}
                            showText={true}
                            compact={true}
                          />
                        </div>
                      {/if}
                      {#if season.status_note}
                        <p class="text-[11px] text-amber-400">{season.status_note}</p>
                      {/if}
                    </div>
                  </div>

                  <!-- Right-Aligned Provider Badges: [TMDB][IMDb][MAL][AL] [>] -->
                  <div class="flex items-center gap-2 flex-wrap sm:justify-end shrink-0">
                    {#if season.user_rating != null}
                      <span class="glass-control !h-8 !px-2.5 !font-mono !text-emerald-300" title="Your rating">
                        <span>You ★ {season.user_rating}</span>
                      </span>
                    {/if}
                    {#if season.tmdb_score != null}
                      <span class="glass-control !h-8 !px-2.5 !font-mono !text-cyan-300">
                        <Icon name="tmdb" className="w-10 h-4 shrink-0" />
                        <span>★ {season.tmdb_score.toFixed(1)}</span>
                      </span>
                    {/if}
                    {#if season.imdb_score != null}
                      <span class="glass-control !h-8 !px-2.5 !font-mono !text-amber-300">
                        <Icon name="imdb" className="w-10 h-4 shrink-0" />
                        <span>★ {season.imdb_score.toFixed(1)}</span>
                      </span>
                    {/if}
                    {#if season.mal_score != null}
                      <span class="glass-control !h-8 !px-2.5 !font-mono !text-indigo-200">
                        <Icon name="mal" className="w-5 h-5 shrink-0" />
                        <span>★ {season.mal_score.toFixed(2)}</span>
                      </span>
                    {/if}
                    {#if season.anilist_score != null}
                      <span class="glass-control !h-8 !px-2.5 !font-mono !text-sky-300">
                        <Icon name="anilist" className="w-5 h-5 shrink-0" />
                        <span>{season.anilist_score}%</span>
                      </span>
                    {/if}
                    <span class="glass-control !h-8 !w-8 !px-0 text-slate-400 group-hover:text-indigo-300">
                      <Icon name="chevron-right" className="w-4 h-4" />
                    </span>
                  </div>
                </a>
              {:else}
                <!-- Multi-Part Season Row: Click Toggles Expansion Tree -->
                <button
                  type="button"
                  aria-expanded={isExpanded}
                  on:click={() => toggleSeason(season.season_number)}
                  class="w-full p-3.5 sm:p-4 text-left flex flex-col sm:flex-row sm:items-center justify-between gap-4 group hover:bg-white/[0.03] transition-colors"
                >
                  <div class="flex items-center gap-3.5 min-w-0">
                    <div class="w-8 h-8 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/40 flex items-center justify-center text-xs font-extrabold font-mono shrink-0">
                      {season.season_number}
                    </div>

                    {#if posterUrl}
                      <img
                        src={posterUrl}
                        alt={season.name}
                        class="w-12 h-[72px] rounded-[10px] object-cover border border-white/10 shrink-0"
                      />
                    {:else}
                      <div class="w-12 h-[72px] rounded-[10px] bg-black/40 border border-white/10 flex items-center justify-center text-[10px] font-mono text-slate-500 shrink-0">
                        S{season.season_number}
                      </div>
                    {/if}

                    <div class="min-w-0 space-y-1">
                      <div class="flex items-center gap-2 flex-wrap">
                        <span class="text-sm sm:text-base font-bold text-slate-100 group-hover:text-indigo-300 transition-colors truncate">
                          {season.name}
                        </span>
                        {#if hasFocalPart}
                          <span class="text-[10px] px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/35 font-bold uppercase">
                            Current Season
                          </span>
                        {/if}
                      </div>
                      <p class="text-xs text-slate-400">
                        <span class="font-mono">{season.episode_count}</span> episodes • <span class="font-mono">{(season.parts ?? []).length}</span> anime parts
                      </p>
                      {#if season.episode_count > 0 && (season.episodes_watched ?? 0) > 0}
                        <div class="pt-1.5 w-full max-w-[12rem] sm:w-64">
                          <ProgressBar
                            current={season.episodes_watched ?? 0}
                            total={season.episode_count}
                            status={(season.episodes_watched ?? 0) >= season.episode_count ? 'completed' : 'watching'}
                            showText={true}
                            compact={true}
                          />
                        </div>
                      {/if}
                      {#if season.status_note}
                        <p class="text-[11px] text-amber-400">{season.status_note}</p>
                      {/if}
                    </div>
                  </div>

                  <!-- Multi-Part Parent Badges: [TMDB][IMDb] [▾] -->
                  <div class="flex items-center gap-2 flex-wrap sm:justify-end shrink-0">
                    {#if season.tmdb_score != null}
                      <span class="glass-control !h-8 !px-2.5 !font-mono !text-cyan-300">
                        <Icon name="tmdb" className="w-10 h-4 shrink-0" />
                        <span>★ {season.tmdb_score.toFixed(1)}</span>
                      </span>
                    {/if}
                    {#if season.imdb_score != null}
                      <span class="glass-control !h-8 !px-2.5 !font-mono !text-amber-300">
                        <Icon name="imdb" className="w-10 h-4 shrink-0" />
                        <span>★ {season.imdb_score.toFixed(1)}</span>
                      </span>
                    {/if}
                    <span class="glass-control !h-8 !w-8 !px-0 text-slate-300 group-hover:text-indigo-300 transition-transform {isExpanded ? 'rotate-180' : ''}">
                      <Icon name="chevron-down" className="w-4 h-4" />
                    </span>
                  </div>
                </button>

                <!-- Expanded Cour Timeline Tree -->
                {#if isExpanded}
                  <div class="px-4 pb-4 pt-1">
                    <div class="ml-4 sm:ml-10 pl-4 sm:pl-6 border-l-2 border-indigo-400/40 space-y-2.5">
                      <!-- All Episodes Row -->
                      <div class="p-3 rounded-[12px] bg-white/[0.03] border border-white/[0.08] flex flex-wrap items-center justify-between gap-3">
                        <div class="space-y-0.5">
                          <span class="text-xs font-bold text-slate-100">All Episodes</span>
                          <p class="text-[11px] text-slate-400 font-mono">
                            Episodes 1–{season.episode_count}
                          </p>
                        </div>
                        <a
                          href={buildSeasonHref(season.season_number)}
                          class="glass-control !h-8"
                        >
                          <span>View all episodes</span>
                          <Icon name="chevron-right" className="w-3.5 h-3.5" />
                        </a>
                      </div>

                      <!-- Child Part Rows -->
                      {#each season.parts as part (part.anilist_id)}
                        <a
                          href={buildSeasonHref(season.season_number, part.anilist_id)}
                          class="p-3 rounded-[12px] border transition-all flex flex-col sm:flex-row sm:items-center justify-between gap-3 group {part.is_focal
                            ? 'bg-indigo-500/15 border-indigo-400/45'
                            : 'bg-white/[0.02] border-white/[0.07] hover:bg-white/[0.05] hover:border-white/15'}"
                        >
                          <div class="space-y-0.5 min-w-0">
                            <div class="flex items-center gap-2 flex-wrap">
                              <span class="text-xs font-bold text-slate-100 group-hover:text-indigo-300 transition-colors">
                                {part.part_label}
                              </span>
                              {#if part.display_title && part.display_title !== part.part_label}
                                <span class="text-xs text-slate-400 truncate">
                                  · {part.display_title}
                                </span>
                              {/if}
                              {#if part.is_focal}
                                <span class="text-[9px] px-1.5 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/35 font-bold uppercase">
                                  Current
                                </span>
                              {/if}
                            </div>
                            <p class="text-[11px] text-slate-400 font-mono">
                              {formatEpisodeSpans(part.tmdb_episode_spans, 'Episodes')}
                            </p>
                            {#if (part.episode_count ?? 0) > 0 && (part.episodes_watched ?? 0) > 0}
                              <div class="pt-1 w-full max-w-[11rem] sm:w-56">
                                <ProgressBar
                                  current={part.episodes_watched ?? 0}
                                  total={part.episode_count}
                                  status={part.library_status === 'completed' || (part.episodes_watched ?? 0) >= (part.episode_count ?? 0) ? 'completed' : 'watching'}
                                  showText={true}
                                  compact={true}
                                />
                              </div>
                            {/if}
                          </div>

                          <div class="flex items-center gap-2 shrink-0 self-end sm:self-auto">
                            {#if part.user_rating != null}
                              <span class="meta-chip !font-mono !font-semibold !text-emerald-300" title="Your rating">
                                <span>You ★ {part.user_rating}</span>
                              </span>
                            {/if}
                            {#if part.mal_score != null}
                              <span class="meta-chip !font-mono !font-semibold !text-indigo-200">
                                <Icon name="mal" className="w-5 h-5 shrink-0" />
                                <span>★ {part.mal_score.toFixed(2)}</span>
                              </span>
                            {/if}
                            {#if part.anilist_score != null}
                              <span class="meta-chip !font-mono !font-semibold !text-sky-300">
                                <Icon name="anilist" className="w-5 h-5 shrink-0" />
                                <span>{part.anilist_score}%</span>
                              </span>
                            {/if}
                            <span class="glass-control !h-7 !w-7 !px-0 text-slate-400 group-hover:text-indigo-300">
                              <Icon name="chevron-right" className="w-3.5 h-3.5" />
                            </span>
                          </div>
                        </a>
                      {/each}
                    </div>
                  </div>
                {/if}
              {/if}
            </div>
          {/each}
        </div>
      {:else}
        <!-- Unmapped Anime Fallback Row (Never Blocks Episode Tracking) -->
        <a
          href={buildSeasonHref(1)}
          class="glass-inset p-4 !border-indigo-400/40 hover:!border-indigo-400/65 transition-all flex flex-col sm:flex-row sm:items-center justify-between gap-4 group"
        >
          <div class="flex items-center gap-3.5 min-w-0">
            <div class="w-8 h-8 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/40 flex items-center justify-center text-xs font-extrabold font-mono shrink-0">
              1
            </div>
            {#if focalCoverImage}
              <img
                src={focalCoverImage}
                alt={focalTitle}
                class="w-12 h-[72px] rounded-[10px] object-cover border border-white/10 shrink-0"
              />
            {:else}
              <div class="w-12 h-[72px] rounded-[10px] bg-black/40 border border-white/10 flex items-center justify-center text-[10px] font-mono text-slate-500 shrink-0">
                S1
              </div>
            {/if}
            <div class="min-w-0 space-y-1">
              <div class="flex items-center gap-2">
                <span class="text-sm sm:text-base font-bold text-slate-100 group-hover:text-indigo-300 transition-colors truncate">
                  {focalTitle}
                </span>
                <span class="text-[10px] px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/35 font-bold uppercase">
                  Current
                </span>
              </div>
              <p class="text-xs text-slate-400">
                {focalEpisodes ? `${focalEpisodes} episodes` : 'Episodes'} · Native AniList Tracking
              </p>
              {#if focalEpisodes && focalEpisodes > 0 && focalEpisodesWatched > 0}
                <div class="pt-1.5 w-full max-w-[12rem] sm:w-64">
                  <ProgressBar
                    current={focalEpisodesWatched}
                    total={focalEpisodes}
                    status={focalLibraryStatus === 'completed' || focalEpisodesWatched >= focalEpisodes ? 'completed' : 'watching'}
                    showText={true}
                    compact={true}
                  />
                </div>
              {/if}
            </div>
          </div>

          <div class="flex items-center gap-2 shrink-0">
            {#if focalMalScore != null}
              <span class="glass-control !h-8 !px-2.5 !font-mono !text-indigo-200">
                <Icon name="mal" className="w-5 h-5 shrink-0" />
                <span>★ {focalMalScore.toFixed(2)}</span>
              </span>
            {/if}
            {#if focalAnilistScore != null}
              <span class="glass-control !h-8 !px-2.5 !font-mono !text-sky-300">
                <Icon name="anilist" className="w-5 h-5 shrink-0" />
                <span>{focalAnilistScore}%</span>
              </span>
            {/if}
            <span class="glass-control !h-8 !w-8 !px-0 text-slate-400 group-hover:text-indigo-300">
              <Icon name="chevron-right" className="w-4 h-4" />
            </span>
          </div>
        </a>
      {/if}

      <!-- Specials & OVAs (Season 0) Collapsible Drawer -->
      {#if specialsSeason && (specialsSeason.total_episodes > 0 || (specialsSeason.parts ?? []).length > 0)}
        {@const s0Poster = tmdbImageUrl(specialsSeason.poster_path ?? showMetadata?.poster_path)}
        <div class="glass-inset !border-purple-400/30 !bg-purple-500/[0.06] overflow-hidden transition-all">
          <button
            type="button"
            aria-expanded={s0Expanded}
            on:click={() => (s0Expanded = !s0Expanded)}
            class="w-full p-3.5 sm:p-4 text-left flex items-center justify-between gap-4 hover:bg-purple-500/10 transition-colors"
          >
            <div class="flex items-center gap-3.5 min-w-0">
              <div class="w-8 h-8 rounded-full bg-purple-500/20 text-purple-300 border border-purple-400/40 flex items-center justify-center text-xs font-bold font-mono shrink-0">
                S0
              </div>
              {#if s0Poster}
                <img
                  src={s0Poster}
                  alt={specialsSeason.name}
                  class="w-12 h-[72px] rounded-[10px] object-cover border border-purple-400/30 shrink-0"
                />
              {/if}
              <div class="min-w-0 space-y-1">
                <div class="text-sm font-bold text-purple-200 truncate">
                  {specialsSeason.name}
                </div>
                <p class="text-xs text-purple-300/80">
                  <span class="font-mono">{specialsSeason.total_episodes}</span> episodes • <span class="font-mono">{specialsSeason.mapped_anime_count}</span> mapped entries
                </p>
              </div>
            </div>

            <span class="glass-control !h-8 !w-8 !px-0 text-purple-200 transition-transform {s0Expanded ? 'rotate-180' : ''}">
              <Icon name="chevron-down" className="w-4 h-4" />
            </span>
          </button>

          {#if s0Expanded}
            <div class="px-4 pb-4 pt-1 space-y-2.5 border-t border-purple-400/20">
              <div class="flex items-center justify-between pt-2">
                <span class="text-xs font-semibold text-purple-200">Mapped Specials & OVAs</span>
                <a
                  href={buildSeasonHref(0)}
                  class="text-xs font-semibold text-purple-300 hover:text-purple-200 inline-flex items-center gap-1"
                >
                  <span>View all Season 0 episodes</span>
                  <Icon name="chevron-right" className="w-3.5 h-3.5" />
                </a>
              </div>

              {#each specialsSeason.parts ?? [] as part (part.anilist_id)}
                <a
                  href={buildSeasonHref(0, part.anilist_id)}
                  class="p-3 rounded-[12px] border transition-all flex flex-col sm:flex-row sm:items-center justify-between gap-3 group {part.is_focal
                    ? 'bg-purple-500/20 border-purple-400/50'
                    : 'bg-black/30 border-purple-400/20 hover:border-purple-400/40'}"
                >
                  <div class="space-y-0.5 min-w-0">
                    <div class="flex items-center gap-2 flex-wrap">
                      <span class="text-xs font-bold text-slate-100 group-hover:text-purple-300 transition-colors">
                        {part.part_label}
                      </span>
                      {#if part.is_focal}
                        <span class="text-[9px] px-1.5 py-0.5 rounded-full bg-purple-500/25 text-purple-200 border border-purple-400/40 font-bold uppercase">
                          Current
                        </span>
                      {/if}
                    </div>
                    <p class="text-[11px] text-slate-400 font-mono">
                      TMDB {formatEpisodeSpans(part.tmdb_episode_spans, 'Ep')}
                      · AniList {formatEpisodeSpans(part.anilist_episode_spans, 'Ep')}
                    </p>
                  </div>

                  <div class="flex items-center gap-2 shrink-0">
                    {#if part.user_rating != null}
                      <span class="meta-chip !font-mono !font-semibold !text-emerald-300" title="Your rating">
                        <span>You ★ {part.user_rating}</span>
                      </span>
                    {/if}
                    {#if part.mal_score != null}
                      <span class="meta-chip !font-mono !font-semibold !text-indigo-200">
                        <Icon name="mal" className="w-5 h-5 shrink-0" />
                        <span>★ {part.mal_score.toFixed(2)}</span>
                      </span>
                    {/if}
                    {#if part.anilist_score != null}
                      <span class="meta-chip !font-mono !font-semibold !text-sky-300">
                        <Icon name="anilist" className="w-5 h-5 shrink-0" />
                        <span>{part.anilist_score}%</span>
                      </span>
                    {/if}
                    <span class="glass-control !h-7 !w-7 !px-0 text-slate-400 group-hover:text-purple-300">
                      <Icon name="chevron-right" className="w-3.5 h-3.5" />
                    </span>
                  </div>
                </a>
              {/each}

              {#if specialsSeason.unmapped_ranges && specialsSeason.unmapped_ranges.length > 0}
                <div class="pt-2 text-[11px] text-slate-400 font-mono border-t border-purple-400/20">
                  Unmapped TMDB Specials: {formatEpisodeSpans(specialsSeason.unmapped_ranges, 'Ep')}
                </div>
              {/if}
            </div>
          {/if}
        </div>
      {/if}
    {/if}

    <!-- Empty state for standalone movie without franchise relations or other related entries -->
    {#if isStandaloneMovie && (!comparison.franchise_collection || (comparison.franchise_collection.parts?.length ?? 0) <= 1) && otherRelated.length === 0}
      <div class="glass-inset p-6 text-center text-xs text-slate-400">
        No related franchise entries found.
      </div>
    {/if}

    <!-- Part of the Franchise Collection (Linear/Chronological Universe Order) -->
    {#if comparison.franchise_collection && (comparison.franchise_collection.parts?.length ?? 0) > 1}
      <div class="pt-4 border-t border-white/[0.08] space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold text-slate-100">
            Part of the {comparison.franchise_collection.name}
          </h3>
          <span class="text-xs text-slate-400 font-mono">
            {comparison.franchise_collection.parts?.length ?? 0} entries
          </span>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-3">
          {#each comparison.franchise_collection.parts ?? [] as part (part.anilist_id)}
            <a
              href="/anime/{part.anilist_id}"
              class="glass-card-interactive !rounded-[16px] p-2.5 flex flex-col gap-2 group {part.is_current
                ? '!border-indigo-400/50 ring-1 ring-indigo-500/25'
                : 'hover:-translate-y-0.5'}"
            >
              <div class="aspect-[2/3] rounded-[12px] bg-[#080a12] overflow-hidden relative">
                {#if part.cover_image}
                  <img
                    src={part.cover_image}
                    alt={part.display_title}
                    class="w-full h-full object-cover group-hover:scale-[1.04] transition-transform duration-500"
                  />
                {:else}
                  <div class="w-full h-full flex items-center justify-center text-[10px] text-slate-600">
                    No Cover
                  </div>
                {/if}
                <div class="absolute top-1.5 left-1.5 flex flex-col gap-1">
                  <span class="px-1.5 py-0.5 rounded-[6px] bg-[#06070b]/85 border border-white/15 text-[9px] font-bold text-slate-100 uppercase">
                    {part.format ?? part.relation_type}
                  </span>
                  {#if part.is_current}
                    <span class="px-1.5 py-0.5 rounded-[6px] bg-indigo-500/90 border border-white/25 text-white text-[9px] font-black uppercase">
                      Current
                    </span>
                  {/if}
                </div>
              </div>

              <div class="space-y-1 flex-1 flex flex-col justify-between">
                <p class="text-xs font-semibold text-slate-100 line-clamp-2 min-h-[2.75em] leading-snug group-hover:text-indigo-300 transition-colors">
                  {part.display_title}
                </p>
                {#if (part.episodes ?? 0) > 0 && ((part.episodes_watched ?? 0) > 0 || part.library_status === 'completed')}
                  <div class="pt-1">
                    <ProgressBar
                      current={part.library_status === 'completed' && !part.episodes_watched ? (part.episodes ?? 0) : (part.episodes_watched ?? 0)}
                      total={part.episodes}
                      status={part.library_status === 'completed' || (part.episodes_watched ?? 0) >= (part.episodes ?? 0) ? 'completed' : (part.library_status ?? 'watching')}
                      showText={true}
                      compact={true}
                    />
                  </div>
                {/if}
                <div class="flex items-center justify-between gap-1 text-[10px] font-mono text-slate-400 pt-1.5 border-t border-white/[0.07]">
                  <span class="truncate">{part.episodes ? `${part.episodes} eps` : (part.start_date ? part.start_date.slice(0, 4) : part.relation_type)}</span>
                  <div class="flex items-center gap-2 shrink-0">
                    {#if part.anilist_score != null}
                      <span class="flex items-center gap-1 text-sky-300 font-semibold" title="AniList Score">
                        <Icon name="anilist" className="w-3.5 h-3.5 shrink-0" />
                        <span>{part.anilist_score}%</span>
                      </span>
                    {/if}
                    {#if part.mal_score != null}
                      <span class="flex items-center gap-1 text-amber-400 font-semibold" title="MAL Score">
                        <Icon name="mal" className="w-3.5 h-3.5 shrink-0" />
                        <span>{part.mal_score.toFixed(2)}</span>
                      </span>
                    {/if}
                  </div>
                </div>
              </div>
            </a>
          {/each}
        </div>
      </div>
    {/if}

    <!-- Other Related Entries Horizontal Strip (Zero Duplication) -->
    {#if otherRelated.length > 0}
      <div class="pt-4 border-t border-white/[0.08] space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-sm font-bold text-slate-100">
            Other Related Entries (Movies, Spin-offs, Picture Dramas)
          </h3>
          <span class="text-xs text-slate-400 font-mono">{otherRelated.length} entries</span>
        </div>

        <div class="flex gap-3 overflow-x-auto pb-2">
          {#each visibleRelated as rel (rel.anilist_id)}
            <a
              href="/anime/{rel.anilist_id}"
              class="w-36 sm:w-40 shrink-0 glass-card-interactive !rounded-[16px] p-2.5 hover:-translate-y-0.5 flex flex-col gap-2 group"
            >
              <div class="aspect-[2/3] rounded-[12px] bg-[#080a12] overflow-hidden relative">
                {#if rel.cover_image}
                  <img
                    src={rel.cover_image}
                    alt={rel.display_title}
                    class="w-full h-full object-cover group-hover:scale-[1.04] transition-transform duration-500"
                  />
                {:else}
                  <div class="w-full h-full flex items-center justify-center text-[10px] text-slate-600">
                    No Cover
                  </div>
                {/if}
                <span class="absolute top-1.5 left-1.5 px-1.5 py-0.5 rounded-[6px] bg-[#06070b]/85 border border-white/15 text-[9px] font-bold text-slate-100 uppercase">
                  {rel.format ?? rel.relation_type}
                </span>
              </div>

              <div class="space-y-1 flex-1 flex flex-col justify-between">
                <p class="text-xs font-semibold text-slate-100 line-clamp-2 min-h-[2.75em] leading-snug group-hover:text-indigo-300 transition-colors">
                  {rel.display_title}
                </p>
                <div class="flex items-center justify-between gap-1 text-[10px] font-mono text-slate-400 pt-1.5 border-t border-white/[0.07]">
                  <span class="truncate">{rel.episodes ? `${rel.episodes} eps` : rel.relation_type}</span>
                  <div class="flex items-center gap-2 shrink-0">
                    {#if rel.anilist_score != null}
                      <span class="flex items-center gap-1 text-sky-300 font-semibold" title="AniList Score">
                        <Icon name="anilist" className="w-3.5 h-3.5 shrink-0" />
                        <span>{rel.anilist_score}%</span>
                      </span>
                    {/if}
                    {#if rel.mal_score != null}
                      <span class="flex items-center gap-1 text-amber-400 font-semibold" title="MAL Score">
                        <Icon name="mal" className="w-3.5 h-3.5 shrink-0" />
                        <span>{rel.mal_score.toFixed(2)}</span>
                      </span>
                    {/if}
                  </div>
                </div>
              </div>
            </a>
          {/each}

          {#if !showAllRelated && hiddenRelatedCount > 0}
            <button
              type="button"
              on:click={() => (showAllRelated = true)}
              class="w-32 shrink-0 glass-inset border-dashed hover:border-indigo-400/50 text-xs font-semibold text-indigo-300 hover:text-indigo-200 flex flex-col items-center justify-center gap-1.5 p-4 transition-colors"
            >
              <span class="text-base font-mono font-bold">+{hiddenRelatedCount} more</span>
              <span class="text-[11px] text-slate-400">Show all &rarr;</span>
            </button>
          {/if}
        </div>
      </div>
    {/if}
  {/if}
</div>
