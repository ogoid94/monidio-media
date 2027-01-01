<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { api, type GameFiltersResponse } from '$lib/api';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';
  import HideChips from '$lib/components/tracking/HideChips.svelte';
  import RangeSlider from '$lib/components/tracking/RangeSlider.svelte';
  import SectionPage, { parseMode, type SectionMode } from '$lib/components/tracking/SectionPage.svelte';
  import TitleResults from '$lib/components/tracking/TitleResults.svelte';
  import FilterChips from '$lib/components/ui/FilterChips.svelte';
  import PresetChips from '$lib/components/ui/PresetChips.svelte';
  import SearchInput from '$lib/components/ui/SearchInput.svelte';
  import SortControl from '$lib/components/ui/SortControl.svelte';
  import { parseLibraryStatus } from '$lib/utils/media';
  import { setUrlParams, urlNumber } from '$lib/utils/url';

  const MIN_YEAR = 1980;
  const MAX_YEAR = new Date().getFullYear() + 2;
  const SORTS = [
    { id: 'popularity', label: 'Popularity' },
    { id: 'rating', label: 'Rating' },
    { id: 'release_date', label: 'Release Date' },
    { id: 'title', label: 'Title' },
    { id: 'anticipated', label: 'Most Anticipated', fixed: true }
  ] as const;
  const SEARCH_SORTS = [{ id: 'relevance', label: 'Best Match', fixed: true }, ...SORTS] as const;
  type Sort = (typeof SEARCH_SORTS)[number]['id'];

  /** Filters with several values, and their names in the address. */
  const LISTS = {
    genres: 'genre',
    excludedGenres: 'xgenre',
    themes: 'theme',
    excludedThemes: 'xtheme',
    gameModes: 'gmode',
    platforms: 'platform'
  } as const;
  type ListName = keyof typeof LISTS;

  interface Filters extends Record<ListName, string[]> {
    yearFrom: number;
    yearTo: number;
    minRating: string;
    minVotes: string;
    sort: Sort;
    dir: 'asc' | 'desc';
    hiddenStatuses: string[];
    hideUnreleased: boolean;
  }

  const defaultSort = (search: string): Sort => (search ? 'relevance' : 'popularity');
  const defaultDir = (sort: Sort) => (sort === 'title' ? 'asc' : 'desc');

  function readFilters(params: URLSearchParams): Filters {
    const list = (name: string) => (params.get(name) ?? '').split(',');
    const ids = (name: ListName) => list(LISTS[name]).filter((id) => /^\d+$/.test(id));
    const sorts = params.get('q') ? SEARCH_SORTS : SORTS;
    const sort =
      sorts.find((s) => s.id === params.get('sort'))?.id ?? defaultSort(params.get('q') ?? '');
    const dir = params.get('dir');
    return {
      genres: ids('genres'),
      excludedGenres: ids('excludedGenres'),
      themes: ids('themes'),
      excludedThemes: ids('excludedThemes'),
      gameModes: ids('gameModes'),
      platforms: ids('platforms'),
      yearFrom: urlNumber(params.get('yfrom'), MIN_YEAR, MAX_YEAR) ?? MIN_YEAR,
      yearTo: urlNumber(params.get('yto'), MIN_YEAR, MAX_YEAR) ?? MAX_YEAR,
      minRating: String(urlNumber(params.get('minr'), 1, 10) ?? ''),
      minVotes: String(urlNumber(params.get('minv'), 1, 1_000_000) ?? ''),
      sort,
      dir: dir === 'asc' || dir === 'desc' ? dir : defaultDir(sort),
      hiddenStatuses: list('hide').filter((status) => parseLibraryStatus(status)),
      hideUnreleased: params.get('unrel') === '1'
    };
  }

  function applyFilters(next: Filters) {
    setUrlParams({
      ...Object.fromEntries(
        Object.entries(LISTS).map(([name, param]) => [param, next[name as ListName].join(',')])
      ),
      yfrom: next.yearFrom === MIN_YEAR ? null : next.yearFrom,
      yto: next.yearTo === MAX_YEAR ? null : next.yearTo,
      minr: next.minRating,
      minv: next.minVotes,
      sort: next.sort === defaultSort(q) ? null : next.sort,
      dir: next.dir === defaultDir(next.sort) ? null : next.dir,
      hide: next.hiddenStatuses.join(','),
      unrel: next.hideUnreleased ? '1' : null
    });
  }

  /** The best match is what a new search is for, whatever the list was sorted by before. */
  function search(text: string) {
    const starts = Boolean(text) !== Boolean(q);
    setUrlParams({ q: text, ...(starts ? { sort: null, dir: null } : {}) });
  }

  let options: GameFiltersResponse = { genres: [], themes: [], game_modes: [], platforms: [] };
  let libraryStatus = parseLibraryStatus($page.url.searchParams.get('status'));

  $: params = $page.url.searchParams;
  let mode: SectionMode;
  $: mode = parseMode(params.get('tab')) ?? 'discover';
  $: q = params.get('q') ?? '';
  // The filters in the address are in use; the panel edits a copy until "Apply Filters"
  $: applied = readFilters(params);
  $: draft = readFilters(params);
  $: hasPendingChanges = JSON.stringify(draft) !== JSON.stringify(applied);
  $: query = buildQuery(mode, q, applied);

  function buildQuery(mode: SectionMode, q: string, filters: Filters) {
    const exclude_status = filters.hiddenStatuses.length > 0 ? filters.hiddenStatuses : undefined;
    const hide_unreleased = filters.hideUnreleased || undefined;
    if (mode === 'trending') return { mode, exclude_status, hide_unreleased };
    return {
      mode: q ? ('search' as const) : ('discover' as const),
      q: q || undefined,
      genre: filters.genres.map(Number),
      excluded_genre: filters.excludedGenres.map(Number),
      theme: filters.themes.map(Number),
      excluded_theme: filters.excludedThemes.map(Number),
      game_mode: filters.gameModes.map(Number),
      platform: filters.platforms.map(Number),
      year_from: filters.yearFrom === MIN_YEAR ? undefined : filters.yearFrom,
      year_to: filters.yearTo === MAX_YEAR ? undefined : filters.yearTo,
      min_rating: filters.minRating ? Number(filters.minRating) : undefined,
      min_votes: filters.minVotes ? Number(filters.minVotes) : undefined,
      sort_by: filters.sort,
      sort_dir: filters.dir,
      exclude_status,
      // "Most Anticipated" holds only unreleased games
      hide_unreleased: filters.sort === 'anticipated' ? undefined : hide_unreleased
    };
  }

  const toOptions = (list: { id: number; name: string }[] | undefined) =>
    (list ?? []).map((option) => ({ id: String(option.id), label: option.name }));
  const thousands = (votes: string) =>
    Number(votes) >= 1000 ? `${Number(votes) / 1000}k+` : `${votes}+`;

  $: genres = toOptions(options.genres);
  $: themes = toOptions(options.themes);
  $: gameModes = toOptions(options.game_modes);
  $: platforms = toOptions(options.platforms);

  function listChips(filters: Filters, name: ListName, names: typeof genres, prefix = '') {
    return filters[name].map((id) => ({
      id: `${name}:${id}`,
      label: prefix + (names.find((option) => option.id === id)?.label ?? '...'),
      without: { [name]: filters[name].filter((other) => other !== id) }
    }));
  }

  /** Active filters, each with the values that switch it off. */
  $: chips = [
    ...listChips(applied, 'genres', genres, '+ '),
    ...listChips(applied, 'excludedGenres', genres, '− '),
    ...listChips(applied, 'themes', themes, '+ '),
    ...listChips(applied, 'excludedThemes', themes, '− '),
    ...listChips(applied, 'gameModes', gameModes),
    ...listChips(applied, 'platforms', platforms),
    (applied.yearFrom !== MIN_YEAR || applied.yearTo !== MAX_YEAR) && {
      id: 'year',
      label: `Year: ${applied.yearFrom === applied.yearTo ? applied.yearFrom : `${applied.yearFrom}–${applied.yearTo}`}`,
      without: { yearFrom: MIN_YEAR, yearTo: MAX_YEAR }
    },
    applied.minRating && {
      id: 'rating',
      label: `Rating ≥ ${applied.minRating}`,
      without: { minRating: '' }
    },
    applied.minVotes && {
      id: 'votes',
      label: `${thousands(applied.minVotes)} votes`,
      without: { minVotes: '' }
    }
  ].filter((chip) => typeof chip === 'object');

  $: activeCount =
    chips.length + (applied.hiddenStatuses.length > 0 ? 1 : 0) + (applied.hideUnreleased ? 1 : 0);

  function removeChip(id: string) {
    applyFilters({ ...applied, ...chips.find((chip) => chip.id === id)?.without });
  }

  /** Remove all filters; the search and the sort order stay. */
  const resetFilters = () =>
    applyFilters({ ...readFilters(new URLSearchParams()), sort: applied.sort, dir: applied.dir });

  onMount(async () => {
    const { data } = await api.GET('/api/v1/games/filters');
    if (data) options = data;
  });
