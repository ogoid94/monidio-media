<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type AnimeCardItem, type paths } from '$lib/api';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';
  import HideChips from '$lib/components/tracking/HideChips.svelte';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import RangeSlider from '$lib/components/tracking/RangeSlider.svelte';
  import SectionPage, {
    parseMode,
    type SectionMode
  } from '$lib/components/tracking/SectionPage.svelte';
  import FilterChips from '$lib/components/ui/FilterChips.svelte';
  import PresetChips from '$lib/components/ui/PresetChips.svelte';
  import ResultsGrid from '$lib/components/ui/ResultsGrid.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import ShuffleBar from '$lib/components/ui/ShuffleBar.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { clearOtherSections, getDiscoverState, saveDiscoverState } from '$lib/stores/discoverState';
  import { animeCard } from '$lib/utils/cards';
  import { parseLibraryStatus, titleCase } from '$lib/utils/media';

  type AnimeSort = 'mix' | 'popularity' | 'anilist_score' | 'mal_score' | 'mal_members' | 'season_year' | 'title';
  type ScoreSource = 'anilist' | 'mal';
  type AnimeQuery = NonNullable<paths['/api/v1/anime']['get']['parameters']['query']>;

  const MIN_YEAR = 1985;
  const MAX_YEAR = new Date().getFullYear() + 1;
  const ANIME_GENRES = [
    'Action', 'Adventure', 'Comedy', 'Drama', 'Fantasy', 'Horror', 'Mecha', 'Mystery',
    'Psychological', 'Romance', 'Sci-Fi', 'Slice of Life', 'Sports', 'Supernatural', 'Thriller'
  ];
  const SCORE_PRESETS = ['', '6', '7', '7.5', '8', '8.5'].map((value) => ({
    value,
    label: value ? `${value}+` : 'Any'
  }));

  // Provider-specific sort fields; mix, season_year and title are always available.
  const SOURCE_SORTS: Record<ScoreSource, AnimeSort[]> = {
    anilist: ['popularity', 'anilist_score'],
    mal: ['mal_members', 'mal_score']
  };
  /** The 400 most popular matches in random order. */
  const DEFAULT_SORT = 'mix';

  let mode: SectionMode = 'trending';
  let libraryStatus = parseLibraryStatus($page.url.searchParams.get('status'));

  // Filters
  let q = '';
  let season = '';
  let yearFrom = MIN_YEAR;
  let yearTo = MAX_YEAR;
  let format = '';
  let status = '';
  let selectedGenres: string[] = [];
  let excludedGenres: string[] = [];
  let hiddenStatuses: string[] = [];
  let studio = '';
  let minScore = '';
  let scoreSource: ScoreSource = 'anilist';
  let sort: AnimeSort = DEFAULT_SORT;
  let sortDir: 'desc' | 'asc' = 'desc';
  let hideUnreleased = false;

  // Results of the current mode (Discover or Trending)
  let items: AnimeCardItem[] = [];
  let nextCursor: string | null = null;
  let loading = false;
  let loadingMore = false;
  let error: string | null = null;
  let activeRequestId = 0;
  /** Filters of the shown results, so "Load More" ignores changes not applied yet. */
  let appliedQuery: AnimeQuery | null = null;

  function isSortAllowed(source: ScoreSource, s: AnimeSort): boolean {
    return s === 'mix' || s === 'season_year' || s === 'title' || SOURCE_SORTS[source].includes(s);
  }

  function switchScoreSource(newSource: ScoreSource) {
    scoreSource = newSource;
    // Thresholds are not comparable across providers, so reset like movies (tmdb/imdb).
    minScore = '';
    if (!isSortAllowed(newSource, sort)) sort = DEFAULT_SORT;
  }

  $: isDefaultYears = yearFrom === MIN_YEAR && yearTo === MAX_YEAR;

  const clear = {
    season: () => (season = ''),
    year: () => {
      yearFrom = MIN_YEAR;
      yearTo = MAX_YEAR;
    },
    genre: (g: string) => {
      selectedGenres = selectedGenres.filter((x) => x !== g);
      excludedGenres = excludedGenres.filter((x) => x !== g);
    },
    format: () => (format = ''),
    status: () => (status = ''),
    studio: () => (studio = ''),
    minScore: () => (minScore = ''),
    sort: () => {
      sort = DEFAULT_SORT;
      sortDir = 'desc';
    }
  };

  /** Active filters. Each chip can clear itself; the panel shows their number. */
  $: chips = [
    season && { id: 'season', label: `Season: ${titleCase(season)}`, clear: clear.season },
    !isDefaultYears && {
      id: 'year',
      label: `Year: ${yearFrom === yearTo ? yearFrom : `${yearFrom}–${yearTo}`}`,
      clear: clear.year
    },
    ...selectedGenres.map((g) => ({ id: `g:${g}`, label: `+ ${g}`, clear: () => clear.genre(g) })),
    ...excludedGenres.map((g) => ({ id: `xg:${g}`, label: `− ${g}`, clear: () => clear.genre(g) })),
    format && { id: 'format', label: `Format: ${format.replace('_', ' ')}`, clear: clear.format },
    status && { id: 'status', label: `Status: ${titleCase(status)}`, clear: clear.status },
    studio.trim() && { id: 'studio', label: `Studio: ${studio.trim()}`, clear: clear.studio },
    minScore && {
      id: 'minScore',
      label: `${scoreSource === 'mal' ? 'MAL' : 'AniList'} ≥ ${minScore}`,
      clear: clear.minScore
    },
    sort !== DEFAULT_SORT && {
      id: 'sort',
      label: `Sort: ${sort.replace('_', ' ')} (${sortDir})`,
      clear: clear.sort
    }
  ].filter((c) => typeof c === 'object');

  $: filterSignature = JSON.stringify([
    season, yearFrom, yearTo, format, status, selectedGenres, excludedGenres, studio, minScore,
    scoreSource, sort, sortDir
  ]);
  let appliedSignature = '';
  async function markApplied() {
    await tick(); // let filterSignature catch up with the latest changes
    appliedSignature = filterSignature;
  }
  // A search for a title is never shuffled
  $: shuffled = appliedQuery?.sort === DEFAULT_SORT && !appliedQuery.q;
  $: hasPendingChanges = appliedSignature !== '' && filterSignature !== appliedSignature;

  function persistState() {
    if (mode !== 'discover' && mode !== 'trending') return;
    saveDiscoverState('anime', {
      mode,
      query: q,
      season,
      format,
      airingStatus: status,
      studio,
      selectedGenres,
      excludedGenres,
      yearFrom,
      yearTo,
      runtimeMin: null,
      runtimeMax: null,
      minRating: minScore ? Number(minScore) : null,
      minVotes: null,
      animeScoreSource: scoreSource,
      hiddenStatuses,
      sortBy: sort,
      sortDir,
      items,
      cursor: nextCursor,
      hideUnreleased,
      appliedQueryParams: appliedQuery
    });
  }

  function restoreState(): boolean {
    const saved = getDiscoverState('anime');
    if (!saved) return false;
    q = saved.query;
    season = saved.season ?? '';
    format = saved.format ?? '';
    status = saved.airingStatus ?? '';
    studio = saved.studio ?? '';
    selectedGenres = saved.selectedGenres;
    excludedGenres = saved.excludedGenres ?? [];
    yearFrom = saved.yearFrom ?? MIN_YEAR;
    yearTo = saved.yearTo ?? MAX_YEAR;
    hiddenStatuses = saved.hiddenStatuses;
    scoreSource = saved.animeScoreSource ?? 'anilist';
    minScore = saved.minRating != null ? String(saved.minRating) : '';
    const savedSort = saved.sortBy as AnimeSort;
    sort = isSortAllowed(scoreSource, savedSort) ? savedSort : DEFAULT_SORT;
    sortDir = saved.sortDir;
    hideUnreleased = saved.hideUnreleased ?? false;
    if (saved.mode !== mode) return false;
    items = saved.items;
    nextCursor = saved.cursor;
    appliedQuery = saved.appliedQueryParams ?? buildQuery();
    void markApplied();
    return items.length > 0;
  }

  function syncUrl() {
    const params = new URLSearchParams();
    if (mode !== 'trending') params.set('tab', mode);
    if (mode === 'library' && libraryStatus) params.set('status', libraryStatus);
    const search = params.size > 0 ? `?${params}` : '';
    if (window.location.search !== search) {
      goto(search || window.location.pathname, { replaceState: true, noScroll: true, keepFocus: true });
    }
  }

  function buildQuery(): AnimeQuery {
    const shared = {
      limit: 24,
      exclude_status: hiddenStatuses.length > 0 ? hiddenStatuses : undefined
    };
    if (mode === 'trending') return shared;
    return {
      ...shared,
      q: q.trim() || undefined,
      season: season || undefined,
      year_from: yearFrom !== MIN_YEAR ? yearFrom : undefined,
      year_to: yearTo !== MAX_YEAR ? yearTo : undefined,
      format: format || undefined,
      status: status || undefined,
      genre: selectedGenres.length > 0 ? selectedGenres : undefined,
      excluded_genre: excludedGenres.length > 0 ? excludedGenres : undefined,
      hide_unreleased: hideUnreleased || undefined,
      studio: studio.trim() || undefined,
      min_score: minScore ? Number(minScore) : undefined,
      score_source: scoreSource,
      sort,
      sort_dir: sortDir
    };
  }

  async function load(reset: boolean) {
    const reqId = ++activeRequestId;
    loading = reset;
    loadingMore = !reset;
    error = null;
    if (reset) {
      items = [];
      nextCursor = null;
      appliedQuery = buildQuery();
      void markApplied();
    }
    const query = { ...appliedQuery, cursor: nextCursor ?? undefined };
    const { data } = await (mode === 'trending'
      ? api.GET('/api/v1/anime/trending', { params: { query } })
      : api.GET('/api/v1/anime', { params: { query } }));
    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;
    if (!data) {
      error = 'Failed to load anime.';
      return;
    }
    const seen = new Set(items.map((i) => i.anilist_id));
    items = [...items, ...data.items.filter((i) => !seen.has(i.anilist_id))];
    nextCursor = data.next_cursor ?? null;
    persistState();
  }

  function changeMode(newMode: SectionMode) {
    mode = newMode;
    syncUrl();
    if (mode === 'discover' || mode === 'trending') load(true);
  }

  function resetFilters() {
    q = '';
    for (const chip of chips) chip.clear();
    hiddenStatuses = [];
    hideUnreleased = false;
    scoreSource = 'anilist';
    load(true);
  }

  onMount(() => {
    clearOtherSections('anime');
    mode =
      parseMode($page.url.searchParams.get('tab')) ??
      parseMode(getDiscoverState('anime')?.mode ?? null) ??
      'trending';
    const restored = restoreState();
    if (!restored && (mode === 'discover' || mode === 'trending')) load(true);
  });
