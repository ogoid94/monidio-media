<script lang="ts">
  import {
    api,
    type AnimeTmdbComparisonResponse,
    type ComparisonAlignmentRow,
    type TmdbShowComparisonItem,
    type AnimeComparisonEntryItem,
    type EpisodeRangeSpan
  } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let anilistId: number;
  export let onSelectAnime: ((id: number) => void) | undefined = undefined;

  let comparison: AnimeTmdbComparisonResponse | null = null;
  let loading = true;
  let error: string | null = null;
  let selectedTmdbId: number | null = null;
  let emphasisMode: 'split' | 'main' | 'anime' = 'split';
  let filterSeason: number | 'all' = 'all';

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
        if (data.selected_tmdb_id && selectedTmdbId !== data.selected_tmdb_id) {
          selectedTmdbId = data.selected_tmdb_id;
        }
      }
    } catch (e: any) {
      error = e?.message ?? 'Network error while fetching comparison.';
      comparison = null;
    } finally {
      loading = false;
    }
  }

  function handleSelectTmdbShow(tmdbId: number) {
    selectedTmdbId = tmdbId;
    loadComparison(anilistId, tmdbId);
  }

  function handleNavigateAnime(targetAnilistId: number) {
    if (onSelectAnime) {
      onSelectAnime(targetAnilistId);
    }
  }

  function formatSpans(spans?: EpisodeRangeSpan[] | null): string {
    if (!spans || spans.length === 0) return 'None';
    return spans
      .map((s) => (s.start === s.end ? `Ep ${s.start}` : `Ep ${s.start}–${s.end}`))
      .join(', ');
  }

  $: filteredRows = (comparison?.alignment_rows ?? []).filter((r) => {
    if (filterSeason === 'all') return true;
    return r.tmdb_block?.season_number === filterSeason;
  });

  $: activeShow = comparison?.tmdb_shows
    ? comparison.tmdb_shows.find(
        (s) => s.tmdb_id === (selectedTmdbId ?? comparison?.selected_tmdb_id)
      ) ?? comparison.tmdb_shows[0]
    : undefined;

  $: focalEntry = comparison?.anime_entries?.find((e) => e.is_focal);
</script>