</script>

<SectionPage
  kind="game"
  title="Video Games"
  {mode}
  modes={[
    { id: 'discover', label: 'Discover' },
    { id: 'trending', label: 'Trending' },
    { id: 'library', label: 'My Library' }
  ]}
  bind:libraryStatus
  bind:hiddenStatuses={draft.hiddenStatuses}
  bind:hideUnreleased={draft.hideUnreleased}
  on:modeChange={(e) => setUrlParams({ tab: e.detail === 'discover' ? null : e.detail })}
  on:libraryStatusChange={() => setUrlParams({ status: libraryStatus })}
  on:filterChange={() => applyFilters(draft)}
>
  <svelte:fragment slot="search">
    {#if mode === 'discover'}
      <SearchInput
        value={q}
        label="Search video games"
        className="w-full lg:w-72"
        on:search={(e) => search(e.detail)}
      />
    {/if}
  </svelte:fragment>

  <svelte:fragment slot="filters">
    {#if mode === 'discover'}
      <FilterPanel
        title="Filters"
        {activeCount}
        {chips}
        {hasPendingChanges}
        signature={JSON.stringify(draft)}
        on:removeChip={(e) => removeChip(e.detail)}
        on:apply={() => applyFilters(draft)}
        on:reset={resetFilters}
      >
        <SortControl
          slot="actions"
          label="Sort video games by"
          options={q ? SEARCH_SORTS : SORTS}
          value={applied.sort}
          dir={applied.dir}
          on:change={(e) => applyFilters({ ...draft, sort: e.detail.value, dir: e.detail.dir })}
        />
        <HideChips
          slot="hide"
          kind="game"
          bind:hiddenStatuses={draft.hiddenStatuses}
          bind:hideUnreleased={draft.hideUnreleased}
          showUnreleased
        />
        <div class="space-y-5">
          <FilterChips
            label="Genres"
            options={genres}
            bind:included={draft.genres}
            bind:excluded={draft.excludedGenres}
          />
          <FilterChips
            label="Themes"
            options={themes}
            bind:included={draft.themes}
            bind:excluded={draft.excludedThemes}
          />
          <div class="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <FilterChips
              label="Platforms (any of these)"
              canExclude={false}
              options={platforms}
              bind:included={draft.platforms}
            />
            <FilterChips
              label="Game Modes"
              canExclude={false}
              options={gameModes}
              bind:included={draft.gameModes}
            />
          </div>
          <div class="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <RangeSlider
              label="Release Year"
              min={MIN_YEAR}
              max={MAX_YEAR}
              bind:valueMin={draft.yearFrom}
              bind:valueMax={draft.yearTo}
            />
            <PresetChips
              label="Minimum Rating (IGDB)"
              options={['6', '7', '7.5', '8', '8.5', '9'].map((n) => ({ value: n, label: `${n}+` }))}
              bind:value={draft.minRating}
            />
            <PresetChips
              label="Minimum Votes (IGDB)"
              options={['10', '50', '100', '500', '1000'].map((n) => ({ value: n, label: thousands(n) }))}
              bind:value={draft.minVotes}
            />
          </div>
        </div>
      </FilterPanel>
    {/if}
  </svelte:fragment>

  <TitleResults
    kind="game"
    {query}
    ranked={mode === 'trending'}
    emptyMessage="No video games found."
    emptyActionLabel={activeCount > 0 ? 'Reset Filters' : null}
    on:emptyAction={resetFilters}
  />
</SectionPage>