</script>

<SectionPage
  kind="anime"
  title="Anime"
  {mode}
  bind:libraryStatus
  bind:hiddenStatuses
  bind:hideUnreleased
  showHideUnreleased={mode === 'discover'}
  on:modeChange={(e) => changeMode(e.detail)}
  on:libraryStatusChange={syncUrl}
  on:filterChange={() => load(true)}
>
  <svelte:fragment slot="search">
    {#if mode === 'discover'}
      <form on:submit|preventDefault={() => load(true)} class="relative w-full lg:w-80 shrink-0">
        <span class="absolute left-3 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
          <Icon name="search" className="w-3.5 h-3.5" />
        </span>
        <input
          type="search"
          bind:value={q}
          on:input={() => q === '' && load(true)}
          placeholder="Search anime by title..."
          aria-label="Search anime by title"
          class="glass-input w-full !pl-9 !pr-20"
        />
        <button
          type="submit"
          class="absolute right-1.5 top-1/2 -translate-y-1/2 px-3 py-1 squircle-sm bg-white/[0.08] hover:bg-accent-600 text-slate-200 hover:text-white text-[11px] font-semibold transition-colors"
        >
          Search
        </button>
      </form>
    {/if}
  </svelte:fragment>

  <svelte:fragment slot="filters">
    {#if mode === 'discover'}
      <FilterPanel
        activeCount={chips.length + (hiddenStatuses.length > 0 ? 1 : 0) + (hideUnreleased ? 1 : 0) + (scoreSource !== 'anilist' ? 1 : 0)}
        {chips}
        {hasPendingChanges}
        signature={JSON.stringify([filterSignature, hiddenStatuses, hideUnreleased])}
        on:removeChip={(e) => {
          chips.find((c) => c.id === e.detail)?.clear();
          load(true);
        }}
        on:apply={() => load(true)}
        on:reset={resetFilters}
      >
        <svelte:fragment slot="actions">
          {#if shuffled && items.length > 0}
            <ShuffleBar {loading} on:shuffle={() => load(true)} />
          {/if}
        </svelte:fragment>
        <HideChips
          slot="hide"
          kind="anime"
          bind:hiddenStatuses
          bind:hideUnreleased
          showUnreleased
        />
        <div class="space-y-4">
          <!-- Prominent Season & Year Focus Row -->
          <div class="glass-inset p-4 space-y-4">
            <div class="grid grid-cols-1 lg:grid-cols-2 gap-5 items-start">
              <!-- Season Selector Pills -->
              <div>
                <div class="flex items-center justify-between mb-2">
                  <span class="bento-label">Broadcast Season</span>
                  {#if season}
                    <button
                      type="button"
                      on:click={() => (season = '')}
                      class="text-[11px] text-slate-400 hover:text-white transition-colors"
                    >
                      Clear season
                    </button>
                  {/if}
                </div>
                <div class="grid grid-cols-4 gap-2">
                  {#each [
                    { id: 'WINTER', label: 'Winter', sub: 'Jan–Mar' },
                    { id: 'SPRING', label: 'Spring', sub: 'Apr–Jun' },
                    { id: 'SUMMER', label: 'Summer', sub: 'Jul–Sep' },
                    { id: 'FALL', label: 'Fall', sub: 'Oct–Dec' }
                  ] as s (s.id)}
                    {@const active = season === s.id}
                    <button
                      type="button"
                      on:click={() => (season = active ? '' : s.id)}
                      class="p-2.5 squircle border text-center transition-all flex flex-col items-center gap-0.5 {active
                        ? 'glass-control-active'
                        : 'bg-white/[0.03] border-white/[0.08] text-slate-300 hover:bg-white/[0.07]'}"
                    >
                      <span class="text-xs font-bold">{s.label}</span>
                      <span class="text-[10px] text-slate-400">{s.sub}</span>
                    </button>
                  {/each}
                </div>
              </div>

              <!-- Year Quick-Select & Range -->
              <div class="space-y-3">
                <div class="flex items-center justify-between">
                  <span class="bento-label">Season Year</span>
                  <div class="flex items-center gap-1 flex-wrap">
                    {#each Array.from({ length: 5 }, (_, i) => MAX_YEAR - i) as yr (yr)}
                      {@const isExactYear = yearFrom === yr && yearTo === yr}
                      <button
                        type="button"
                        on:click={() => {
                          if (isExactYear) {
                            yearFrom = MIN_YEAR;
                            yearTo = MAX_YEAR;
                          } else {
                            yearFrom = yr;
                            yearTo = yr;
                          }
                        }}
                        class="px-2 py-0.5 squircle-sm text-[11px] font-semibold border transition-colors {isExactYear
                          ? 'glass-control-active'
                          : 'bg-white/[0.04] border-white/10 text-slate-400 hover:text-white'}"
                      >
                        {yr}
                      </button>
                    {/each}
                  </div>
                </div>

                <RangeSlider
                  label="Year Span"
                  min={MIN_YEAR}
                  max={MAX_YEAR}
                  bind:valueMin={yearFrom}
                  bind:valueMax={yearTo}
                />
              </div>
            </div>
          </div>

          <!-- Tri-State Genre Pills -->
          <FilterChips
            label="Genres"
            options={ANIME_GENRES.map((g) => ({ id: g, label: g }))}
            bind:included={selectedGenres}
            bind:excluded={excludedGenres}
          />

          <!-- Dropdowns & Secondary Fields Grid -->
          <div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3 pt-2">
            <div>
              <label for="anime-sort" class="block text-[11px] font-medium text-slate-400 mb-1">Sort Field</label>
              <select
                id="anime-sort"
                bind:value={sort}
                class="glass-input w-full"
              >
                <option value="mix">Random Mix</option>
                {#if scoreSource === 'anilist'}
                  <option value="popularity">Popularity (AniList)</option>
                  <option value="anilist_score">AniList Score</option>
                {:else}
                  <option value="mal_members">MAL Members</option>
                  <option value="mal_score">MAL Score</option>
                {/if}
                <option value="season_year">Release Year</option>
                <option value="title">Title</option>
              </select>
            </div>

            <div>
              <label for="anime-sort-dir" class="block text-[11px] font-medium text-slate-400 mb-1">Sort Order</label>
              <select
                id="anime-sort-dir"
                bind:value={sortDir}
                disabled={sort === DEFAULT_SORT}
                class="glass-input w-full disabled:opacity-50"
              >
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </select>
            </div>

            <div>
              <label for="anime-format" class="block text-[11px] font-medium text-slate-400 mb-1">Format</label>
              <select
                id="anime-format"
                bind:value={format}
                class="glass-input w-full"
              >
                <option value="">All Formats</option>
                <option value="TV">TV Series</option>
                <option value="TV_SHORT">TV Short</option>
                <option value="MOVIE">Movie</option>
                <option value="SPECIAL">Special</option>
                <option value="OVA">OVA</option>
                <option value="ONA">ONA</option>
              </select>
            </div>

            <div>
              <label for="anime-status" class="block text-[11px] font-medium text-slate-400 mb-1">Status</label>
              <select
                id="anime-status"
                bind:value={status}
                class="glass-input w-full"
              >
                <option value="">All Statuses</option>
                <option value="FINISHED">Finished</option>
                <option value="RELEASING">Releasing</option>
                <option value="NOT_YET_RELEASED">Not Yet Released</option>
                <option value="CANCELLED">Cancelled</option>
              </select>
            </div>

            <div>
              <label for="anime-studio" class="block text-[11px] font-medium text-slate-400 mb-1">Studio</label>
              <input
                id="anime-studio"
                type="text"
                bind:value={studio}
                placeholder="e.g. Bones, Mappa"
                class="glass-input w-full"
              />
            </div>
          </div>

          <div class="glass-inset p-3.5 space-y-3">
            <div class="flex items-center justify-between gap-3">
              <span class="bento-label">Score Source</span>
              <SegmentedTabs
                label="Score source"
                tabs={[
                  { id: 'anilist', label: 'AniList' },
                  { id: 'mal', label: 'MAL' }
                ]}
                value={scoreSource}
                on:change={(e) => switchScoreSource(e.detail)}
              />
            </div>
            <PresetChips label="Minimum Score" options={SCORE_PRESETS} bind:value={minScore} />
          </div>
        </div>
      </FilterPanel>
    {/if}
  </svelte:fragment>

  <ResultsGrid
    {loading}
    {loadingMore}
    {error}
    empty={items.length === 0}
    count={items.length}
    emptyMessage={mode === 'trending'
      ? 'No trending anime found for this season.'
      : 'No anime match your search or filters.'}
    emptyActionLabel={mode === 'discover' ? 'Reset Filters' : null}
    hasMore={nextCursor !== null}
    on:retry={() => load(true)}
    on:loadMore={() => load(false)}
    on:emptyAction={resetFilters}
  >
    {#each items as item, i (item.anilist_id)}
      <MediaCard {...animeCard(item)} rank={mode === 'trending' ? i + 1 : null} />
    {/each}
  </ResultsGrid>
</SectionPage>
