<script lang="ts">
  import { page } from '$app/stores';
  import SectionPage, { type SectionMode } from '$lib/components/tracking/SectionPage.svelte';
  import TitleResults from '$lib/components/tracking/TitleResults.svelte';
  import SearchInput from '$lib/components/ui/SearchInput.svelte';
  import { parseLibraryStatus } from '$lib/utils/media';
  import { setUrlParams } from '$lib/utils/url';

  // Open Library needs at least three characters
  const MIN_LENGTH = 3;

  let mode: SectionMode;
  $: mode = $page.url.searchParams.get('tab') === 'library' ? 'library' : 'discover';
  $: q = $page.url.searchParams.get('q') ?? '';
  let libraryStatus = parseLibraryStatus($page.url.searchParams.get('status'));
</script>

<SectionPage
  kind="book"
  title="Books"
  {mode}
  modes={[
    { id: 'discover', label: 'Search' },
    { id: 'library', label: 'My Library' }
  ]}
  showStatusFilter={false}
  bind:libraryStatus
  on:modeChange={(e) => setUrlParams({ tab: e.detail === 'library' ? 'library' : null })}
  on:libraryStatusChange={() => setUrlParams({ status: libraryStatus })}
>
  <SearchInput
    slot="search"
    value={q}
    label="Search by title or author"
    delay={600}
    className="w-full md:w-96"
    on:search={(e) => setUrlParams({ q: e.detail })}
  />

  {#if q.length >= MIN_LENGTH}
    <TitleResults
      kind="book"
      query={{ q }}
      emptyMessage="No books found."
      emptySubMessage="Check the spelling, or search for the author."
    />
  {:else}
    <div class="glass-card p-12 text-center space-y-2">
      <p class="text-sm font-medium text-slate-200">Find a book</p>
      <p class="text-xs text-slate-400">
        {q ? 'Type at least three characters.' : 'Search by title or author to add it to your library.'}
      </p>
    </div>
  {/if}
</SectionPage>
