<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api, type ScreenCardItem, type AnimeCardItem } from '$lib/api';
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { animeCard, screenCard } from '$lib/utils/cards';

  let q = '';
  let activeTab: 'all' | 'movie' | 'tv' | 'anime' = 'all';

  let movieItems: ScreenCardItem[] = [];
  let tvItems: ScreenCardItem[] = [];
  let animeItems: AnimeCardItem[] = [];

  let loading = false;
  let error: string | null = null;
  let activeRequestId = 0;

  async function performSearch(queryText: string) {
    const trimmed = queryText.trim();
    if (!trimmed) {
      movieItems = [];
      tvItems = [];
      animeItems = [];
      loading = false;
      return;
    }

    const reqId = ++activeRequestId;
    loading = true;
    error = null;

    try {
      const [movRes, tvRes, aniRes] = await Promise.all([
        api.GET('/api/v1/movies', { params: { query: { mode: 'search', q: trimmed } } }),
        api.GET('/api/v1/tv', { params: { query: { mode: 'search', q: trimmed } } }),
        api.GET('/api/v1/anime', { params: { query: { q: trimmed, limit: 36 } } })
      ]);

      if (reqId !== activeRequestId) return;

      if (movRes.error && tvRes.error && aniRes.error) {
        error = 'Failed to execute search across catalogs.';
      } else {
        movieItems = movRes.data?.items || [];
        tvItems = tvRes.data?.items || [];
        animeItems = aniRes.data?.items || [];
      }
    } catch {
      if (reqId === activeRequestId) {
        error = 'An unexpected error occurred during search.';
      }
    } finally {
      if (reqId === activeRequestId) {
        loading = false;
      }
    }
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

  $: totalResultsCount = movieItems.length + tvItems.length + animeItems.length;

  $: sections = [
    { id: 'movie' as const, label: 'Movies', cards: movieItems.map((i) => screenCard(i, 'movie')) },
    { id: 'tv' as const, label: 'TV Shows', cards: tvItems.map((i) => screenCard(i, 'tv')) },
    { id: 'anime' as const, label: 'Anime', cards: animeItems.map(animeCard) }
  ];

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
  <title>Search — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <!-- Search Control Header -->
  <div>
    <h1 class="page-title">Search</h1>
  </div>

  <!-- Search Input Bar -->
  <form on:submit|preventDefault={handleSearchSubmit} class="glass-card p-2 flex items-center gap-2">
    <div class="pl-3 text-indigo-400 shrink-0">
      <Icon name="search" className="w-4 h-4" />
    </div>
    <input
      type="text"
      bind:value={q}
      placeholder="Search movies, TV shows, and anime..."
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
        ...sections.map((s) => ({ id: s.id, label: s.label, count: s.cards.length }))
      ]}
      bind:value={activeTab}
    />
  {/if}

  <!-- Results View -->
  {#if loading}
    <div class="media-grid-compact animate-pulse">
      {#each Array(12) as _}
        <div class="aspect-[2/3] glass-card"></div>
      {/each}
    </div>
  {:else if error}
    <div class="glass-card p-8 text-center">
      <p class="text-sm text-rose-400">{error}</p>
      <button
        type="button"
        on:click={() => performSearch(q)}
        class="mt-3 glass-control"
      >
        Try Again
      </button>
    </div>
  {:else if !q.trim()}
    <div class="glass-card p-16 text-center text-slate-400 space-y-2.5">
      <div class="w-10 h-10 mx-auto rounded-[10px] bg-white/[0.05] border border-white/10 flex items-center justify-center text-slate-400">
        <Icon name="search" className="w-5 h-5" />
      </div>
      <h3 class="text-base font-semibold text-white">Start typing to search</h3>
      <p class="text-xs text-slate-400 max-w-sm mx-auto">
        Search movies, TV shows, and anime.
      </p>
    </div>
  {:else if totalResultsCount === 0}
    <div class="glass-card p-16 text-center text-slate-400 space-y-2.5">
      <div class="w-10 h-10 mx-auto rounded-[10px] bg-white/[0.05] border border-white/10 flex items-center justify-center text-slate-400">
        <Icon name="film" className="w-5 h-5" />
      </div>
      <h3 class="text-base font-semibold text-white">No matching titles found</h3>
      <p class="text-xs text-slate-400 max-w-md mx-auto">
        We couldn't find any titles matching "{q}". Try checking your spelling.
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
    </div>
  {/if}
</section>
