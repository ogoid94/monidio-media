<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import { api } from '$lib/api';
  import Icon from './Icons.svelte';

  interface Crumb {
    label: string;
    href: string | null;
  }

  const SECTIONS: Array<{ prefix: string; label: string; href: string | null }> = [
    { prefix: '/anime', label: 'Anime', href: '/anime' },
    { prefix: '/movies', label: 'Movies', href: '/movies' },
    { prefix: '/tv', label: 'TV Shows', href: '/tv' },
    { prefix: '/continue-watching', label: 'Continue Watching', href: '/continue-watching' },
    { prefix: '/actors', label: 'Actors', href: null },
    { prefix: '/search', label: 'Search', href: '/search' },
    { prefix: '/lists', label: 'Lists', href: '/lists' },
    { prefix: '/library', label: 'Library', href: '/library' },
    { prefix: '/history', label: 'History', href: '/history' },
    { prefix: '/calendar', label: 'Calendar', href: '/calendar' },
    { prefix: '/stats', label: 'Stats', href: '/stats' },
    { prefix: '/settings', label: 'Settings', href: '/settings' },
    { prefix: '/admin', label: 'Administration', href: '/admin' },
    { prefix: '/about', label: 'About & Attributions', href: '/about' }
  ];

  /** Section title plus parent links on sub-routes, e.g. "Movies / Details". */
  function getCrumbs(path: string): Crumb[] {
    if (path === '/') return [{ label: 'Discover', href: null }];
    const section = SECTIONS.find((s) => path === s.prefix || path.startsWith(s.prefix + '/'));
    if (!section) return [{ label: 'Media Tracker', href: null }];

    const rest = path.slice(section.prefix.length).split('/').filter(Boolean);
    if (rest.length === 0) return [{ label: section.label, href: null }];

    const crumbs: Crumb[] = [{ label: section.label, href: section.href }];
    const seasonIdx = rest.indexOf('season');
    if (seasonIdx > 0) {
      crumbs.push({ label: 'Details', href: `${section.prefix}/${rest.slice(0, seasonIdx).join('/')}` });
      const n = rest[seasonIdx + 1];
      crumbs.push({ label: n ? `Season ${n}` : 'Season', href: null });
    } else {
      crumbs.push({ label: 'Details', href: null });
    }
    return crumbs;
  }

  $: crumbs = getCrumbs($page.url.pathname);

  const STATUS_DOT: Record<string, string> = {
    plan_to_watch: 'bg-cyan-400 shadow-[0_0_8px_#22d3ee]',
    watching: 'bg-amber-400 shadow-[0_0_8px_#fbbf24]',
    completed: 'bg-emerald-400 shadow-[0_0_8px_#34d399]',
    dropped: 'bg-rose-400 shadow-[0_0_8px_#fb7185]'
  };

  function statusLabel(status: string): string {
    return status.replace(/_/g, ' ');
  }

  // Global search state
  let searchContainerEl: HTMLElement | null = null;
  let searchInput: HTMLInputElement | null = null;
  let searchQuery = '';
  let isSearchFocused = false;
  let isSearching = false;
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
        poster: m.poster_path ? `https://image.tmdb.org/t/p/w200${m.poster_path}` : null,
        score: m.tmdb_vote_average ?? null,
        status: m.library_status ?? null,
        url: `/movies/${m.tmdb_id}`
      }));

      const shows = (tvRes.data?.items || []).slice(0, 3).map((s) => ({
        id: s.tmdb_id,
        kind: 'tv' as const,
        title: s.title,
        year: s.release_year ?? null,
        poster: s.poster_path ? `https://image.tmdb.org/t/p/w200${s.poster_path}` : null,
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
    } catch {
      searchResults = [];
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
    goto(`/search?q=${encodeURIComponent(q)}`);
  }

  function closeSearch() {
    isSearchFocused = false;
    searchInput?.blur();
  }

  function handleWindowPointerDown(e: PointerEvent) {
    if (isSearchFocused && searchContainerEl && !searchContainerEl.contains(e.target as Node)) {
      closeSearch();
    }
  }

  function handleLogout() {
    authStore.logoutLocal();
  }

  /** ⌘K / Ctrl+K focuses the spotlight search from anywhere. */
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

<header
  class="w-full sticky top-0 z-40 h-16 px-4 md:px-6 flex items-center justify-between gap-4 bg-[#06070b]/80 backdrop-blur-xl border-b border-white/[0.06] select-none"
>
  <!-- Brand + Contextual breadcrumb -->
  <div class="flex items-center gap-3 min-w-0 shrink sm:flex-1">
    <a
      href="/"
      class="w-9 h-9 shrink-0 rounded-[11px] bg-gradient-to-br from-indigo-500 to-purple-600 shadow-lg shadow-indigo-500/25 border border-white/25 flex items-center justify-center outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50"
      aria-label="Monidio home"
      title="Monidio home"
    >
      <Icon name="anime" className="w-5 h-5 text-white" />
    </a>

    <nav class="flex items-center gap-1.5 min-w-0" aria-label="Breadcrumb">
      {#each crumbs as crumb, i (i)}
        {#if i > 0}
          <span class="text-slate-600 text-sm" aria-hidden="true">/</span>
        {/if}
        {#if crumb.href}
          <a
            href={crumb.href}
            class="text-sm font-medium text-slate-400 hover:text-indigo-300 transition-colors truncate"
          >
            {crumb.label}
          </a>
        {:else}
          <h2
            class="truncate tracking-tight {i === 0 ? 'text-lg font-semibold text-white' : 'text-sm font-semibold text-slate-100'}"
            aria-current="page"
          >
            {crumb.label}
          </h2>
        {/if}
      {/each}
    </nav>
  </div>

  <!-- Spotlight search -->
  <div bind:this={searchContainerEl} class="relative flex-1 max-w-xl hidden sm:block">
    <div
      class="relative z-50 flex items-center w-full h-10 px-3.5 rounded-[12px] bg-[#0c0f1a]/90 border border-white/[0.12] shadow-inner transition-all focus-within:border-indigo-400/50 focus-within:ring-2 focus-within:ring-indigo-500/15"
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
        on:keydown={(e) => {
          if (e.key === 'Enter') submitSearch();
          if (e.key === 'Escape') closeSearch();
        }}
        placeholder="Search movies, TV shows, anime..."
        class="flex-1 min-w-0 bg-transparent border-none text-xs text-slate-100 placeholder-slate-500 px-3 focus:outline-none"
      />
      <kbd
        class="px-1.5 py-0.5 text-[10px] font-mono font-semibold text-slate-400 bg-white/[0.06] border border-white/10 rounded-[5px] shrink-0"
      >
        {isSearchFocused ? 'ESC' : shortcutLabel}
      </kbd>
    </div>

    <!-- Live search dropdown -->
    {#if isSearchFocused && searchQuery.trim().length >= 2}
      <div class="glass-popover absolute left-0 right-0 top-full mt-2 !rounded-[14px] overflow-hidden z-50">
        <div class="px-3.5 py-2 border-b border-white/[0.07] flex items-center justify-between">
          <span class="bento-label !text-[10px]">Results</span>
          {#if isSearching}
            <span class="text-[10px] font-mono text-indigo-300 animate-pulse">Searching…</span>
          {/if}
        </div>

        <div class="max-h-80 overflow-y-auto p-1.5">
          {#if searchResults.length === 0 && !isSearching}
            <div class="p-4 text-center text-xs text-slate-400">
              No results found for "{searchQuery}".
            </div>
          {:else}
            {#each searchResults as item (item.kind + ':' + item.id)}
              <a
                href={item.url}
                on:click={() => {
                  isSearchFocused = false;
                  searchQuery = '';
                  searchResults = [];
                }}
                class="group flex items-center gap-3 p-2 rounded-[10px] hover:bg-white/[0.06] focus-visible:bg-white/[0.06] outline-none transition-colors"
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
                        <span class="w-1.5 h-1.5 rounded-full {STATUS_DOT[item.status] ?? 'bg-slate-400'}"></span>
                        {statusLabel(item.status)}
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

        <!-- View all link -->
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

  <!-- Right cluster -->
  <div class="flex items-center justify-end gap-2.5 shrink-0 sm:flex-1">
    <!-- Mobile: search shortcut -->
    <a href="/search" class="sm:hidden glass-control !w-9 !px-0" aria-label="Search">
      <Icon name="search" className="w-4 h-4 text-indigo-400" />
    </a>

    {#if $isAdmin}
      <span
        class="hidden lg:inline-flex items-center px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider rounded-[6px] bg-amber-500/15 text-amber-300 border border-amber-400/30"
      >
        Admin
      </span>
    {/if}

    <a
      href="/settings"
      class="hidden lg:inline-flex glass-control max-w-[220px]"
      title="User settings"
    >
      <Icon name="user" className="w-3.5 h-3.5 text-slate-400" />
      <span class="truncate">{$currentUser?.display_name || $currentUser?.email || 'Authenticated'}</span>
    </a>

    <a
      href={$currentUser?.logout_url ?? '/cdn-cgi/access/logout'}
      rel="external"
      on:click={handleLogout}
      class="hidden md:inline-flex glass-control !w-9 !px-0 hover:!text-rose-300 hover:!border-rose-400/35"
      title="Sign out of Cloudflare Access"
      aria-label="Sign out"
    >
      <Icon name="logout" className="w-4 h-4" />
    </a>
  </div>
</header>
