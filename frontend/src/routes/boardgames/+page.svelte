<script lang="ts">
  import { tick } from 'svelte';
  import { page } from '$app/stores';
  import FilterPanel from '$lib/components/tracking/FilterPanel.svelte';
  import PresetChips from '$lib/components/ui/PresetChips.svelte';
  import type { BoardGameSubdomain } from '$lib/api';
  import AddBoardGame from '$lib/components/tracking/AddBoardGame.svelte';
  import SectionPage, { type SectionMode } from '$lib/components/tracking/SectionPage.svelte';
  import TitleResults from '$lib/components/tracking/TitleResults.svelte';
  import SearchInput from '$lib/components/ui/SearchInput.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { isAdmin } from '$lib/stores/auth';
  import { parseLibraryStatus } from '$lib/utils/media';
  import { setUrlParams, urlNumber } from '$lib/utils/url';

  // Older games are few, so their years are one choice
  const FIRST_YEAR = 1990;
  const NEXT_YEAR = new Date().getFullYear() + 1;
  const YEARS = Array.from({ length: NEXT_YEAR - FIRST_YEAR + 1 }, (_, i) => NEXT_YEAR - i);
  // BGG rates the complexity from 1 to 5
  const COMPLEXITIES = [
    { id: 'light', label: 'Light (1-2)', from: 1, below: 2 },
    { id: 'medium-light', label: 'Medium Light (2-3)', from: 2, below: 3 },
    { id: 'medium-heavy', label: 'Medium Heavy (3-4)', from: 3, below: 4 },
    { id: 'heavy', label: 'Heavy (4-5)', from: 4, below: undefined }
  ];
  const SORTS = [
    { id: 'geek_rating', label: 'Geek Rating' },
    { id: 'rank', label: 'BGG Rank' },
    { id: 'votes', label: 'Most Votes' },
    { id: 'year', label: 'Newest' },
    { id: 'title', label: 'Title' }
  ] as const;

  // The names of BoardGameGeek's subdomains, the largest first
  const SUBDOMAINS: { id: BoardGameSubdomain | ''; label: string }[] = [
    { id: '', label: 'All' },
    { id: 'strategy', label: 'Strategy' },
    { id: 'family', label: 'Family' },
    { id: 'thematic', label: 'Thematic' },
    { id: 'party', label: 'Party' },
    { id: 'abstract', label: 'Abstract' },
    { id: 'wargames', label: 'Wargames' },
    { id: 'childrens', label: "Children's" },
    { id: 'customizable', label: 'Customizable' }
  ];

  let adding = false;
  let libraryStatus = parseLibraryStatus($page.url.searchParams.get('status'));

  $: params = $page.url.searchParams;
  let mode: SectionMode;
  $: mode = params.get('tab') === 'library' ? 'library' : 'discover';
  $: q = params.get('q') ?? '';
  $: olderYears = params.get('year') === 'older';
  $: year = urlNumber(params.get('year'), FIRST_YEAR, NEXT_YEAR);
  $: players = urlNumber(params.get('players'), 1, 99);
  $: playtime = urlNumber(params.get('time'), 1, 9999);
  $: complexity = COMPLEXITIES.find((c) => c.id === params.get('complexity'));
  $: sort = SORTS.find((s) => s.id === params.get('sort'))?.id ?? 'geek_rating';
  $: subdomain = SUBDOMAINS.find((s) => s.id === params.get('type')) ?? SUBDOMAINS[0];
  $: isFiltered = Boolean(
    q || olderYears || year || players || playtime || complexity || subdomain.id
  );

  const CATEGORY_CHIPS = SUBDOMAINS.slice(1).map((s) => ({ value: s.id as string, label: s.label }));
  const PLAYER_CHIPS = [1, 2, 3, 4, 5, 6, 7, 8].map((n) => ({ value: String(n), label: String(n) }));
  const TIME_CHIPS = [30, 60, 90, 120, 180].map((n) => ({ value: String(n), label: `Up to ${n} min` }));
  const COMPLEXITY_CHIPS = COMPLEXITIES.map((c) => ({ value: c.id, label: c.label }));

  // The filters in the address are in use; the panel edits a copy until it closes
  $: draft = {
    type: subdomain.id as string,
    players: players ? String(players) : '',
    time: playtime ? String(playtime) : '',
    complexity: complexity?.id ?? '',
    year: olderYears ? 'older' : year ? String(year) : ''
  };
  $: chips = [
    { id: 'type', label: subdomain.id ? subdomain.label : '' },
    { id: 'players', label: players ? `${players} ${players === 1 ? 'player' : 'players'}` : '' },
    { id: 'time', label: playtime ? `Up to ${playtime} min` : '' },
    { id: 'complexity', label: complexity?.label ?? '' },
    { id: 'year', label: olderYears ? `Before ${FIRST_YEAR}` : year ? String(year) : '' }
  ].filter((chip) => chip.label);

  // On phones the search field opens from a button next to the title
  let searchBox: HTMLElement;
  let searchOpen = false;
  $: searching = searchOpen || Boolean(q);

  async function toggleSearch() {
    if (searching) {
      searchOpen = false;
      if (q) void setUrlParams({ q: null });
      return;
    }
    searchOpen = true;
    await tick();
    searchBox.querySelector('input')?.focus();
  }

  const clearFilters = () =>
    setUrlParams({ q: null, year: null, players: null, time: null, complexity: null, type: null });

  const pick = (name: string) => (e: Event) =>
    setUrlParams({ [name]: (e.currentTarget as HTMLSelectElement).value });
