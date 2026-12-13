<script lang="ts">
  import { createEventDispatcher, onMount, tick } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import {
    tmdbImageUrl,
    LIBRARY_STATUS_DOT,
    formatLibraryStatus
  } from '$lib/utils/media';
  import Icon from './Icons.svelte';

  export let mobileOpen = false;

  const dispatch = createEventDispatcher<{ close: void }>();

  let searchContainerEl: HTMLElement | null = null;
  let searchInput: HTMLInputElement | null = null;
  let searchQuery = '';
  let isSearchFocused = false;
  let isSearching = false;
  let activeIndex = -1;
  let shortcutLabel = '⌘K';
  let searchResults: Array<{
    id: string | number;
    kind: 'movie' | 'tv' | 'anime';
    title: string;
    year: number | null;
    poster: string | null;
    score: number | null;
    status: string | null;
    url: string;
  }> = [];

  let searchTimeout: ReturnType<typeof setTimeout> | null = null;

  onMount(() => {
    const platform = navigator.platform || navigator.userAgent;
    if (!/Mac|iPhone|iPad|iPod/i.test(platform)) shortcutLabel = 'Ctrl K';
  });

  let lastPathname = $page.url.pathname;
  $: if ($page.url.pathname !== lastPathname) {
    lastPathname = $page.url.pathname;
    if (!$page.url.pathname.startsWith('/search')) {
      searchQuery = '';
      searchResults = [];
    }
    isSearchFocused = false;
    if (mobileOpen) dispatch('close');
  }

  async function focusMobileInput() {
    await tick();
    isSearchFocused = true;
    searchInput?.focus();
  }

  $: if (mobileOpen) {
    focusMobileInput();
  }

  async function executeSearch() {
    const q = searchQuery.trim();
    if (q.length < 2) {
      searchResults = [];
      isSearching = false;
      return;
    }

    isSearching = true;

    try {
      const [movRes, tvRes, aniRes] = await Promise.all([
        api.GET('/api/v1/movies', { params: { query: { mode: 'search', q } } }),
        api.GET('/api/v1/tv', { params: { query: { mode: 'search', q } } }),
        api.GET('/api/v1/anime', { params: { query: { q, limit: 4 } } })
      ]);

      const movies = (movRes.data?.items || []).slice(0, 3).map((m) => ({
        id: m.tmdb_id,
        kind: 'movie' as const,
        title: m.title,
        year: m.release_year ?? null,
        poster: tmdbImageUrl(m.poster_path, 'w200'),
        score: m.tmdb_vote_average ?? null,
        status: m.library_status ?? null,
        url: `/movies/${m.tmdb_id}`
      }));

      const shows = (tvRes.data?.items || []).slice(0, 3).map((s) => ({
        id: s.tmdb_id,
        kind: 'tv' as const,
        title: s.title,
        year: s.release_year ?? null,
        poster: tmdbImageUrl(s.poster_path, 'w200'),
        score: s.tmdb_vote_average ?? null,
        status: s.library_status ?? null,
        url: `/tv/${s.tmdb_id}`
      }));

      const anime = (aniRes.data?.items || []).slice(0, 3).map((a) => ({
        id: a.anilist_id,
        kind: 'anime' as const,
        title: a.display_title,
        year: a.season_year ?? null,
        poster: a.cover_image ?? null,
        score: a.mal_score ?? (a.anilist_average_score ? a.anilist_average_score / 10 : null),
        status: a.library_status ?? null,
        url: `/anime/${a.anilist_id}`
      }));

      searchResults = [...movies, ...shows, ...anime].slice(0, 8);
      activeIndex = -1;
    } catch {
      searchResults = [];
      activeIndex = -1;
    } finally {
      isSearching = false;
    }
  }

  function handleSearchInput() {
    if (searchTimeout) clearTimeout(searchTimeout);
    searchTimeout = setTimeout(() => {
      executeSearch();
    }, 250);
  }

  function submitSearch() {
    const q = searchQuery.trim();
    if (!q) return;
    isSearchFocused = false;
    searchInput?.blur();
    if (mobileOpen) dispatch('close');
    goto(`/search?q=${encodeURIComponent(q)}`);
  }

  function closeSearch() {
    isSearchFocused = false;
    activeIndex = -1;
    searchInput?.blur();
    if (mobileOpen) dispatch('close');
  }

  function selectResult(url: string) {
    isSearchFocused = false;
    activeIndex = -1;
    searchQuery = '';
    searchResults = [];
    if (mobileOpen) dispatch('close');
    goto(url);
  }

  function handleInputKeydown(e: KeyboardEvent) {
    if (e.key === 'ArrowDown') {
      if (searchResults.length === 0) return;
      e.preventDefault();
      isSearchFocused = true;
      activeIndex = activeIndex < searchResults.length - 1 ? activeIndex + 1 : 0;
    } else if (e.key === 'ArrowUp') {
      if (searchResults.length === 0) return;
      e.preventDefault();
      isSearchFocused = true;
      activeIndex = activeIndex > 0 ? activeIndex - 1 : searchResults.length - 1;
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (activeIndex >= 0 && activeIndex < searchResults.length) {
        selectResult(searchResults[activeIndex].url);
      } else {
        submitSearch();
      }
    } else if (e.key === 'Escape') {
      closeSearch();
    }
  }

  function handleWindowPointerDown(e: PointerEvent) {
    if ((isSearchFocused || mobileOpen) && searchContainerEl && !searchContainerEl.contains(e.target as Node)) {
      closeSearch();
    }
  }

  function handleGlobalKeydown(e: KeyboardEvent) {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
      if (!searchInput || searchInput.offsetParent === null) return;
      e.preventDefault();
      searchInput.focus();
      searchInput.select();
    }
  }
