<script lang="ts">
  import { page } from '$app/stores';
  import type { BoardGameSubdomain } from '$lib/api';
  import AddBoardGame from '$lib/components/tracking/AddBoardGame.svelte';
  import SectionPage, { type SectionMode } from '$lib/components/tracking/SectionPage.svelte';
  import TitleResults from '$lib/components/tracking/TitleResults.svelte';
  import SearchInput from '$lib/components/ui/SearchInput.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import { edgeFade } from '$lib/utils/edgeFade';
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
  <svelte:fragment slot="search">
    <SearchInput
      value={q}
      label="Search board games"
      className="w-full lg:w-72"
      on:search={(e) => setUrlParams({ q: e.detail })}
    />
    <div use:edgeFade class="control-row flex md:flex-wrap items-center gap-2 lg:justify-end md:flex-1">
      <select
        aria-label="Release year"
        value={olderYears ? 'older' : (year ?? '')}
        on:change={pick('year')}
        class="glass-input"
      >
        <option value="">Any year</option>
        {#each YEARS as y (y)}
          <option value={y}>{y}</option>
        {/each}
        <option value="older">Before {FIRST_YEAR}</option>
      </select>
      <select aria-label="Players" value={players ?? ''} on:change={pick('players')} class="glass-input">
        <option value="">Any players</option>
        {#each [1, 2, 3, 4, 5, 6, 7, 8] as n (n)}
          <option value={n}>{n} {n === 1 ? 'player' : 'players'}</option>
        {/each}
      </select>
      <select
        aria-label="Complexity"
        value={complexity?.id ?? ''}
        on:change={pick('complexity')}
        class="glass-input"
      >
        <option value="">Any complexity</option>
        {#each COMPLEXITIES as c (c.id)}
          <option value={c.id}>{c.label}</option>
        {/each}
      </select>
      <select aria-label="Play time" value={playtime ?? ''} on:change={pick('time')} class="glass-input">
        <option value="">Any play time</option>
        {#each [30, 60, 90, 120, 180] as minutes (minutes)}
          <option value={minutes}>Up to {minutes} min</option>
        {/each}
      </select>
      <select aria-label="Sort by" value={sort} on:change={pick('sort')} class="glass-input">
        {#each SORTS as option (option.id)}
          <option value={option.id}>
            {option.id === 'rank' && subdomain.id ? `${subdomain.label} Rank` : option.label}
          </option>
        {/each}
      </select>
      <button
        type="button"
        aria-expanded={adding}
        on:click={() => (adding = !adding)}
        class="glass-control"
      >
        <Icon name={adding ? 'x' : 'plus'} className="w-3.5 h-3.5" />
        {adding ? 'Close' : 'Add a Game'}
      </button>
    </div>
  </svelte:fragment>

  {#if adding}
    <AddBoardGame title={q} on:cancel={() => (adding = false)} />
  {/if}

  <SegmentedTabs
    label="Subdomain"
    tabs={SUBDOMAINS}
    value={subdomain.id}
    on:change={(e) => setUrlParams({ type: e.detail })}
  />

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
