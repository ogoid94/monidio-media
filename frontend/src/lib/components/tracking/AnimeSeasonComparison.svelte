<script lang="ts">
  import { onDestroy } from 'svelte';
  import {
    api,
    type AnimeTmdbComparisonResponse
  } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import RelatedCard from './anime/RelatedCard.svelte';
  import ScoreBadges from './anime/ScoreBadges.svelte';
  import SeasonPartRow from './anime/SeasonPartRow.svelte';
  import SeasonRow from './anime/SeasonRow.svelte';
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

  /** A late answer must not reach the page of another anime through the bound values. */
  let destroyed = false;
  onDestroy(() => (destroyed = true));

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
      if (destroyed || aid !== anilistId) return;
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
      if (!preserveUiState && !destroyed) {
        error = e instanceof Error ? e.message : 'Network error while fetching season comparison.';
        comparison = null;
        showMetadata = null;
      }
    } finally {
      if (!preserveUiState && aid === anilistId) {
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
  $: isMapped = [...mainSeasons, specialsSeason].some((s) => s?.parts?.some((p) => p.is_focal));
  // Titles already shown in the franchise row are not repeated below it
  $: franchiseParts = comparison?.franchise_collection?.parts ?? [];
  $: showFranchise = franchiseParts.length > 1;
  $: otherRelated = (comparison?.other_related_entries ?? []).filter(
    (entry) => !showFranchise || !franchiseParts.some((p) => p.anilist_id === entry.anilist_id)
  );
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
            class="glass-control !h-8 !px-3 !text-xs text-indigo-300"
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

      <div class="space-y-3">
        {#if !isMapped}
          <!-- This entry has no TMDB season: its own episodes can still be tracked -->
          <div class="glass-inset overflow-hidden !border-indigo-400/40">
            <SeasonRow
              number={mainSeasons.length > 0 ? null : 1}
              name={focalTitle}
              detail={[
                focalEpisodes ? `${focalEpisodes} episodes` : 'Episodes',
                mainSeasons.length > 0 ? 'not on TMDB' : ''
              ]
                .filter(Boolean)
                .join(' · ')}
              posterUrl={focalCoverImage}
              href={buildSeasonHref(1, mainSeasons.length > 0 ? anilistId : null)}
              current
              watched={focalEpisodesWatched}
              total={focalEpisodes ?? 0}
              completed={focalLibraryStatus === 'completed'}
            >
              <ScoreBadges mal={focalMalScore} anilist={focalAnilistScore} />
            </SeasonRow>
          </div>
        {/if}
        {#each mainSeasons as season (season.season_number)}
          {@const parts = season.parts ?? []}
          {@const current = parts.some((p) => p.is_focal)}
          {@const expanded = Boolean(expandedSeasons[season.season_number])}
          {@const partTitle = parts[0]?.display_title}
          <div
            class="glass-inset overflow-hidden transition-all {current
              ? '!border-indigo-400/45 ring-1 ring-indigo-500/20'
              : 'hover:border-white/15'}"
          >
            <SeasonRow
              number={season.season_number}
              name={season.name}
              detail={season.is_multi_part
                ? `${season.episode_count} episodes · ${parts.length} anime parts`
                : `${season.episode_count} episodes${partTitle && partTitle !== season.name ? ` · ${partTitle}` : ''}`}
              posterUrl={tmdbImageUrl(season.poster_path ?? showMetadata?.poster_path)}
              href={season.is_multi_part ? null : buildSeasonHref(season.season_number)}
              {expanded}
              {current}
              watched={season.episodes_watched ?? 0}
              total={season.episode_count}
              note={season.status_note}
              on:click={() => season.is_multi_part && toggleSeason(season.season_number)}
            >
              <ScoreBadges
                you={season.is_multi_part ? null : season.user_rating}
                tmdb={season.tmdb_score}
                imdb={season.imdb_score}
                mal={season.is_multi_part ? null : season.mal_score}
                anilist={season.is_multi_part ? null : season.anilist_score}
              />
            </SeasonRow>

            {#if season.is_multi_part && expanded}
              <div class="px-4 pb-4 pt-1">
                <div class="ml-4 sm:ml-10 pl-4 sm:pl-6 border-l-2 border-indigo-400/40 space-y-2.5">
                  <div
                    class="p-3 rounded-[12px] bg-white/[0.03] border border-white/[0.08] flex flex-wrap items-center justify-between gap-3"
                  >
                    <div class="space-y-0.5">
                      <span class="text-xs font-bold text-slate-100">All Episodes</span>
                      <p class="text-[11px] text-slate-400 font-mono">
                        Episodes 1–{season.episode_count}
                      </p>
                    </div>
                    <a href={buildSeasonHref(season.season_number)} class="glass-control !h-8">
                      <span>View all episodes</span>
                      <Icon name="chevron-right" className="w-3.5 h-3.5" />
                    </a>
                  </div>

                  {#each parts as part (part.anilist_id)}
                    <SeasonPartRow
                      {part}
                      href={buildSeasonHref(season.season_number, part.anilist_id)}
                      detail={formatEpisodeSpans(part.tmdb_episode_spans, 'Episodes')}
                    />
                  {/each}
                </div>
              </div>
            {/if}
          </div>
        {/each}
      </div>

      {#if specialsSeason && (specialsSeason.total_episodes > 0 || (specialsSeason.parts ?? []).length > 0)}
        <div class="glass-inset overflow-hidden transition-all hover:border-white/15">
          <SeasonRow
            number={0}
            name={specialsSeason.name}
            detail="{specialsSeason.total_episodes} episodes · {specialsSeason.mapped_anime_count} mapped entries"
            posterUrl={tmdbImageUrl(specialsSeason.poster_path ?? showMetadata?.poster_path)}
            expanded={s0Expanded}
            on:click={() => (s0Expanded = !s0Expanded)}
          />

          {#if s0Expanded}
            <div class="px-4 pb-4 pt-1 space-y-2.5 border-t border-white/[0.08]">
              <div class="flex items-center justify-between pt-2">
                <span class="text-xs font-semibold text-slate-200">Mapped Specials &amp; OVAs</span>
                <a
                  href={buildSeasonHref(0)}
                  class="text-xs font-semibold text-indigo-400 hover:text-indigo-300 inline-flex items-center gap-1"
                >
                  <span>View all Season 0 episodes</span>
                  <Icon name="chevron-right" className="w-3.5 h-3.5" />
                </a>
              </div>

              {#each specialsSeason.parts ?? [] as part (part.anilist_id)}
                <SeasonPartRow
                  {part}
                  href={buildSeasonHref(0, part.anilist_id)}
                  detail="TMDB {formatEpisodeSpans(part.tmdb_episode_spans, 'Ep')} · AniList {formatEpisodeSpans(part.anilist_episode_spans, 'Ep')}"
                />
              {/each}

              {#if specialsSeason.unmapped_ranges && specialsSeason.unmapped_ranges.length > 0}
                <div class="pt-2 text-[11px] text-slate-400 font-mono border-t border-white/[0.08]">
                  Unmapped TMDB Specials: {formatEpisodeSpans(specialsSeason.unmapped_ranges, 'Ep')}
                </div>
              {/if}
            </div>
          {/if}
        </div>
      {/if}
    {/if}

    <!-- Empty state for standalone movie without franchise relations or other related entries -->
    {#if isStandaloneMovie && !showFranchise && otherRelated.length === 0}
      <div class="glass-inset p-6 text-center text-xs text-slate-400">
        No related franchise entries found.
      </div>
    {/if}

    <!-- Part of the Franchise Collection (Linear/Chronological Universe Order) -->
    {#if comparison.franchise_collection && showFranchise}
      <div class="pt-4 border-t border-white/[0.08] space-y-3">
        <div class="flex items-center justify-between gap-3">
          <h3 class="text-sm font-bold text-slate-100">
            Part of the {comparison.franchise_collection.name}
          </h3>
          <span class="text-xs text-slate-400 font-mono shrink-0">
            {franchiseParts.length} entries
          </span>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-3">
          {#each franchiseParts as part (part.anilist_id)}
            <RelatedCard entry={part} />
          {/each}
        </div>
      </div>
    {/if}

    <!-- Other Related Entries Horizontal Strip (Zero Duplication) -->
    {#if otherRelated.length > 0}
      <div class="pt-4 border-t border-white/[0.08] space-y-3">
        <div class="flex items-center justify-between gap-3">
          <h3 class="text-sm font-bold text-slate-100">
            Other Related Entries (Movies, Spin-offs, Picture Dramas)
          </h3>
          <span class="text-xs text-slate-400 font-mono shrink-0">{otherRelated.length} {otherRelated.length === 1 ? 'entry' : 'entries'}</span>
        </div>

        <div class="flex gap-3 overflow-x-auto pb-2">
          {#each visibleRelated as entry (entry.anilist_id)}
            <div class="w-36 sm:w-40 shrink-0 grid">
              <RelatedCard {entry} />
            </div>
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
