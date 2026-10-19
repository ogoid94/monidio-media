<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { goto } from '$app/navigation';
  import {
    api,
    type AnimeTmdbComparisonResponse,
    type AnimeComparisonEntryItem,
    type EpisodeRangeSpan
  } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import RatingInput from './RatingInput.svelte';

  export let anilistId: number;
  export let focalMediaId: string;
  export let watchedCounts: Record<number, number> = {};
  export let episodeRatings: Record<number, number> = {};

  const dispatch = createEventDispatcher<{ updated: void }>();

  let comparison: AnimeTmdbComparisonResponse | null = null;
  let loading = true;
  let error: string | null = null;
  let selectedTmdbId: number | null = null;

  // Emphasis toggle: 'main' (TMDB Seasons) vs 'anime' (AniList/MAL Entries)
  // Both views remain visible at all times (AC-1, AC-2).
  let emphasisMode: 'main' | 'anime' = 'main';
  let filterSeason: number | 'all' = 'all';

  // Active in-place selected TMDB season & highlighted episode numbers (Req 6, AC-7)
  let inspectedSeasonNumber: number | null = null;
  let highlightedTmdbEps: Set<number> = new Set();
  let disambiguationEntry: AnimeComparisonEntryItem | null = null;
  let busyEp: number | null = null;

  $: if (anilistId) {
    loadComparison(anilistId, selectedTmdbId);
  }

  async function loadComparison(aid: number, preferredId: number | null) {
    loading = true;
    error = null;
    try {
      const { data, error: apiErr } = await api.GET('/api/v1/anime/{anilist_id}/tmdb-comparison', {
        params: {
          path: { anilist_id: aid },
          query: preferredId ? { tmdb_id: preferredId } : undefined
        }
      });
      if (apiErr || !data) {
        error = 'Unable to load season comparison data.';
        comparison = null;
      } else {
        comparison = data;
        if (data.selected_tmdb_id !== undefined) {
          selectedTmdbId = data.selected_tmdb_id ?? null;
        }
        const focal = (data.anime_entries ?? []).find((e) => e.is_focal);
        const firstRule = focal?.mapped_rules?.[0];
        const shows = data.tmdb_shows ?? [];
        if (firstRule) {
          inspectedSeasonNumber = firstRule.season_number;
        } else if (shows.length === 1 && (shows[0].seasons ?? []).length > 0) {
          inspectedSeasonNumber = shows[0].seasons?.[0]?.season_number ?? 1;
        }
      }
    } catch (e: unknown) {
      error = e instanceof Error ? e.message : 'Network error while fetching comparison.';
      comparison = null;
    } finally {
      loading = false;
    }
  }

  function handleSelectTmdbShow(tmdbId: number) {
    selectedTmdbId = tmdbId;
    loadComparison(anilistId, tmdbId);
  }

  function formatSpans(spans?: EpisodeRangeSpan[] | null): string {
    if (!spans || spans.length === 0) return 'Unmapped';
    return spans
      .map((s) =>
        s.end === null || s.end === undefined
          ? `Ep ${s.start}+`
          : s.start === s.end
            ? `Ep ${s.start}`
            : `Ep ${s.start}–${s.end}`
      )
      .join(', ');
  }

  function navigateToTmdbRange(
    tmdbId: number,
    seasonNumber: number,
    ranges?: EpisodeRangeSpan[]
  ) {
    if (selectedTmdbId !== tmdbId && (comparison?.tmdb_shows ?? []).some((s) => s.tmdb_id === tmdbId)) {
      selectedTmdbId = tmdbId;
    }
    inspectedSeasonNumber = seasonNumber;
    const epSet = new Set<number>();
    for (const span of ranges ?? []) {
      const end = span.end ?? span.start;
      for (let ep = span.start; ep <= end; ep++) {
        epSet.add(ep);
      }
    }
    highlightedTmdbEps = epSet;
    disambiguationEntry = null;

    if (typeof document !== 'undefined') {
      setTimeout(() => {
        const firstEp = epSet.size > 0 ? Math.min(...Array.from(epSet)) : null;
        const elId = firstEp
          ? `tmdb-ep-${tmdbId}-s${seasonNumber}-e${firstEp}`
          : `tmdb-season-inspector-${tmdbId}-s${seasonNumber}`;
        document.getElementById(elId)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }, 50);
    }
  }

  function handleAnimeEntryClick(entryId: number) {
    const entry = (comparison?.anime_entries ?? []).find((e) => e.anilist_id === entryId);
    if (!entry) return;

    const mappedRules = entry.mapped_rules ?? [];
    // Conflicting or multi-range mappings must never silently guess a single destination (Req 6, Req 7, AC-8)
    if (entry.mapping_status === 'conflicting' || mappedRules.length > 1) {
      disambiguationEntry = entry;
      return;
    }

    if (mappedRules.length === 1) {
      const rule = mappedRules[0];
      navigateToTmdbRange(rule.tmdb_id, rule.season_number, rule.tmdb_ranges);
      return;
    }

    // Unmapped entry fallback: navigate to existing AniList detail page if different from current
    if (entry.anilist_id !== anilistId) {
      goto(`/anime/${entry.anilist_id}`);
    }
  }

  async function logFocalEpisodeWatch(epNum: number) {
    busyEp = epNum;
    try {
      const { response } = await api.POST('/api/v1/watch-events', {
        body: {
          media_id: focalMediaId,
          season_number: null,
          episode_number: epNum
        }
      });
      if (response.ok) {
        dispatch('updated');
      }
    } finally {
      busyEp = null;
    }
  }

  $: activeShow = (() => {
    const shows = comparison?.tmdb_shows ?? [];
    if (!comparison || shows.length === 0) return null;
    if (selectedTmdbId != null) {
      return shows.find((s) => s.tmdb_id === selectedTmdbId) ?? null;
    }
    // Do not silently pick tmdb_shows[0] when conflicting shows exist
    if (comparison.has_conflicting_tmdb_shows) return null;
    return shows[0];
  })();

  $: inspectedSeason =
    activeShow && inspectedSeasonNumber != null
      ? (activeShow.seasons ?? []).find((s) => s.season_number === inspectedSeasonNumber) ?? null
      : null;

  $: filteredRows = (comparison?.alignment_rows ?? []).filter((r) => {
    if (filterSeason === 'all') return true;
    return r.tmdb_block?.season_number === filterSeason || r.tmdb_block === null;
  });