<div class="rounded-3xl bg-neutral-900 border border-neutral-800 p-6 space-y-6 shadow-xl">
  <!-- Top Header & Dataset Status -->
  <div class="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-4 border-b border-neutral-800">
    <div class="space-y-1">
      <div class="flex items-center gap-2.5">
        <h2 class="text-lg font-bold text-neutral-100 flex items-center gap-2">
          <span>Season & Cour Comparison</span>
          <span class="text-xs px-2 py-0.5 rounded-full bg-cyan-950/60 text-cyan-400 border border-cyan-800/50 font-medium">
            AniBridge
          </span>
        </h2>
      </div>
      <p class="text-xs text-neutral-400">
        Cross-provider mapping aligning <span class="text-cyan-400 font-medium">TMDB TV seasons</span> (Main View) with <span class="text-sky-400 font-medium">AniList / MAL</span> release order.
      </p>
    </div>

    <!-- Status Badge & Emphasis Mode Toggles -->
    <div class="flex flex-wrap items-center gap-3">
      {#if comparison?.dataset_status}
        <div
          class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border"
          class:bg-emerald-950={comparison.dataset_status.state === 'ready'}
          class:text-emerald-400={comparison.dataset_status.state === 'ready'}
          class:border-emerald-800={comparison.dataset_status.state === 'ready'}
          class:bg-amber-950={comparison.dataset_status.state === 'degraded'}
          class:text-amber-400={comparison.dataset_status.state === 'degraded'}
          class:border-amber-800={comparison.dataset_status.state === 'degraded'}
          class:bg-neutral-950={comparison.dataset_status.state === 'unavailable'}
          class:text-neutral-400={comparison.dataset_status.state === 'unavailable'}
          class:border-neutral-800={comparison.dataset_status.state === 'unavailable'}
          title={comparison.dataset_status.last_refresh_error ?? 'AniBridge mappings active'}
        >
          <span
            class="w-2 h-2 rounded-full"
            class:bg-emerald-400={comparison.dataset_status.state === 'ready'}
            class:bg-amber-400={comparison.dataset_status.state === 'degraded'}
            class:bg-neutral-500={comparison.dataset_status.state === 'unavailable'}
          ></span>
          <span>
            {comparison.dataset_status.state === 'ready'
              ? `Dataset v${comparison.dataset_status.dataset_version ?? 'latest'}`
              : comparison.dataset_status.state === 'degraded'
              ? 'Dataset Degraded'
              : 'Dataset Unavailable'}
          </span>
        </div>
      {/if}

      <!-- Emphasis Toggle -->
      <div class="inline-flex rounded-xl bg-neutral-950 p-1 border border-neutral-800 text-xs">
        <button
          type="button"
          class="px-2.5 py-1 rounded-lg transition-colors font-medium {emphasisMode === 'split' ? 'bg-neutral-800 text-neutral-100 shadow' : 'text-neutral-400 hover:text-neutral-200'}"
          on:click={() => (emphasisMode = 'split')}
        >
          Side-by-Side
        </button>
        <button
          type="button"
          class="px-2.5 py-1 rounded-lg transition-colors font-medium {emphasisMode === 'main' ? 'bg-cyan-950 text-cyan-300 border border-cyan-800/60 shadow' : 'text-neutral-400 hover:text-neutral-200'}"
          on:click={() => (emphasisMode = 'main')}
        >
          TMDB View
        </button>
        <button
          type="button"
          class="px-2.5 py-1 rounded-lg transition-colors font-medium {emphasisMode === 'anime' ? 'bg-sky-950 text-sky-300 border border-sky-800/60 shadow' : 'text-neutral-400 hover:text-neutral-200'}"
          on:click={() => (emphasisMode = 'anime')}
        >
          Anime View
        </button>
      </div>
    </div>
  </div>

  {#if loading}
    <div class="p-8 text-center text-sm text-neutral-400 flex flex-col items-center justify-center gap-2">
      <div class="w-6 h-6 border-2 border-cyan-500 border-t-transparent rounded-full animate-spin"></div>
      <span>Aligning cross-provider seasons and episode ranges...</span>
    </div>
  {:else if error}
    <div class="p-4 rounded-2xl bg-rose-950/30 border border-rose-900/50 text-xs text-rose-300">
      {error}
    </div>
  {:else if !comparison || !comparison.tmdb_shows || comparison.tmdb_shows.length === 0}
    <div class="p-6 rounded-2xl bg-neutral-950/60 border border-neutral-800/80 text-center space-y-2">
      <p class="text-sm font-semibold text-neutral-300">No TMDB Mapping Found</p>
      <p class="text-xs text-neutral-500 max-w-md mx-auto">
        This anime entry does not have a confirmed AniBridge mapping to TMDB seasons yet. Episodes are tracked in native AniList format.
      </p>
    </div>
  {:else}
    <!-- Multi-Show Disambiguation Switcher (when multiple TMDB shows map to this anime) -->
    {#if comparison.candidate_tmdb_ids && (comparison.candidate_tmdb_ids.length > 1 || comparison.has_conflicting_tmdb_shows)}
      <div class="p-4 rounded-2xl bg-amber-950/20 border border-amber-900/40 space-y-2.5">
        <div class="flex items-center gap-2 text-xs font-semibold text-amber-300">
          <svg class="w-4 h-4 text-amber-400" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
          </svg>
          <span>Multiple TMDB Shows Detected</span>
          <span class="text-[11px] text-amber-400/80 font-normal">
            (Select the show counterpart below to switch comparison context)
          </span>
        </div>
        <div class="flex flex-wrap gap-2">
          {#each comparison.tmdb_shows ?? [] as show}
            <button
              type="button"
              class="px-3 py-1.5 rounded-xl text-xs font-medium transition-all border {show.tmdb_id === selectedTmdbId ? 'bg-cyan-500 text-neutral-950 border-cyan-400 font-semibold shadow-md' : 'bg-neutral-950 text-neutral-300 border-neutral-800 hover:border-neutral-700'}"
              on:click={() => handleSelectTmdbShow(show.tmdb_id)}
            >
              {show.name}
              {#if show.first_air_date}
                <span class="opacity-75 text-[10px] ml-1">({show.first_air_date.slice(0, 4)})</span>
              {/if}
              <span class="opacity-60 text-[10px] ml-1">#TMDB {show.tmdb_id}</span>
            </button>
          {/each}
        </div>
      </div>
    {/if}

    <!-- Quick Season & Connected Entry Navigator -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs bg-neutral-950 p-3 rounded-2xl border border-neutral-800">
      <!-- TMDB Seasons Filter Pills -->
      <div class="flex items-center gap-1.5 flex-wrap">
        <span class="text-neutral-500 font-semibold mr-1">TMDB Seasons:</span>
        <button
          type="button"
          class="px-2 py-0.5 rounded-lg border text-xs font-medium transition-colors {filterSeason === 'all' ? 'bg-cyan-950 text-cyan-300 border-cyan-700' : 'bg-neutral-900 text-neutral-400 border-neutral-800 hover:text-neutral-200'}"
          on:click={() => (filterSeason = 'all')}
        >
          All Seasons
        </button>
        {#if activeShow}
          {#each activeShow.seasons ?? [] as s}
            <button
              type="button"
              class="px-2 py-0.5 rounded-lg border text-xs font-medium transition-colors {filterSeason === s.season_number ? 'bg-cyan-950 text-cyan-300 border-cyan-700' : 'bg-neutral-900 text-neutral-400 border-neutral-800 hover:text-neutral-200'}"
              on:click={() => (filterSeason = s.season_number)}
            >
              S{s.season_number} ({s.episode_count} eps)
            </button>
          {/each}
        {/if}
      </div>

      <!-- Connected AniList Entries (Cours / Sequels / OVAs) -->
      <div class="flex items-center gap-1.5 flex-wrap">
        <span class="text-neutral-500 font-semibold mr-1">Connected Anime:</span>
        {#each comparison.anime_entries ?? [] as entry}
          <a
            href="/anime/{entry.anilist_id}"
            class="px-2 py-0.5 rounded-lg border text-xs font-medium transition-all flex items-center gap-1 {entry.is_focal ? 'bg-indigo-950 text-indigo-300 border-indigo-700 shadow-sm' : 'bg-neutral-900 text-neutral-400 border-neutral-800 hover:text-neutral-200 hover:border-neutral-700'}"
            on:click={() => handleNavigateAnime(entry.anilist_id)}
          >
            <span>{entry.display_title}</span>
            {#if entry.is_focal}
              <span class="text-[9px] px-1 rounded bg-indigo-500/20 text-indigo-300 font-bold uppercase">Current</span>
            {:else if entry.relation_type}
              <span class="text-[9px] text-neutral-500 font-semibold">{entry.relation_type}</span>
            {/if}
          </a>
        {/each}
      </div>
    </div>

    <!-- Proportional Alignment Grid Rows -->
    <div class="space-y-3">
      <div class="hidden md:grid grid-cols-[1fr,auto,1fr] gap-3 px-3 text-xs font-semibold uppercase tracking-wider text-neutral-500">
        <div class="flex items-center gap-1.5 text-cyan-400">
          <Icon name="tv" className="w-4 h-4" />
          <span>TMDB TV Season (Main View)</span>
        </div>
        <div class="text-center text-neutral-400">Alignment / Ratio</div>
        <div class="flex items-center gap-1.5 text-sky-400 justify-end">
          <Icon name="anime" className="w-4 h-4" />
          <span>AniList / MAL Release (Anime View)</span>
        </div>
      </div>

      {#each filteredRows as row (row.row_id)}
        <div
          class="rounded-2xl border p-4 transition-all duration-150 space-y-3"
          class:bg-neutral-950={!row.is_conflicting}
          class:border-neutral-800={!row.is_conflicting}
          class:bg-amber-950-10={row.is_conflicting}
          class:border-amber-900-50={row.is_conflicting}
        >
          <div
            class="grid grid-cols-1 gap-4 items-center {emphasisMode === 'split' ? 'md:grid-cols-[1fr,auto,1fr]' : emphasisMode === 'main' ? 'md:grid-cols-[1.5fr,auto,1fr]' : 'md:grid-cols-[1fr,auto,1.5fr]'}"
          >
            <!-- TMDB Main View Side (Left) -->
            {#if row.tmdb_block}
              <div
                class="p-3.5 rounded-xl border transition-all space-y-1.5 {emphasisMode === 'main' ? 'bg-cyan-950/40 border-cyan-500/50 shadow-md ring-1 ring-cyan-500/30' : 'bg-cyan-950/20 border-cyan-800/40'}"
              >
                <div class="flex items-center justify-between gap-2">
                  <div class="flex items-center gap-2">
                    <span class="px-2 py-0.5 rounded-md bg-cyan-500/20 text-cyan-300 font-bold text-xs border border-cyan-500/30">
                      S{row.tmdb_block.season_number}
                    </span>
                    <span class="text-sm font-semibold text-neutral-200">
                      {row.tmdb_block.season_name}
                    </span>
                  </div>
                  {#if !row.tmdb_block.is_mapped}
                    <span class="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 font-medium border border-amber-500/30">
                      Unmapped TMDB
                    </span>
                  {/if}
                </div>
                <div class="flex items-center gap-2 text-xs text-neutral-400">
                  <span class="text-cyan-400 font-medium">
                    {formatSpans(row.tmdb_block.episode_ranges)}
                  </span>
                  <span class="text-neutral-600">•</span>
                  <span>{row.tmdb_block.episode_count} {row.tmdb_block.episode_count === 1 ? 'ep' : 'eps'}</span>
                </div>
              </div>
            {:else}
              <div class="p-3.5 rounded-xl border border-dashed border-neutral-800 bg-neutral-900/40 text-center text-xs text-neutral-500">
                No TMDB Season counterpart (Unmapped in TMDB)
              </div>
            {/if}

            <!-- Center Connection & Ratio Badge -->
            <div class="flex md:flex-col items-center justify-center gap-1.5 py-1">
              {#if row.is_conflicting}
                <div class="px-2.5 py-1 rounded-full bg-amber-500/20 border border-amber-500/40 text-amber-300 text-xs font-bold flex items-center gap-1">
                  <span>⚠️</span>
                  <span>Conflict</span>
                </div>
              {:else if row.ratio_label && row.ratio_label !== '1:1'}
                <div class="px-2.5 py-1 rounded-full bg-violet-500/20 border border-violet-500/40 text-violet-300 text-xs font-semibold shadow-sm">
                  {row.ratio_label}
                </div>
              {:else}
                <div class="w-7 h-7 rounded-full bg-neutral-800/80 flex items-center justify-center text-neutral-400 text-xs font-bold" title="1:1 Episode Alignment">
                  ⇄
                </div>
              {/if}
            </div>

            <!-- AniList / Anime View Side (Right) -->
            {#if row.anime_blocks && row.anime_blocks.length > 0}
              <div class="space-y-2">
                {#each row.anime_blocks as ab}
                  <div
                    class="p-3.5 rounded-xl border transition-all space-y-1.5 {ab.is_focal ? 'bg-sky-950/40 border-sky-500/60 shadow-md ring-1 ring-sky-500/30' : 'bg-neutral-900/60 border-neutral-800'}"
                  >
                    <div class="flex items-center justify-between gap-2">
                      <a
                        href="/anime/{ab.anilist_id}"
                        class="text-sm font-semibold text-neutral-200 hover:text-sky-300 transition-colors line-clamp-1 flex items-center gap-1.5"
                        on:click={() => handleNavigateAnime(ab.anilist_id)}
                      >
                        <span>{ab.display_title}</span>
                        {#if ab.is_focal}
                          <span class="text-[9px] px-1.5 py-0.5 rounded-full bg-sky-500/20 text-sky-300 font-bold border border-sky-500/30">
                            Current
                          </span>
                        {/if}
                      </a>
                      {#if ab.format}
                        <span class="text-[10px] text-neutral-500 uppercase">{ab.format}</span>
                      {/if}
                    </div>
                    <div class="flex items-center justify-between gap-2 text-xs">
                      <div class="flex items-center gap-2 text-neutral-400">
                        <span class="text-sky-400 font-medium">
                          {formatSpans(ab.episode_ranges)}
                        </span>
                        <span class="text-neutral-600">•</span>
                        <span>{ab.episode_count} {ab.episode_count === 1 ? 'ep' : 'eps'}</span>
                      </div>
                      {#if ab.mapping_status === 'partial'}
                        <span class="text-[10px] text-amber-400 font-medium">Partial</span>
                      {:else if ab.mapping_status === 'conflicting'}
                        <span class="text-[10px] text-rose-400 font-medium">Conflict</span>
                      {/if}
                    </div>
                  </div>
                {/each}
              </div>
            {:else}
              <div class="p-3.5 rounded-xl border border-dashed border-neutral-800 bg-neutral-900/40 text-center text-xs text-neutral-500">
                No AniList entry counterpart (Unmapped anime)
              </div>
            {/if}
          </div>

          <!-- Conflict Reason Callout -->
          {#if row.is_conflicting && row.conflict_reason}
            <div class="p-2.5 rounded-xl bg-amber-950/30 border border-amber-900/50 text-xs text-amber-300/90 flex items-start gap-2">
              <span class="font-bold text-amber-400 shrink-0">Note:</span>
              <span>{row.conflict_reason}</span>
            </div>
          {/if}
        </div>
      {/each}
    </div>

    <!-- Bottom Show & Coverage Details Bar -->
    {#if activeShow}
      <div class="p-4 rounded-2xl bg-neutral-950 border border-neutral-800/80 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs text-neutral-400">
        <div class="flex items-center gap-2">
          <span class="font-semibold text-neutral-300">TMDB Reference:</span>
          <span>{activeShow.name}</span>
          <span class="text-neutral-600">•</span>
          <span>{(activeShow.seasons ?? []).length} Seasons</span>
        </div>
        <div class="flex items-center gap-3">
          <a
            href={activeShow.tmdb_url}
            target="_blank"
            rel="noopener noreferrer"
            class="text-cyan-400 hover:text-cyan-300 hover:underline transition-colors flex items-center gap-1"
          >
            <span>View on TMDB</span>
            <svg class="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
            </svg>
          </a>
          {#if focalEntry?.anilist_url}
            <a
              href={focalEntry.anilist_url}
              target="_blank"
              rel="noopener noreferrer"
              class="text-sky-400 hover:text-sky-300 hover:underline transition-colors flex items-center gap-1"
            >
              <span>View on AniList</span>
              <svg class="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
              </svg>
            </a>
          {/if}
          {#if focalEntry?.mal_url}
            <a
              href={focalEntry.mal_url}
              target="_blank"
              rel="noopener noreferrer"
              class="text-indigo-400 hover:text-indigo-300 hover:underline transition-colors flex items-center gap-1"
            >
              <span>View on MAL</span>
              <svg class="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M10 6H6a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4M14 4h6m0 0v6m0-6L10 14" />
              </svg>
            </a>
          {/if}
        </div>
      </div>
    {/if}
  {/if}
</div>
