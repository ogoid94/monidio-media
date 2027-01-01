<script lang="ts">
  import { onMount, tick } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type ScreenCardItem } from '$lib/api';
  import FilterChips from '$lib/components/ui/FilterChips.svelte';
  import ResultsGrid from '$lib/components/ui/ResultsGrid.svelte';
  import ShuffleBar from '$lib/components/ui/ShuffleBar.svelte';
  import { clearOtherSections, getDiscoverState, saveDiscoverState } from '$lib/stores/discoverState';
  import { screenCard } from '$lib/utils/cards';
  import { parseLibraryStatus } from '$lib/utils/media';
  import FilterPanel from './FilterPanel.svelte';
  import HideChips from './HideChips.svelte';
  import MediaCard from './MediaCard.svelte';
  import RangeSlider from './RangeSlider.svelte';
  import RatingVotesPresetFilter from './RatingVotesPresetFilter.svelte';
  import SectionPage, { parseMode, type SectionMode } from './SectionPage.svelte';

  /** The Movies and TV pages. */
  export let section: 'movie' | 'tv';

  const title = section === 'movie' ? 'Movies' : 'TV Shows';

  const MOVIE_GENRES = [
    'Action', 'Adventure', 'Animation', 'Comedy', 'Crime', 'Documentary',
    'Drama', 'Family', 'Fantasy', 'History', 'Horror', 'Music',
    'Mystery', 'Romance', 'Science Fiction', 'Thriller', 'War', 'Western'
  ];

  const TV_GENRES = [
    'Action & Adventure', 'Animation', 'Comedy', 'Crime', 'Documentary',
    'Drama', 'Family', 'Kids', 'Mystery', 'News', 'Reality',
    'Sci-Fi & Fantasy', 'Soap', 'Talk', 'War & Politics', 'Western'
  ];

  const LANGUAGES = [
    { label: 'English', code: 'en' },
    { label: 'Hindi', code: 'hi' },
    { label: 'Punjabi', code: 'pa' },
    { label: 'Korean', code: 'ko' },
    { label: 'Japanese', code: 'ja' },
    { label: 'Spanish', code: 'es' },
    { label: 'French', code: 'fr' },
    { label: 'Tamil', code: 'ta' },
    { label: 'Telugu', code: 'te' },
    { label: 'Chinese', code: 'zh' }
  ];

  const genres = section === 'movie' ? MOVIE_GENRES : TV_GENRES;
  const MIN_YEAR = 1990;
  const MAX_YEAR = new Date().getFullYear() + 1;
  const MAX_RUNTIME = 300;
  /** Popular, well-rated titles in random order. */
  const DEFAULT_SORT = 'mix';

  let mode: SectionMode = 'discover';
  let libraryStatus = parseLibraryStatus($page.url.searchParams.get('status'));

  // Filters
  let hiddenStatuses: string[] = [];
  let hideUnreleased = false;
  let selectedGenres: string[] = [];
  let excludedGenres: string[] = [];
  let selectedLanguages: string[] = [];
  let excludedLanguages: string[] = [];
  let yearFrom = MIN_YEAR;
  let yearTo = MAX_YEAR;
  let runtimeMin = 0;
  let runtimeMax = MAX_RUNTIME;
  let ratingSource: 'imdb' | 'tmdb' = 'imdb';
  let minRating = '';
  let minVotes = '';
  let sortBy = DEFAULT_SORT;
  let sortDir: 'desc' | 'asc' = 'desc';

  // Results of the current mode (Discover or Trending)
  let items: ScreenCardItem[] = [];
  let nextCursor: string | null = null;
  let loading = false;
  let loadingMore = false;
  let error: string | null = null;
  let activeRequestId = 0;
  /** Filters of the shown results, so "Load More" ignores changes not applied yet. */
  let appliedQuery: Record<string, any> | null = null;

  function switchRatingSource(source: 'imdb' | 'tmdb') {
    ratingSource = source;
    minRating = '';
    minVotes = '';
    if (sortBy.startsWith('imdb_') || sortBy.startsWith('tmdb_')) sortBy = DEFAULT_SORT;
  }

  function votesLabel(votes: string): string {
    const n = Number(votes);
    return n >= 1000 ? `${n / 1000}k+` : `${n}+`;
  }

  const languageLabel = (code: string) => LANGUAGES.find((l) => l.code === code)?.label ?? code;

  $: sourceLabel = ratingSource === 'imdb' ? 'IMDb' : 'TMDB';

  const clear = {
    genre: (g: string) => {
      selectedGenres = selectedGenres.filter((x) => x !== g);
      excludedGenres = excludedGenres.filter((x) => x !== g);
    },
    language: (code: string) => {
      selectedLanguages = selectedLanguages.filter((x) => x !== code);
      excludedLanguages = excludedLanguages.filter((x) => x !== code);
    },
    year: () => {
      yearFrom = MIN_YEAR;
      yearTo = MAX_YEAR;
    },
    runtime: () => {
      runtimeMin = 0;
      runtimeMax = MAX_RUNTIME;
    },
    rating: () => (minRating = ''),
    votes: () => (minVotes = ''),
    sort: () => {
      sortBy = DEFAULT_SORT;
      sortDir = 'desc';
    }
  };

  /** Active filters. Each chip can clear itself; the panel shows their number. */
  $: chips = [
    ...selectedGenres.map((g) => ({ id: `g:${g}`, label: `+ ${g}`, clear: () => clear.genre(g) })),
    ...excludedGenres.map((g) => ({ id: `xg:${g}`, label: `− ${g}`, clear: () => clear.genre(g) })),
    ...selectedLanguages.map((code) => ({
      id: `l:${code}`,
      label: `+ ${languageLabel(code)}`,
      clear: () => clear.language(code)
    })),
    ...excludedLanguages.map((code) => ({
      id: `xl:${code}`,
      label: `− ${languageLabel(code)}`,
      clear: () => clear.language(code)
    })),
    (yearFrom !== MIN_YEAR || yearTo !== MAX_YEAR) && {
      id: 'year',
      label: `Year: ${yearFrom === yearTo ? yearFrom : `${yearFrom}–${yearTo}`}`,
      clear: clear.year
    },
    (runtimeMin !== 0 || runtimeMax !== MAX_RUNTIME) && {
      id: 'runtime',
      label: `Runtime: ${runtimeMin}–${runtimeMax}m`,
      clear: clear.runtime
    },
    minRating && { id: 'minr', label: `${sourceLabel} ≥ ${minRating}★`, clear: clear.rating },
    minVotes && {
      id: 'minv',
      label: `${sourceLabel} ${votesLabel(minVotes)} votes`,
      clear: clear.votes
    },
    sortBy !== DEFAULT_SORT && {
      id: 'sort',
      label: `Sort: ${sortBy.replace('_', ' ')} (${sortDir})`,
      clear: clear.sort
    }
  ].filter((c) => typeof c === 'object');

  $: filterSignature = JSON.stringify([
    selectedGenres, excludedGenres, selectedLanguages, excludedLanguages, yearFrom, yearTo,
    runtimeMin, runtimeMax, ratingSource, minRating, minVotes, sortBy, sortDir
  ]);
  let appliedSignature = '';
  async function markApplied() {
    await tick(); // let filterSignature catch up with the latest changes
    appliedSignature = filterSignature;
  }
  $: hasPendingChanges = appliedSignature !== '' && filterSignature !== appliedSignature;

  function persistState() {
    if (mode !== 'discover' && mode !== 'trending') return;
    saveDiscoverState(section, {
      mode,
      query: '',
      selectedGenres,
      excludedGenres,
      selectedLanguages,
      excludedLanguages,
      yearFrom,
      yearTo,
      runtimeMin,
      runtimeMax,
      minRating: minRating ? Number(minRating) : null,
      minVotes: minVotes ? Number(minVotes) : null,
      ratingSource,
      hiddenStatuses,
      hideUnreleased,
      sortBy,
      sortDir,
      items,
      cursor: nextCursor,
      appliedQueryParams: appliedQuery
    });
  }

  function restoreState(urlMode: SectionMode | null): boolean {
    const saved = getDiscoverState(section);
    if (!saved || saved.items.length === 0 || (urlMode && urlMode !== saved.mode)) return false;
    mode = parseMode(saved.mode) ?? 'discover';
    selectedGenres = saved.selectedGenres;
    excludedGenres = saved.excludedGenres ?? [];
    selectedLanguages = saved.selectedLanguages ?? [];
    excludedLanguages = saved.excludedLanguages ?? [];
    yearFrom = saved.yearFrom ?? MIN_YEAR;
    yearTo = saved.yearTo ?? MAX_YEAR;
    runtimeMin = saved.runtimeMin ?? 0;
    runtimeMax = saved.runtimeMax ?? MAX_RUNTIME;
    ratingSource = saved.ratingSource ?? 'imdb';
    minRating = saved.minRating != null ? String(saved.minRating) : '';
    minVotes = saved.minVotes != null ? String(saved.minVotes) : '';
    hiddenStatuses = saved.hiddenStatuses;
    hideUnreleased = Boolean(saved.hideUnreleased);
    sortBy = saved.sortBy;
    sortDir = saved.sortDir;
    items = saved.items;
    nextCursor = saved.cursor;
    appliedQuery = saved.appliedQueryParams ?? buildQuery();
    void markApplied();
    resolveMissingPosters(items, true);
    return true;
  }

  /** Discover filters are kept in the address so they can be bookmarked. */
  function syncUrl() {
    const params = new URLSearchParams();
    const set = (key: string, value: string | number | string[], isDefault: boolean) => {
      if (!isDefault) params.set(key, String(value));
    };
    set('tab', mode, mode === 'discover');
    if (mode === 'library') set('status', libraryStatus, !libraryStatus);
    if (mode === 'discover') {
      set('genre', selectedGenres, selectedGenres.length === 0);
      set('xgenre', excludedGenres, excludedGenres.length === 0);
      set('lang', selectedLanguages, selectedLanguages.length === 0);
      set('xlang', excludedLanguages, excludedLanguages.length === 0);
      set('yfrom', yearFrom, yearFrom === MIN_YEAR);
      set('yto', yearTo, yearTo === MAX_YEAR);
      set('rmin', runtimeMin, runtimeMin === 0);
      set('rmax', runtimeMax, runtimeMax === MAX_RUNTIME);
      set('src', ratingSource, ratingSource === 'imdb');
      set('minr', minRating, !minRating);
      set('minv', minVotes, !minVotes);
      set('sort', sortBy, sortBy === DEFAULT_SORT);
      set('dir', sortDir, sortDir === 'desc');
      set('unrel', '1', !hideUnreleased);
      set('hide', hiddenStatuses, hiddenStatuses.length === 0);
    }
    const search = params.size > 0 ? `?${params}` : '';
    if (window.location.search !== search) {
      goto(search || window.location.pathname, { replaceState: true, noScroll: true, keepFocus: true });
    }
  }

  function readUrlFilters(sp: URLSearchParams): boolean {
    const keys = [
      'genre', 'xgenre', 'lang', 'xlang', 'yfrom', 'yto', 'rmin', 'rmax',
      'src', 'minr', 'minv', 'sort', 'dir', 'unrel', 'hide'
    ];
    if (!keys.some((k) => sp.has(k))) return false;

    const list = (key: string) =>
      (sp.get(key) ?? '')
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
    const number = (key: string, min: number, max: number, fallback: number) => {
      const n = Number(sp.get(key) || NaN);
      return Number.isNaN(n) || n < min ? fallback : Math.min(max, n);
    };
    selectedGenres = list('genre');
    excludedGenres = list('xgenre');
    selectedLanguages = list('lang');
    excludedLanguages = list('xlang');
    yearFrom = number('yfrom', MIN_YEAR, MAX_YEAR, MIN_YEAR);
    yearTo = number('yto', MIN_YEAR, MAX_YEAR, MAX_YEAR);
    runtimeMin = number('rmin', 0, MAX_RUNTIME, 0);
    runtimeMax = number('rmax', 0, MAX_RUNTIME, MAX_RUNTIME);
    ratingSource = sp.get('src') === 'tmdb' ? 'tmdb' : 'imdb';
    minRating = sp.get('minr') ?? '';
    minVotes = sp.get('minv') ?? '';
    sortBy = sp.get('sort') || DEFAULT_SORT;
    sortDir = sp.get('dir') === 'asc' ? 'asc' : 'desc';
    hideUnreleased = sp.get('unrel') === '1';
    hiddenStatuses = list('hide');
    return true;
  }

  function sortParam(): string {
    if (sortBy === DEFAULT_SORT) return sortBy; // has no direction
    const fields: Record<string, string> = {
      release_date: section === 'movie' ? 'primary_release_date' : 'first_air_date',
      tmdb_rating: 'vote_average',
      tmdb_votes: 'vote_count'
    };
    return `${fields[sortBy] ?? sortBy}.${sortDir}`;
  }

  function buildQuery(): Record<string, any> {
    const query: Record<string, any> = {
      mode,
      exclude_status: hiddenStatuses.length > 0 ? hiddenStatuses : undefined,
      hide_unreleased: hideUnreleased || undefined
    };
    if (mode === 'trending') return query;

    if (selectedGenres.length > 0) query.genre = selectedGenres;
    if (excludedGenres.length > 0) query.excluded_genre = excludedGenres;
    if (selectedLanguages.length > 0) query.language = selectedLanguages;
    if (excludedLanguages.length > 0) query.excluded_language = excludedLanguages;
    if (yearFrom !== MIN_YEAR) query.year_from = yearFrom;
    if (yearTo !== MAX_YEAR) query.year_to = yearTo;
    if (runtimeMin !== 0) query.runtime_min = runtimeMin;
    if (runtimeMax !== MAX_RUNTIME) query.runtime_max = runtimeMax;
    const imdb = ratingSource === 'imdb';
    if (minRating) query[imdb ? 'min_imdb_rating' : 'min_rating'] = Number(minRating);
    if (minVotes) query[imdb ? 'min_imdb_votes' : 'min_votes'] = Number(minVotes);
    query.sort_by = sortParam();
    return query;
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
      syncUrl();
    }

    const query = { ...appliedQuery, cursor: nextCursor ?? undefined } as any;
    const { data } = await (section === 'movie'
      ? api.GET('/api/v1/movies', { params: { query } })
      : api.GET('/api/v1/tv', { params: { query } }));

    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;
    if (!data) {
      error = `Failed to load ${title.toLowerCase()}.`;
      return;
    }
    const key = (i: ScreenCardItem) => i.tmdb_id || i.imdb_id;
    const seen = new Set(items.map(key));
    items = [...items, ...data.items.filter((i) => !seen.has(key(i)))];
    nextCursor = data.next_cursor ?? null;
    persistState();
    resolveMissingPosters(data.items);
  }

  async function resolveMissingPosters(newItems: ScreenCardItem[], pruneUnmatched = false) {
    const reqId = activeRequestId;
    const missing = newItems.filter(
      (it) => it.imdb_id && (!it.poster_path || it.tmdb_vote_average == null || it.tmdb_id === 0)
    );
    if (missing.length === 0) return;

    for (let i = 0; i < missing.length; i += 50) {
      const chunk = missing.slice(i, i + 50).map((it) => it.imdb_id as string);
      try {
        const { data } = await api.GET('/api/v1/imdb/posters', {
          params: {
            query: {
              tconst: chunk,
              section
            }
          }
        });
        if (reqId !== activeRequestId) return;
        if (data && data.posters) {
          const postersMap = data.posters;
          items = items
            .filter((it) => {
              if (!it.imdb_id) return true;
              const p = postersMap[it.imdb_id];
              if (!p) return true;
              if (p.is_anime) return false;
              if (pruneUnmatched && it.tmdb_id === 0 && !p.tmdb_id) return false;
              return true;
            })
            .map((it) => {
              if (it.imdb_id && postersMap[it.imdb_id]) {
                const p = postersMap[it.imdb_id];
                return {
                  ...it,
                  poster_path: it.poster_path || p.poster_path,
                  tmdb_id: it.tmdb_id && it.tmdb_id > 0 ? it.tmdb_id : (p.tmdb_id ?? it.tmdb_id),
                  tmdb_vote_average:
                    it.tmdb_vote_average != null ? it.tmdb_vote_average : (p.tmdb_vote_average ?? null)
                };
              }
              return it;
            });
          persistState();
        }
      } catch {
        // Ignore background poster resolution error
      }
    }
  }

  function changeMode(newMode: SectionMode) {
    mode = newMode;
    if (mode === 'discover' || mode === 'trending') load(true);
    else syncUrl();
  }

  function resetFilters() {
    for (const chip of chips) chip.clear();
    ratingSource = 'imdb';
    hiddenStatuses = [];
    hideUnreleased = false;
    load(true);
  }

  onMount(() => {
    clearOtherSections(section);
    const sp = $page.url.searchParams;
    const urlMode = parseMode(sp.get('tab'));
    if (urlMode) mode = urlMode;
    const hasUrlFilters = mode === 'discover' && readUrlFilters(sp);
    if (!hasUrlFilters && restoreState(urlMode)) return;
    if (mode === 'discover' || mode === 'trending') load(true);
  });