</script>

<div class="rounded-3xl bg-neutral-900 border border-neutral-800 p-5 md:p-6 space-y-6 shadow-xl">
  <!-- Header, Dataset Status, and Emphasis Toggle -->
  <div class="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-4 border-b border-neutral-800">
    <div class="space-y-1">
      <div class="flex items-center gap-2.5 flex-wrap">
        <h2 class="text-lg font-bold text-neutral-100">Season & Cour Comparison</h2>
        <span class="text-xs px-2 py-0.5 rounded-full bg-cyan-950/60 text-cyan-400 border border-cyan-800/50 font-medium">
          AniBridge
        </span>
        {#if comparison?.dataset_status}
          <span
            class="px-2.5 py-0.5 rounded-full text-xs font-medium border {comparison.dataset_status.state === 'ready'
              ? 'bg-emerald-950/70 text-emerald-300 border-emerald-800'
              : comparison.dataset_status.state === 'degraded'
                ? 'bg-amber-950/70 text-amber-300 border-amber-800'
                : 'bg-neutral-950 text-neutral-400 border-neutral-800'}"
          >
            {comparison.dataset_status.state === 'ready'
              ? `Dataset v${comparison.dataset_status.dataset_version ?? 'latest'}`
              : comparison.dataset_status.state === 'degraded'
                ? `Cached Dataset (${comparison.dataset_status.dataset_version ?? 'last good'})`
                : 'Dataset Not Imported'}
          </span>
        {/if}
      </div>
      <p class="text-xs text-neutral-400">
        Cross-provider alignment between <span class="text-cyan-400 font-medium">TMDB Seasons (Main View)</span> and <span class="text-sky-400 font-medium">AniList / MAL Entries (Anime View)</span>.
      </p>
    </div>

    <!-- Emphasis Toggle (Both Views Always Stay Visible) -->
    <div class="inline-flex rounded-xl bg-neutral-950 p-1 border border-neutral-800 text-xs self-start md:self-auto">
      <button
        type="button"
        aria-pressed={emphasisMode === 'main'}
        on:click={() => (emphasisMode = 'main')}
        class="px-3 py-1.5 rounded-lg transition-colors font-semibold {emphasisMode === 'main'
          ? 'bg-cyan-950 text-cyan-300 border border-cyan-700/60 shadow'
          : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Emphasize Main View (TMDB)
      </button>
      <button
        type="button"
        aria-pressed={emphasisMode === 'anime'}
        on:click={() => (emphasisMode = 'anime')}
        class="px-3 py-1.5 rounded-lg transition-colors font-semibold {emphasisMode === 'anime'
          ? 'bg-sky-950 text-sky-300 border border-sky-700/60 shadow'
          : 'text-neutral-400 hover:text-neutral-200'}"
      >
        Emphasize Anime View (AniList)
      </button>
    </div>
  </div>

  <!-- Distinguish Dataset Error vs Unavailable vs Missing Mapping (Req 7) -->
  {#if comparison?.dataset_status.state === 'degraded' && comparison.dataset_status.last_refresh_error}
    <div class="p-3.5 rounded-xl bg-amber-950/30 border border-amber-800/60 text-xs text-amber-200">
      Last AniBridge dataset refresh failed ({comparison.dataset_status.last_refresh_error}); continuing to use the last successfully imported dataset.
    </div>
  {:else if comparison?.dataset_status.state === 'unavailable'}
    <div class="p-3.5 rounded-xl bg-neutral-950 border border-neutral-800 text-xs text-neutral-400">
      No AniBridge dataset has been imported yet. Both views remain available below without cross-provider alignment.
    </div>
  {/if}

  {#if loading}
    <div class="p-8 text-center text-sm text-neutral-400 flex flex-col items-center justify-center gap-2">
      <div class="w-6 h-6 border-2 border-cyan-500 border-t-transparent rounded-full animate-spin"></div>
      <span>Aligning cross-provider seasons and episode ranges...</span>
    </div>
  {:else if error}
    <div class="p-4 rounded-2xl bg-rose-950/30 border border-rose-900/50 text-xs text-rose-300">
      {error}
    </div>
  {:else if comparison}
    <!-- Conflicting TMDB Shows Disambiguation Bar -->
    {#if comparison.has_conflicting_tmdb_shows}
      <div class="p-4 rounded-2xl bg-amber-950/20 border border-amber-800/60 space-y-2.5">
        <div class="text-xs font-semibold text-amber-300">
          Multiple conflicting TMDB shows map to this anime entry. Choose which TMDB show to inspect:
        </div>
        <div class="flex flex-wrap gap-2">
          {#each comparison.tmdb_shows as show (show.tmdb_id)}
            <button
              type="button"
              on:click={() => handleSelectTmdbShow(show.tmdb_id)}
              class="px-3 py-1.5 rounded-xl text-xs font-semibold border transition-all {selectedTmdbId === show.tmdb_id
                ? 'bg-cyan-500 text-neutral-950 border-cyan-400'
                : 'bg-neutral-950 text-neutral-200 border-neutral-800 hover:border-cyan-500/50'}"
            >
              {show.name} (#TMDB {show.tmdb_id})
            </button>
          {/each}
        </div>
      </div>
    {/if}

    <!-- TMDB Season Filter Bar -->
    {#if activeShow && (activeShow.seasons ?? []).length > 0}
      <div class="flex items-center gap-1.5 flex-wrap text-xs bg-neutral-950 p-3 rounded-2xl border border-neutral-800">
        <span class="text-neutral-400 font-semibold mr-1">TMDB Seasons:</span>
        <button
          type="button"
          on:click={() => (filterSeason = 'all')}
          class="px-2.5 py-1 rounded-lg border font-medium transition-colors {filterSeason === 'all'
            ? 'bg-cyan-950 text-cyan-300 border-cyan-700'
            : 'bg-neutral-900 text-neutral-400 border-neutral-800 hover:text-neutral-200'}"
        >
          All Seasons
        </button>
        {#each activeShow.seasons ?? [] as s (s.season_number)}
          <button
            type="button"
            on:click={() => {
              filterSeason = s.season_number;
              if (activeShow) {
                navigateToTmdbRange(activeShow.tmdb_id, s.season_number, []);
              }
            }}
            class="px-2.5 py-1 rounded-lg border font-medium transition-colors {inspectedSeasonNumber === s.season_number
              ? 'bg-cyan-600 text-white border-cyan-400'
              : 'bg-neutral-900 text-neutral-400 border-neutral-800 hover:text-neutral-200'}"
          >
            {s.scope.toUpperCase()} · {s.name} ({s.mapped_episode_count}/{s.episode_count})
          </button>
        {/each}
      </div>
    {/if}

    <!-- Side-by-Side Column Headers (Always Visible in Both Emphasis States) -->
    <div class="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <div
        class="{emphasisMode === 'main'
          ? 'lg:col-span-7 bg-cyan-950/20 border-cyan-500/50 ring-1 ring-cyan-500/30'
          : 'lg:col-span-5 bg-neutral-950/70 border-cyan-900/40'} p-3.5 rounded-2xl border flex items-center justify-between transition-all"
      >
        <div class="flex items-center gap-2">
          <Icon name="tmdb" className="w-8 h-4" />
          <span class="text-xs font-bold uppercase tracking-wider text-cyan-300">
            Main View · TMDB Seasons & Episodes
          </span>
        </div>
        <span class="text-[10px] font-bold uppercase px-2 py-0.5 rounded bg-cyan-500/20 text-cyan-300">
          {emphasisMode === 'main' ? 'Emphasized' : 'Visible'}
        </span>
      </div>

      <div
        class="{emphasisMode === 'anime'
          ? 'lg:col-span-7 bg-sky-950/20 border-sky-500/50 ring-1 ring-sky-500/30'
          : 'lg:col-span-5 bg-neutral-950/70 border-sky-900/40'} p-3.5 rounded-2xl border flex items-center justify-between transition-all"
      >
        <div class="flex items-center gap-2">
          <Icon name="anilist" className="w-4 h-4" />
          <Icon name="mal" className="w-7 h-3.5" />
          <span class="text-xs font-bold uppercase tracking-wider text-sky-300">
            Anime View · AniList & MAL Entries
          </span>
        </div>
        <span class="text-[10px] font-bold uppercase px-2 py-0.5 rounded bg-sky-500/20 text-sky-300">
          {emphasisMode === 'anime' ? 'Emphasized' : 'Visible'}
        </span>
      </div>
    </div>

    <!-- Proportional Alignment Rows -->
    <div class="space-y-3">
      {#each filteredRows as row (row.row_id)}
        <div
          class="rounded-2xl border p-4 transition-all space-y-3 {row.is_conflicting
            ? 'bg-amber-950/15 border-amber-700/60'
            : 'bg-neutral-950 border-neutral-800'}"
        >
          <div class="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
            <!-- Left Cell: Main View (TMDB Season Block) -->
            <div
              class="{emphasisMode === 'main' ? 'lg:col-span-7' : 'lg:col-span-5'} flex flex-col"
            >
              {#if row.tmdb_block}
                {@const tb = row.tmdb_block}
                <div
                  class="flex-1 p-3.5 rounded-xl border flex flex-col justify-between gap-2 {emphasisMode === 'main'
                    ? 'bg-cyan-950/30 border-cyan-500/50'
                    : 'bg-cyan-950/15 border-cyan-800/40'}"
                >
                  <div class="flex items-center justify-between gap-2 flex-wrap">
                    <button
                      type="button"
                      on:click={() => navigateToTmdbRange(tb.tmdb_id, tb.season_number, tb.episode_ranges)}
                      class="flex items-center gap-2 text-left hover:text-cyan-300 transition-colors"
                    >
                      <span class="px-2 py-0.5 rounded bg-cyan-500/20 text-cyan-300 font-bold text-xs border border-cyan-500/30 font-mono">
                        {tb.season_scope.toUpperCase()}
                      </span>
                      <span class="text-sm font-semibold text-neutral-100">{tb.season_name}</span>
                    </button>

                    <div class="flex items-center gap-1.5">
                      {#if row.ratio_label && row.ratio_label !== '1:1'}
                        <span class="text-[10px] px-2 py-0.5 rounded bg-violet-500/20 text-violet-300 font-mono font-bold border border-violet-500/30">
                          {row.ratio_label}
                        </span>
                      {/if}
                      <span
                        class="text-[10px] px-2 py-0.5 rounded font-semibold border {tb.is_mapped
                          ? 'bg-emerald-950/60 text-emerald-300 border-emerald-700/50'
                          : 'bg-amber-950/60 text-amber-300 border-amber-700/50'}"
                      >
                        {tb.is_mapped ? 'Mapped' : 'Unmapped TMDB'}
                      </span>
                    </div>
                  </div>

                  <div class="text-xs text-neutral-300 font-mono">
                    TMDB {formatSpans(tb.episode_ranges)}
                    <span class="text-neutral-500 font-sans">({tb.episode_count} eps)</span>
                  </div>
                </div>
              {:else}
                <div class="flex-1 p-3.5 rounded-xl border border-dashed border-neutral-800 bg-neutral-900/40 flex items-center justify-center text-xs text-neutral-500">
                  Unmapped in TMDB (No AniBridge season mapping)
                </div>
              {/if}
            </div>

            <!-- Right Cell: Anime View (AniList Entries + Retained MAL Associations) -->
            <div
              class="{emphasisMode === 'anime' ? 'lg:col-span-7' : 'lg:col-span-5'} flex flex-col"
            >
              {#if row.anime_blocks && row.anime_blocks.length > 0}
                <div class="flex-1 space-y-2 flex flex-col justify-between">
                  {#each row.anime_blocks as ab}
                    <div
                      class="p-3.5 rounded-xl border transition-all space-y-2 {ab.is_focal
                        ? 'bg-sky-950/35 border-sky-500/60 ring-1 ring-sky-500/30'
                        : 'bg-neutral-900/70 border-neutral-800'}"
                    >
                      <div class="flex items-center justify-between gap-2 flex-wrap">
                        <button
                          type="button"
                          on:click={() => handleAnimeEntryClick(ab.anilist_id)}
                          class="text-sm font-semibold text-neutral-100 hover:text-sky-300 transition-colors text-left flex items-center gap-1.5"
                        >
                          <span>{ab.display_title}</span>
                          {#if ab.is_focal}
                            <span class="text-[9px] px-1.5 py-0.5 rounded-full bg-sky-500/20 text-sky-300 font-bold border border-sky-500/30 uppercase">
                              Current
                            </span>
                          {/if}
                        </button>

                        <span
                          class="text-[10px] px-2 py-0.5 rounded font-semibold uppercase border {ab.mapping_status === 'complete'
                            ? 'bg-emerald-950/60 text-emerald-300 border-emerald-700/50'
                            : ab.mapping_status === 'partial'
                              ? 'bg-amber-950/60 text-amber-300 border-amber-700/50'
                              : ab.mapping_status === 'conflicting'
                                ? 'bg-rose-950/60 text-rose-300 border-rose-700/50'
                                : 'bg-neutral-900 text-neutral-400 border-neutral-700 border-dashed'}"
                        >
                          {ab.mapping_status}
                        </span>
                      </div>

                      <div class="flex items-center justify-between gap-2 flex-wrap text-xs">
                        <span class="text-sky-300 font-mono">
                          AniList {formatSpans(ab.episode_ranges)}
                          {#if ab.episodes_total}
                            <span class="text-neutral-500 font-sans">/ {ab.episodes_total} eps</span>
                          {/if}
                        </span>

                        <!-- Retained AniList + MAL Scores & Links (Req 1 & Req 5) -->
                        <div class="flex items-center gap-2.5 text-[11px]">
                          <a
                            href={ab.anilist_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            class="inline-flex items-center gap-1 text-sky-400 hover:underline"
                          >
                            <Icon name="anilist" className="w-3.5 h-3.5" />
                            <span>{ab.anilist_score != null ? `${ab.anilist_score}%` : `AL #${ab.anilist_id}`}</span>
                          </a>
                          {#if ab.mal_id || ab.mal_url}
                            <a
                              href={ab.mal_url ?? `https://myanimelist.net/anime/${ab.mal_id}`}
                              target="_blank"
                              rel="noopener noreferrer"
                              class="inline-flex items-center gap-1 text-indigo-300 hover:underline"
                            >
                              <Icon name="mal" className="w-6 h-3" />
                              <span>{ab.mal_score != null ? `★ ${ab.mal_score.toFixed(2)}` : `MAL #${ab.mal_id}`}</span>
                            </a>
                          {/if}
                          {#if !ab.is_focal}
                            <a
                              href="/anime/{ab.anilist_id}"
                              class="text-indigo-400 hover:text-indigo-300 font-semibold"
                            >
                              Detail →
                            </a>
                          {/if}
                        </div>
                      </div>
                    </div>
                  {/each}
                </div>
              {:else}
                <div class="flex-1 p-3.5 rounded-xl border border-dashed border-neutral-800 bg-neutral-900/40 flex items-center justify-center text-xs text-neutral-500">
                  No AniList entry mapped to this TMDB episode range
                </div>
              {/if}
            </div>
          </div>

          {#if row.is_conflicting && row.conflict_reason}
            <div class="p-2.5 rounded-xl bg-amber-950/30 border border-amber-800/50 text-xs text-amber-300">
              <strong>Conflict:</strong> {row.conflict_reason}
            </div>
          {/if}
        </div>
      {/each}
    </div>

    <!-- Disambiguation Prompt When an Anime Entry Maps to Multiple TMDB Seasons/Ranges (Req 6 & AC-8) -->
    {#if disambiguationEntry}
      <div class="p-4 rounded-2xl bg-neutral-950 border border-sky-500/50 space-y-3">
        <div class="flex items-center justify-between">
          <h3 class="text-xs font-bold text-sky-300">
            Choose TMDB Destination for "{disambiguationEntry.display_title}"
          </h3>
          <button
            type="button"
            on:click={() => (disambiguationEntry = null)}
            class="text-xs text-neutral-400 hover:text-white"
          >
            Close ✕
          </button>
        </div>
        <div class="flex flex-wrap gap-2">
          {#each disambiguationEntry.mapped_rules as rule}
            <button
              type="button"
              on:click={() =>
                navigateToTmdbRange(rule.tmdb_id, rule.season_number, rule.tmdb_ranges)}
              class="px-3 py-1.5 rounded-xl bg-cyan-950/60 hover:bg-cyan-900/70 border border-cyan-700/60 text-xs text-cyan-200 font-medium"
            >
              TMDB #{rule.tmdb_id} · {rule.season_scope.toUpperCase()} ({formatSpans(rule.tmdb_ranges)})
              ← AL ({formatSpans(rule.anilist_ranges)})
            </button>
          {/each}
          {#if disambiguationEntry.anilist_id !== anilistId}
            <a
              href="/anime/{disambiguationEntry.anilist_id}"
              class="px-3 py-1.5 rounded-xl bg-neutral-900 border border-neutral-700 text-xs text-neutral-200"
            >
              Open Anime Entry Page →
            </a>
          {/if}
        </div>
      </div>
    {/if}

    <!-- Main View Season Episode List & Canonical Tracking (Req 1, Req 5, Req 6, AC-11) -->
    {#if activeShow && inspectedSeason}
      <div
        id="tmdb-season-inspector-{activeShow.tmdb_id}-s{inspectedSeason.season_number}"
        class="pt-4 border-t border-neutral-800 space-y-3"
      >
        <div class="flex items-center justify-between flex-wrap gap-2">
          <h3 class="text-sm font-bold text-neutral-100">
            <span class="text-cyan-400 font-mono">{inspectedSeason.scope.toUpperCase()}</span>
            · {inspectedSeason.name} Episodes ({inspectedSeason.mapped_episode_count}/{inspectedSeason.episode_count} mapped)
          </h3>
          <a
            href={activeShow.tmdb_url}
            target="_blank"
            rel="noopener noreferrer"
            class="text-xs text-cyan-400 hover:underline"
          >
            Open on TMDB ↗
          </a>
        </div>

        <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
          {#each inspectedSeason.episodes ?? [] as ep (ep.episode_number)}
            {@const focalMaps = (ep.mapped_anilist_episodes ?? []).filter((m) => m.anilist_id === anilistId)}
            {@const isHighlighted = highlightedTmdbEps.has(ep.episode_number)}
            <div
              id="tmdb-ep-{activeShow?.tmdb_id ?? 0}-s{inspectedSeason.season_number}-e{ep.episode_number}"
              class="p-3 rounded-xl border flex flex-col justify-between gap-2 transition-all {isHighlighted
                ? 'ring-2 ring-cyan-400 bg-cyan-950/30 border-cyan-500/60'
                : ep.is_mapped
                  ? 'bg-neutral-950 border-neutral-800'
                  : 'bg-neutral-950/40 border-dashed border-neutral-800 opacity-75'}"
            >
              <div class="space-y-1">
                <div class="flex items-center justify-between gap-2">
                  <span class="text-xs font-mono font-bold text-cyan-300">
                    {inspectedSeason.scope.toUpperCase()}E{ep.episode_number}
                  </span>
                  {#if ep.is_conflicting}
                    <span class="text-[10px] px-1.5 py-0.5 rounded bg-rose-500/20 text-rose-300 font-bold">
                      Conflict
                    </span>
                  {:else if ep.is_mapped}
                    <span class="text-[10px] px-1.5 py-0.5 rounded bg-sky-500/15 text-sky-300 font-mono">
                      AL {(ep.mapped_anilist_episodes ?? []).map((m) => `#${m.anilist_id} E${m.episode_number}`).join(', ')}
                    </span>
                  {:else}
                    <span class="text-[10px] px-1.5 py-0.5 rounded bg-neutral-900 text-neutral-500">
                      Unmapped
                    </span>
                  {/if}
                </div>
                <p class="text-xs font-medium text-neutral-200 line-clamp-1">{ep.name}</p>
              </div>

              {#if focalMaps.length > 0}
                <div class="pt-2 border-t border-neutral-800/80 space-y-1.5">
                  {#each focalMaps as fm (fm.episode_number)}
                    {@const count = watchedCounts[fm.episode_number] ?? 0}
                    <div class="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        disabled={busyEp === fm.episode_number}
                        on:click={() => logFocalEpisodeWatch(fm.episode_number)}
                        class="px-2.5 py-1 rounded-lg text-[11px] font-semibold transition-colors {count > 0
                          ? 'bg-emerald-950/70 text-emerald-300 border border-emerald-700/50'
                          : 'bg-indigo-600 hover:bg-indigo-500 text-white'}"
                      >
                        {busyEp === fm.episode_number
                          ? '...'
                          : count > 0
                            ? `✓ AL Ep ${fm.episode_number} (${count}×)`
                            : `Mark AL Ep ${fm.episode_number}`}
                      </button>

                      <RatingInput
                        mediaId={focalMediaId}
                        episodeNumber={fm.episode_number}
                        rating={episodeRatings[fm.episode_number] ?? null}
                        label="Rate"
                        on:change={() => dispatch('updated')}
                      />
                    </div>
                  {/each}
                </div>
              {/if}
            </div>
          {/each}
        </div>
      </div>
    {/if}
  {/if}
</div>

``