</script>

<svelte:window on:keydown={handleGlobalKeydown} on:pointerdown={handleWindowPointerDown} />

<div
  bind:this={searchContainerEl}
  class={mobileOpen
    ? 'fixed inset-x-0 top-0 z-50 px-3 bg-white/95 dark:bg-[#06070b]/95 backdrop-blur-xl border-b border-slate-900/10 dark:border-white/10 safe-top-header flex items-center gap-2 sm:relative sm:inset-auto sm:z-auto sm:!p-0 sm:!h-auto sm:bg-transparent sm:backdrop-blur-none sm:border-none sm:flex-1 sm:max-w-xl sm:block'
    : 'relative flex-1 max-w-xl hidden sm:block'}
>
  <div
    class="relative z-50 flex items-center flex-1 w-full h-10 px-3.5 rounded-[10px] bg-slate-100/90 dark:bg-[#0c0f1a]/90 border border-slate-900/10 dark:border-white/[0.12] transition-all focus-within:border-indigo-500/60 focus-within:ring-2 focus-within:ring-indigo-500/15"
  >
    <Icon name="search" className="w-4 h-4 text-indigo-400 shrink-0" />
    <label for="global-search" class="sr-only">Search movies, TV shows, anime</label>
    <input
      id="global-search"
      type="text"
      autocomplete="off"
      bind:this={searchInput}
      bind:value={searchQuery}
      on:input={handleSearchInput}
      on:focus={() => (isSearchFocused = true)}
      on:keydown={handleInputKeydown}
      placeholder="Search movies, TV shows, anime..."
      class="flex-1 min-w-0 bg-transparent border-none text-base sm:text-xs text-slate-100 placeholder-slate-500 px-3 focus:outline-none"
    />
    {#if mobileOpen && searchQuery}
      <button
        type="button"
        on:click={() => {
          searchQuery = '';
          searchResults = [];
          searchInput?.focus();
        }}
        class="sm:hidden text-xs text-slate-400 hover:text-white px-1.5 py-1 shrink-0"
        aria-label="Clear search"
      >
        Clear
      </button>
    {/if}
    <kbd
      class="hidden sm:inline-block px-1.5 py-0.5 text-[10px] font-mono font-semibold text-slate-400 bg-white/[0.06] border border-white/10 rounded-[5px] shrink-0"
    >
      {isSearchFocused ? 'ESC' : shortcutLabel}
    </kbd>
  </div>

  {#if mobileOpen}
    <button
      type="button"
      on:click={closeSearch}
      class="sm:hidden glass-control !w-9 !px-0 shrink-0"
      aria-label="Close search"
    >
      <Icon name="x" className="w-4 h-4" />
    </button>
  {/if}

  {#if (isSearchFocused || mobileOpen) && searchQuery.trim().length >= 2}
    <div class="glass-popover absolute left-3 right-3 sm:left-0 sm:right-0 top-full mt-2 !rounded-[14px] overflow-hidden z-50">
      <div class="px-3.5 py-2 border-b border-white/[0.07] flex items-center justify-between">
        <span class="bento-label !text-[10px]">Results</span>
        {#if isSearching}
          <span class="text-[10px] font-mono text-indigo-300 animate-pulse">Searching…</span>
        {/if}
      </div>

      <div class="max-h-[60vh] sm:max-h-80 overflow-y-auto p-1.5">
        {#if searchResults.length === 0 && !isSearching}
          <div class="p-4 text-center text-xs text-slate-400">
            No results found for "{searchQuery}".
          </div>
        {:else}
          {#each searchResults as item, idx (item.kind + ':' + item.id)}
            <a
              href={item.url}
              on:mouseenter={() => (activeIndex = idx)}
              on:click={() => {
                isSearchFocused = false;
                activeIndex = -1;
                searchQuery = '';
                searchResults = [];
                if (mobileOpen) dispatch('close');
              }}
              class="group flex items-center gap-3 p-2 rounded-[8px] outline-none transition-colors {activeIndex === idx
                ? 'bg-indigo-500/20 text-white'
                : 'hover:bg-white/[0.06] focus-visible:bg-white/[0.06]'}"
            >
              <div class="w-8 h-11 rounded-[6px] overflow-hidden shrink-0 bg-[#080a12] border border-white/10">
                {#if item.poster}
                  <img src={item.poster} alt="" class="w-full h-full object-cover" loading="lazy" />
                {:else}
                  <div class="w-full h-full flex items-center justify-center">
                    <Icon name={item.kind === 'movie' ? 'movies' : item.kind} className="w-3.5 h-3.5 text-slate-600" />
                  </div>
                {/if}
              </div>
              <div class="flex-1 min-w-0">
                <h4 class="text-xs font-semibold text-slate-100 group-hover:text-indigo-300 truncate">
                  {item.title}
                </h4>
                <div class="flex items-center gap-2 text-[11px] text-slate-400 mt-0.5">
                  {#if item.score != null}
                    <span class="font-mono font-semibold text-amber-400">★ {item.score.toFixed(1)}</span>
                  {/if}
                  {#if item.status}
                    <span class="inline-flex items-center gap-1.5 capitalize text-slate-300">
                      <span class="w-1.5 h-1.5 rounded-full {LIBRARY_STATUS_DOT[item.status] ?? 'bg-slate-400'}"></span>
                      {formatLibraryStatus(item.status)}
                    </span>
                  {/if}
                </div>
              </div>
              <span class="text-[11px] font-mono text-slate-400 shrink-0">
                {item.year ?? 'TBA'} · {item.kind.toUpperCase()}
              </span>
            </a>
          {/each}
        {/if}
      </div>

      <button
        type="button"
        on:mousedown|preventDefault={submitSearch}
        class="w-full h-10 bg-black/20 hover:bg-white/[0.05] text-xs font-semibold text-indigo-300 hover:text-indigo-200 border-t border-white/[0.07] transition-colors flex items-center justify-center gap-1.5"
      >
        <span>View all results for "{searchQuery}"</span>
        <span aria-hidden="true">&rarr;</span>
      </button>
    </div>
  {/if}
</div>
