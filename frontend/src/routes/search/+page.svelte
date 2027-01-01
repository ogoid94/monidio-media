<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { visibleKinds } from '$lib/stores/preferences';
  import { KINDS, type MediaKind } from '$lib/utils/media';
  import { searchSection, type SearchResult } from '$lib/utils/titleSearch';
  import PageTop from '$lib/components/ui/PageTop.svelte';

  let q = '';
  let activeTab: 'all' | MediaKind = 'all';
  let results: Partial<Record<MediaKind, SearchResult>> = {};
  /** Sections that have not answered yet; each one is shown as soon as it arrives. */
  let pending = 0;
  let activeRequestId = 0;

  async function performSearch(queryText: string) {
    const reqId = ++activeRequestId;
    const text = queryText.trim();
    results = {};
    pending = text ? $visibleKinds.length : 0;
    if (!text) return;

    await Promise.all(
      $visibleKinds.map(async (kind) => {
        const result = await searchSection(kind, text);
        if (reqId !== activeRequestId) return;
        results = { ...results, [kind]: result };
        pending -= 1;
      })
    );
  }

  function handleSearchSubmit() {
    const text = q.trim();
    if (text === urlQuery) {
      void performSearch(text);
    } else {
      goto(text ? `?q=${encodeURIComponent(text)}` : '/search', {
        replaceState: true,
        noScroll: true,
        keepFocus: true
      });
    }
  }

  $: sections = $visibleKinds.map((id) => {
    const result = results[id];
    return {
      id,
      label: KINDS[id].section,
      cards: result && 'cards' in result ? result.cards : [],
      error: result && 'error' in result ? result.error : null
    };
  });
  $: totalResultsCount = sections.reduce((sum, s) => sum + s.cards.length, 0);
  $: failed = sections.filter((s) => s.error);

  // The address holds the search, so links and the header search box work too
  function searchFromUrl(text: string) {
    q = text;
    activeTab = 'all';
    void performSearch(text);
  }
  $: urlQuery = $page.url.searchParams.get('q') ?? '';
  $: searchFromUrl(urlQuery);
</script>

<svelte:head>
  <title>Search - Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <!-- Search Control Header -->
  <div>
    <PageTop title="Search" />
  </div>

  <!-- Search Input Bar -->
  <form on:submit|preventDefault={handleSearchSubmit} class="glass-card p-2 flex items-center gap-2">
    <div class="pl-3 text-accent-400 shrink-0">
      <Icon name="search" className="w-4 h-4" />
    </div>
    <input
      type="text"
      bind:value={q}
      placeholder="Search all sections..."
      aria-label="Search query"
      class="w-full bg-transparent px-2 py-2 text-base sm:text-sm text-slate-100 placeholder-slate-500 focus:outline-none"
    />
    <button
      type="submit"
      class="btn-primary-action shrink-0"
    >
      Search
    </button>
  </form>

  {#if totalResultsCount > 0}
    <SegmentedTabs
      label="Show"
      tabs={[
        { id: 'all', label: 'All', count: totalResultsCount },
        ...sections
          .filter((s) => s.cards.length > 0)
          .map((s) => ({ id: s.id, label: s.label, count: s.cards.length }))
      ]}
      bind:value={activeTab}
    />
  {/if}

  <!-- Results View -->
  {#each failed as section (section.id)}
    <p class="text-xs text-rose-400" role="alert">{section.label}: {section.error}</p>
  {/each}

  {#if pending > 0 && totalResultsCount === 0}
    <div class="media-grid-compact animate-pulse" aria-busy="true" aria-label="Loading">
      {#each Array(12) as _}
        <div class="aspect-[2/3] glass-card"></div>
      {/each}
    </div>
  {:else if !q.trim()}
    <div class="glass-card p-16 text-center text-slate-400 space-y-2.5">
      <div class="w-10 h-10 mx-auto squircle bg-white/[0.05] border border-white/10 flex items-center justify-center text-slate-400">
        <Icon name="search" className="w-5 h-5" />
      </div>
      <h3 class="text-base font-semibold text-white">Start typing to search</h3>
      <p class="text-xs text-slate-400 max-w-sm mx-auto">
        Search {sections.map((s) => s.label).join(', ')}.
      </p>
    </div>
  {:else if totalResultsCount === 0 && failed.length > 0}
    <div class="glass-card p-8 text-center">
      <button type="button" on:click={() => performSearch(q)} class="glass-control">Try Again</button>
    </div>
  {:else if totalResultsCount === 0}
    <div class="glass-card p-16 text-center text-slate-400 space-y-2.5">
      <div class="w-10 h-10 mx-auto squircle bg-white/[0.05] border border-white/10 flex items-center justify-center text-slate-400">
        <Icon name="film" className="w-5 h-5" />
      </div>
      <h3 class="text-base font-semibold text-white">No matching titles found</h3>
      <p class="text-xs text-slate-400 max-w-md mx-auto">
        We couldn't find any titles matching "{urlQuery}". Try checking your spelling.
      </p>
    </div>
  {:else}
    <div class="space-y-8">
      {#each sections as section (section.id)}
        {#if section.cards.length > 0 && (activeTab === 'all' || activeTab === section.id)}
          <div class="space-y-3">
            {#if activeTab === 'all'}
              <h2 class="bento-label">{section.label} ({section.cards.length})</h2>
            {/if}
            <div class="media-grid-compact">
              {#each section.cards as card, i (i)}
                <MediaCard {...card} />
              {/each}
            </div>
          </div>
        {/if}
      {/each}
      {#if pending > 0}
        <p class="text-xs text-slate-400" role="status">Searching more sections...</p>
      {/if}
    </div>
  {/if}
</section>
