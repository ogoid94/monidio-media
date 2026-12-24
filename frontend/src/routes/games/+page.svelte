<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { api, type GameFiltersResponse } from '$lib/api';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';
  import RangeSlider from '$lib/components/tracking/RangeSlider.svelte';
  import SectionPage, { parseMode, type SectionMode } from '$lib/components/tracking/SectionPage.svelte';
  import TitleResults from '$lib/components/tracking/TitleResults.svelte';
  import FilterChips from '$lib/components/ui/FilterChips.svelte';
  import PresetChips from '$lib/components/ui/PresetChips.svelte';
  import SearchInput from '$lib/components/ui/SearchInput.svelte';
  import { parseLibraryStatus } from '$lib/utils/media';
  import { setUrlParams, urlNumber } from '$lib/utils/url';

  const MIN_YEAR = 1980;
  const MAX_YEAR = new Date().getFullYear() + 2;
  const SORTS = [
    { id: 'popularity', label: 'Popularity' },
    { id: 'rating', label: 'Rating' },
    { id: 'newest', label: 'Newest' },
    { id: 'anticipated', label: 'Most Anticipated' }
  ] as const;

  interface Filters {
    genres: string[];
    platforms: string[];
    yearFrom: number;
    yearTo: number;
    minRating: string;
    sort: (typeof SORTS)[number]['id'];
    hiddenStatuses: string[];
    hideUnreleased: boolean;
  }

  function readFilters(params: URLSearchParams): Filters {
    const list = (name: string) => (params.get(name) ?? '').split(',');
    const ids = (name: string) => list(name).filter((id) => /^\d+$/.test(id));
    return {
      genres: ids('genre'),
      platforms: ids('platform'),
      yearFrom: urlNumber(params.get('yfrom'), MIN_YEAR, MAX_YEAR) ?? MIN_YEAR,
      yearTo: urlNumber(params.get('yto'), MIN_YEAR, MAX_YEAR) ?? MAX_YEAR,
      minRating: String(urlNumber(params.get('minr'), 1, 10) ?? ''),
      sort: SORTS.find((s) => s.id === params.get('sort'))?.id ?? 'popularity',
      hiddenStatuses: list('hide').filter((status) => parseLibraryStatus(status)),
      hideUnreleased: params.get('unrel') === '1'
    };
  }
  const DEFAULTS = readFilters(new URLSearchParams());

  function applyFilters(next: Filters, search = q) {
    setUrlParams({
      q: search,
      genre: next.genres.join(','),
      platform: next.platforms.join(','),
      yfrom: next.yearFrom === MIN_YEAR ? null : next.yearFrom,
      yto: next.yearTo === MAX_YEAR ? null : next.yearTo,
      minr: next.minRating,
      sort: next.sort === 'popularity' ? null : next.sort,
      hide: next.hiddenStatuses.join(','),
      unrel: next.hideUnreleased ? '1' : null
    });
  }

  let options: GameFiltersResponse = { genres: [], platforms: [] };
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
    const hidden = filters.hiddenStatuses.length > 0 ? filters.hiddenStatuses : undefined;
    const hideUnreleased = filters.hideUnreleased || undefined;
    if (mode === 'trending') {
      return { mode, exclude_status: hidden, hide_unreleased: hideUnreleased };
    }
    if (q) return { mode: 'search' as const, q, exclude_status: hidden };
    return {
      mode: 'discover' as const,
      genre: filters.genres.map(Number),
      platform: filters.platforms.map(Number),
      year_from: filters.yearFrom === MIN_YEAR ? undefined : filters.yearFrom,
      year_to: filters.yearTo === MAX_YEAR ? undefined : filters.yearTo,
      min_rating: filters.minRating ? Number(filters.minRating) : undefined,
      sort_by: filters.sort,
      exclude_status: hidden,
      // "Most Anticipated" holds only unreleased games
      hide_unreleased: filters.sort === 'anticipated' ? undefined : hideUnreleased
    };
  }

  const nameOf = (list: { id: number; name: string }[] | undefined, id: string) =>
    list?.find((option) => String(option.id) === id)?.name ?? '...';

  $: chips = [
    ...applied.genres.map((id) => ({ id: `genre:${id}`, label: nameOf(options.genres, id) })),
    ...applied.platforms.map((id) => ({ id: `platform:${id}`, label: nameOf(options.platforms, id) })),
    ...(applied.yearFrom !== MIN_YEAR || applied.yearTo !== MAX_YEAR
      ? [{ id: 'year', label: `Year: ${applied.yearFrom}–${applied.yearTo}` }]
      : []),
    ...(applied.minRating ? [{ id: 'rating', label: `Rating ≥ ${applied.minRating}` }] : []),
    ...(applied.sort !== 'popularity'
      ? [{ id: 'sort', label: `Sort: ${SORTS.find((s) => s.id === applied.sort)?.label}` }]
      : [])
  ];

  function removeChip(chip: string) {
    const [name, id] = chip.split(':');
    const next = { ...applied };
    if (name === 'genre') next.genres = next.genres.filter((g) => g !== id);
    if (name === 'platform') next.platforms = next.platforms.filter((p) => p !== id);
    if (name === 'year') Object.assign(next, { yearFrom: MIN_YEAR, yearTo: MAX_YEAR });
    if (name === 'rating') next.minRating = '';
    if (name === 'sort') next.sort = 'popularity';
    applyFilters(next);
  }

  const resetAll = () => applyFilters(DEFAULTS, '');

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
  showHideUnreleased={mode === 'trending' || !q}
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
        on:search={(e) => setUrlParams({ q: e.detail })}
      />
    {/if}
  </svelte:fragment>

  {#if mode === 'discover' && !q}
    <FilterPanel
      activeCount={chips.length +
        (applied.hiddenStatuses.length > 0 ? 1 : 0) +
        (applied.hideUnreleased ? 1 : 0)}
      {chips}
      {hasPendingChanges}
      on:removeChip={(e) => removeChip(e.detail)}
      on:apply={() => applyFilters(draft)}
      on:reset={resetAll}
    >
      <div class="space-y-5">
        <FilterChips
          label="Genres"
          canExclude={false}
          options={(options.genres ?? []).map((g) => ({ id: String(g.id), label: g.name }))}
          bind:included={draft.genres}
        />
        <FilterChips
          label="Platforms"
          canExclude={false}
          options={(options.platforms ?? []).map((p) => ({ id: String(p.id), label: p.name }))}
          bind:included={draft.platforms}
        />
        <div class="grid grid-cols-1 md:grid-cols-2 gap-6">
          <RangeSlider
            label="Release Year"
            min={MIN_YEAR}
            max={MAX_YEAR}
            bind:valueMin={draft.yearFrom}
            bind:valueMax={draft.yearTo}
          />
          <PresetChips
            label="Minimum Rating (IGDB)"
            options={['6', '7', '8', '9'].map((n) => ({ value: n, label: `${n}+` }))}
            bind:value={draft.minRating}
          />
        </div>
        <label class="block max-w-xs">
          <span class="block text-[11px] font-medium text-slate-400 mb-1">Sort By</span>
          <select bind:value={draft.sort} class="glass-input w-full">
            {#each SORTS as option (option.id)}
              <option value={option.id}>{option.label}</option>
            {/each}
          </select>
        </label>
      </div>
    </FilterPanel>
  {/if}

  <TitleResults
    kind="game"
    {query}
    ranked={mode === 'trending'}
    emptyMessage="No video games found."
    emptyActionLabel={mode === 'discover' ? 'Reset Filters' : null}
    on:emptyAction={resetAll}
  />
</SectionPage>