</script>

<SectionPage
  kind="boardgame"
  title="Board Games"
  {mode}
  modes={[
    { id: 'discover', label: 'Browse' },
    { id: 'library', label: 'My Library' }
  ]}
  showStatusFilter={false}
  bind:libraryStatus
  on:modeChange={(e) => setUrlParams({ tab: e.detail === 'library' ? 'library' : null })}
  on:libraryStatusChange={() => setUrlParams({ status: libraryStatus })}
>
  <div slot="title-actions" class="flex items-center gap-2 shrink-0">
    <button
      type="button"
      aria-label="Search board games"
      aria-expanded={searching}
      on:click={toggleSearch}
      class="glass-control icon-action md:!hidden"
    >
      <Icon name={searching ? 'x' : 'search'} className="w-[18px] h-[18px]" />
    </button>
    <button
      type="button"
      aria-label={adding ? 'Close' : 'Add a game'}
      aria-expanded={adding}
      on:click={() => (adding = !adding)}
      class="glass-control shrink-0 max-md:!w-12 max-md:!h-11 max-md:!px-0"
    >
      <Icon name={adding ? 'x' : 'plus'} className="w-[18px] h-[18px] md:w-3.5 md:h-3.5" />
      <span class="max-md:hidden">{adding ? 'Close' : 'Add a Game'}</span>
    </button>
  </div>

  <div slot="search" bind:this={searchBox} class="w-full md:w-64 {searching ? '' : 'max-md:hidden'}">
    <SearchInput
      value={q}
      label="Search board games"
      className="w-full"
      on:search={(e) => setUrlParams({ q: e.detail })}
    />
  </div>

  <FilterPanel
    slot="filters"
    title="Filters"
    activeCount={chips.length}
    {chips}
    signature={JSON.stringify(draft)}
    on:removeChip={(e) => setUrlParams({ [e.detail]: null })}
    on:apply={() => setUrlParams(draft)}
    on:reset={clearFilters}
  >
    <div slot="actions" class="sort-control">
      <select aria-label="Sort by" value={sort} on:change={pick('sort')} class="glass-input">
        {#each SORTS as option (option.id)}
          <option value={option.id}>
            {option.id === 'rank' && subdomain.id ? `${subdomain.label} Rank` : option.label}
          </option>
        {/each}
      </select>
    </div>
    <div class="space-y-5">
      <PresetChips label="Category" options={CATEGORY_CHIPS} bind:value={draft.type} />
      <PresetChips label="Players" options={PLAYER_CHIPS} bind:value={draft.players} />
      <PresetChips label="Play Time" options={TIME_CHIPS} bind:value={draft.time} />
      <PresetChips label="Complexity" options={COMPLEXITY_CHIPS} bind:value={draft.complexity} />
      <label class="block space-y-1.5">
        <span class="text-xs font-semibold text-slate-300">Release Year</span>
        <select bind:value={draft.year} class="glass-input w-full md:w-48">
          <option value="">Any year</option>
          {#each YEARS as y (y)}
            <option value={String(y)}>{y}</option>
          {/each}
          <option value="older">Before {FIRST_YEAR}</option>
        </select>
      </label>
    </div>
  </FilterPanel>

  {#if adding}
    <AddBoardGame title={q} on:cancel={() => (adding = false)} />
  {/if}

  <TitleResults
    kind="boardgame"
    query={{
      q: q || undefined,
      year_from: year ?? undefined,
      year_to: olderYears ? FIRST_YEAR - 1 : (year ?? undefined),
      players: players ?? undefined,
      max_playtime: playtime ?? undefined,
      min_weight: complexity?.from,
      below_weight: complexity?.below,
      subdomain: subdomain.id || undefined,
      sort_by: sort
    }}
    ranked={sort === 'geek_rating' && !q}
    emptyMessage={isFiltered ? 'No board games match.' : 'There are no board games yet.'}
    emptySubMessage={isFiltered
      ? 'If a game is missing, you can add it yourself.'
      : $isAdmin
        ? 'Upload a CSV file on the Admin page, or add games one by one.'
        : 'An admin can upload a list, or you can add games one by one.'}
    emptyActionLabel={isFiltered ? 'Clear Filters' : null}
    on:emptyAction={clearFilters}
  />
</SectionPage>