</script>

<SectionPage
  kind={section}
  {title}
  {mode}
  bind:libraryStatus
  bind:hiddenStatuses
  bind:hideUnreleased
  on:modeChange={(e) => changeMode(e.detail)}
  on:libraryStatusChange={syncUrl}
  on:filterChange={() => load(true)}
>
  <svelte:fragment slot="filters">
    {#if mode === 'discover'}
      <FilterPanel
        activeCount={chips.length + (hiddenStatuses.length > 0 ? 1 : 0) + (hideUnreleased ? 1 : 0)}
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
          {#if appliedQuery?.sort_by === DEFAULT_SORT && items.length > 0}
            <ShuffleBar {loading} on:shuffle={() => load(true)} />
          {/if}
        </svelte:fragment>
        <HideChips
          slot="hide"
          kind={section}
          bind:hiddenStatuses
          bind:hideUnreleased
          showUnreleased
        />
        <div class="space-y-5">
          <FilterChips
            label="Genres"
            options={genres.map((g) => ({ id: g, label: g }))}
            bind:included={selectedGenres}
            bind:excluded={excludedGenres}
          />
          <FilterChips
            label="Original Language"
            options={LANGUAGES.map((l) => ({ id: l.code, label: l.label }))}
            bind:included={selectedLanguages}
            bind:excluded={excludedLanguages}
          />

          <div class="grid grid-cols-1 md:grid-cols-2 gap-6">
            <RangeSlider
              label="Release Year"
              min={MIN_YEAR}
              max={MAX_YEAR}
              bind:valueMin={yearFrom}
              bind:valueMax={yearTo}
            />
            <RangeSlider
              label="Runtime (Minutes)"
              min={0}
              max={MAX_RUNTIME}
              step={5}
              unit="min"
              bind:valueMin={runtimeMin}
              bind:valueMax={runtimeMax}
            />
          </div>

          <RatingVotesPresetFilter
            source={ratingSource}
            bind:minRating
            bind:minVotes
            on:sourceChange={(e) => switchRatingSource(e.detail)}
          />

          <div class="pt-2">
            <label for="discover-sort" class="block text-[11px] font-medium text-slate-400 mb-1">
              Sort By &amp; Direction
            </label>
            <div class="flex items-center gap-2 max-w-md">
              <select
                id="discover-sort"
                bind:value={sortBy}
                class="glass-input flex-1"
              >
                <option value="mix">Random Mix</option>
                <option value="popularity">Popularity</option>
                {#if ratingSource === 'imdb'}
                  <option value="imdb_wr">IMDb Weighted Rating</option>
                  <option value="imdb_rating">IMDb Rating</option>
                  <option value="imdb_votes">IMDb Vote Count</option>
                {:else}
                  <option value="tmdb_rating">TMDB Rating</option>
                  <option value="tmdb_votes">TMDB Vote Count</option>
                {/if}
                <option value="release_date">Release Date</option>
              </select>
              <select
                id="discover-sort-dir"
                bind:value={sortDir}
                disabled={sortBy === DEFAULT_SORT}
                aria-label="Sort direction"
                class="glass-input w-28 disabled:opacity-50"
              >
                <option value="desc">Desc ↓</option>
                <option value="asc">Asc ↑</option>
              </select>
            </div>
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
    emptyMessage="No {title.toLowerCase()} found."
    emptyActionLabel="Reset Filters"
    hasMore={nextCursor !== null}
    on:retry={() => load(true)}
    on:loadMore={() => load(false)}
    on:emptyAction={resetFilters}
  >
    {#each items as item, i (item.tmdb_id || item.imdb_id || i)}
      <MediaCard {...screenCard(item, section)} rank={mode === 'trending' ? i + 1 : null} />
    {/each}
  </ResultsGrid>
</SectionPage>
