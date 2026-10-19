<script lang="ts">
  import { page } from '$app/stores';
  import { goto } from '$app/navigation';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import { api } from '$lib/api';
  import Icon from './Icons.svelte';

  $: sectionTitle = getSectionTitle($page.url.pathname);

  function getSectionTitle(path: string): string {
    if (path === '/') return 'Discover';
    if (path.startsWith('/anime')) return 'Anime';
    if (path.startsWith('/movies')) return 'Movies';
    if (path.startsWith('/tv')) return 'TV Shows';
    if (path.startsWith('/search')) return 'Search';
    if (path.startsWith('/lists')) return 'Lists';
    if (path.startsWith('/history')) return 'History';
    if (path.startsWith('/calendar')) return 'Calendar';
    if (path.startsWith('/stats')) return 'Stats';
    if (path.startsWith('/settings')) return 'Settings';
    if (path.startsWith('/admin')) return 'Administration';
    if (path.startsWith('/about')) return 'About & Attributions';
    return 'Media Tracker';
  }

  function handleLogout() {
    authStore.logoutLocal();
  }

  // Global Search State
  let searchQuery = '';
  let searchScope: 'screen' | 'anime' = 'screen';
  let isSearchFocused = false;
  let isSearching = false;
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

  let lastPathname = $page.url.pathname;
  $: if ($page.url.pathname !== lastPathname) {
    lastPathname = $page.url.pathname;
    if (!$page.url.pathname.startsWith('/search')) {
      searchQuery = '';
      searchResults = [];
    }
    isSearchFocused = false;
  }

  // Reactively auto-scope based on current section if untouched
  $: if ($page.url.pathname.startsWith('/anime')) {
    if (!searchQuery) searchScope = 'anime';
  } else if ($page.url.pathname.startsWith('/movies') || $page.url.pathname.startsWith('/tv')) {
    if (!searchQuery) searchScope = 'screen';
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
      if (searchScope === 'screen') {
        const [movRes, tvRes] = await Promise.all([
          api.GET('/api/v1/movies', { params: { query: { mode: 'search', q } } }),
          api.GET('/api/v1/tv', { params: { query: { mode: 'search', q } } })
        ]);

        const movies = (movRes.data?.items || []).slice(0, 4).map((m) => ({
          id: m.tmdb_id,
          kind: 'movie' as const,
          title: m.title,
          year: m.release_year ?? null,
          poster: m.poster_path ? `https://image.tmdb.org/t/p/w200${m.poster_path}` : null,
          score: m.tmdb_vote_average ?? null,
          status: m.library_status ?? null,
          url: `/movies/${m.tmdb_id}`
        }));

        const shows = (tvRes.data?.items || []).slice(0, 4).map((s) => ({
          id: s.tmdb_id,
          kind: 'tv' as const,
          title: s.title,
          year: s.release_year ?? null,
          poster: s.poster_path ? `https://image.tmdb.org/t/p/w200${s.poster_path}` : null,
          score: s.tmdb_vote_average ?? null,
          status: s.library_status ?? null,
          url: `/tv/${s.tmdb_id}`
        }));

        searchResults = [...movies, ...shows].slice(0, 6);
      } else {
        const { data } = await api.GET('/api/v1/anime', {
          params: { query: { q, limit: 6 } }
        });

        searchResults = (data?.items || []).slice(0, 6).map((a) => ({
          id: a.anilist_id,
          kind: 'anime' as const,
          title: a.display_title,
          year: a.season_year ?? null,
          poster: a.cover_image ?? null,
          score: a.mal_score ?? (a.anilist_average_score ? a.anilist_average_score / 10 : null),
          status: a.library_status ?? null,
          url: `/anime/${a.anilist_id}`
        }));
      }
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

  function handleSearchScopeChange(newScope: 'screen' | 'anime') {
    searchScope = newScope;
    if (searchQuery.trim().length >= 2) {
      executeSearch();
    }
  }

  function submitSearch() {
    const q = searchQuery.trim();
    if (!q) return;
    isSearchFocused = false;
    goto(`/search?q=${encodeURIComponent(q)}&scope=${searchScope}`);
  }
</script>

<header class="h-16 bg-neutral-900/80 backdrop-blur-md border-b border-neutral-800 sticky top-0 z-30 flex items-center justify-between px-4 md:px-8 select-none gap-4">
  <!-- Section Title -->
  <div class="flex items-center gap-3 shrink-0">
    <h2 class="text-lg font-semibold text-neutral-100 tracking-tight">
      {sectionTitle}
    </h2>
  </div>

  <!-- Global Search Bar with Scope Switcher -->
  <div class="relative flex-1 max-w-lg hidden sm:block">
    <div
      class="flex items-center bg-neutral-950/80 border border-neutral-800 rounded-full px-3 py-1.5 transition-all duration-200 focus-within:border-indigo-500/80 focus-within:ring-2 focus-within:ring-indigo-500/20 shadow-inner"
    >
      <Icon name="search" className="w-4 h-4 text-neutral-400 shrink-0 ml-1" />
      <input
        type="text"
        bind:value={searchQuery}
        on:input={handleSearchInput}
        on:focus={() => (isSearchFocused = true)}
        on:keydown={(e) => {
          if (e.key === 'Enter') submitSearch();
          if (e.key === 'Escape') isSearchFocused = false;
        }}
        placeholder={searchScope === 'screen' ? 'Search movies and TV shows...' : 'Search anime catalog...'}
        class="bg-transparent border-none text-xs text-neutral-100 placeholder-neutral-500 px-3 w-full focus:outline-none"
      />

      <!-- Scope Toggle Pill -->
      <div class="inline-flex rounded-full bg-neutral-900 p-0.5 border border-neutral-800/80 shrink-0">
        <button
          type="button"
          on:click={() => handleSearchScopeChange('screen')}
          class="px-2.5 py-0.5 rounded-full text-[10px] font-semibold transition-colors {searchScope === 'screen'
            ? 'bg-indigo-600 text-white shadow-sm'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          Movies & TV
        </button>
        <button
          type="button"
          on:click={() => handleSearchScopeChange('anime')}
          class="px-2.5 py-0.5 rounded-full text-[10px] font-semibold transition-colors {searchScope === 'anime'
            ? 'bg-indigo-600 text-white shadow-sm'
            : 'text-neutral-400 hover:text-neutral-200'}"
        >
          Anime
        </button>
      </div>
    </div>

    <!-- Live Search Dropdown -->
    {#if isSearchFocused && searchQuery.trim().length >= 2}
      <!-- Backdrop click catcher -->
      <div
        class="fixed inset-0 z-40"
        on:click={() => (isSearchFocused = false)}
        on:keydown={(e) => e.key === 'Escape' && (isSearchFocused = false)}
        role="button"
        tabindex="-1"
      ></div>

      <div
        class="absolute left-0 right-0 top-full mt-2 rounded-2xl bg-neutral-900/95 backdrop-blur-xl border border-neutral-800 shadow-2xl overflow-hidden z-50 animate-in fade-in slide-in-from-top-2 duration-150"
      >
        <div class="p-2 border-b border-neutral-800/60 flex items-center justify-between text-[11px] text-neutral-400 px-3">
          <span>
            {searchScope === 'screen' ? 'Movies & TV Results' : 'Anime Results'}
          </span>
          {#if isSearching}
            <span class="text-indigo-400 animate-pulse text-[10px]">Searching...</span>
          {/if}
        </div>

        <div class="max-h-80 overflow-y-auto divide-y divide-neutral-800/40">
          {#if searchResults.length === 0 && !isSearching}
            <div class="p-4 text-center text-xs text-neutral-400">
              No results found for "{searchQuery}".
            </div>
          {:else}
            {#each searchResults as item}
              <a
                href={item.url}
                on:click={() => {
                  isSearchFocused = false;
                  searchQuery = '';
                  searchResults = [];
                }}
                class="flex items-center gap-3 p-2.5 hover:bg-neutral-800/70 transition-colors group"
              >
                <div class="w-9 h-12 rounded bg-neutral-950 overflow-hidden shrink-0">
                  {#if item.poster}
                    <img src={item.poster} alt={item.title} class="w-full h-full object-cover" />
                  {:else}
                    <div class="w-full h-full flex items-center justify-center text-[9px] text-neutral-600">No img</div>
                  {/if}
                </div>
                <div class="flex-1 min-w-0">
                  <div class="flex items-center gap-2">
                    <h4 class="text-xs font-semibold text-neutral-200 group-hover:text-indigo-400 truncate">
                      {item.title}
                    </h4>
                    <span class="text-[10px] px-1.5 py-0.2 rounded bg-neutral-800 text-neutral-400 uppercase font-bold shrink-0">
                      {item.kind}
                    </span>
                  </div>
                  <div class="flex items-center gap-2 text-[11px] text-neutral-400 mt-0.5">
                    <span>{item.year ?? 'TBA'}</span>
                    {#if item.score != null}
                      <span class="text-amber-400 font-medium">★ {item.score.toFixed(1)}</span>
                    {/if}
                    {#if item.status}
                      <span class="text-emerald-400 text-[10px] font-medium capitalize">
                        • {item.status.replace(/_/g, ' ')}
                      </span>
                    {/if}
                  </div>
                </div>
              </a>
            {/each}
          {/if}
        </div>

        <!-- View All Link -->
        <button
          type="button"
          on:click={submitSearch}
          class="w-full p-2.5 bg-neutral-950/80 hover:bg-neutral-800/80 text-center text-xs font-semibold text-indigo-400 hover:text-indigo-300 border-t border-neutral-800/60 transition-colors flex items-center justify-center gap-1.5"
        >
          <span>View all results for "{searchQuery}"</span>
          <span>&rarr;</span>
        </button>
      </div>
    {/if}
  </div>

  <!-- User Status & Actions -->
  <div class="flex items-center gap-3 shrink-0">
    {#if $isAdmin}
      <span class="inline-flex items-center px-2 py-0.5 text-xs font-semibold rounded-full bg-amber-500/15 text-amber-400 border border-amber-500/30">
        Admin
      </span>
    {/if}

    <!-- User Email Badge -->
    <div class="hidden sm:flex items-center gap-2 px-3 py-1.5 rounded-lg bg-neutral-800/60 border border-neutral-700/50 text-xs text-neutral-300">
      <Icon name="user" className="w-3.5 h-3.5 text-neutral-400" />
      <span class="truncate max-w-[180px]">
        {$currentUser?.display_name || $currentUser?.email || 'Authenticated'}
      </span>
    </div>

    <!-- Settings Shortcut -->
    <a
      href="/settings"
      class="p-2 text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800 rounded-lg transition-colors"
      title="User Settings"
    >
      <Icon name="settings" className="w-4 h-4" />
    </a>

    <!-- Cloudflare Access Logout -->
    <a
      href={$currentUser?.logout_url ?? '/cdn-cgi/access/logout'}
      rel="external"
      on:click={handleLogout}
      class="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-neutral-300 hover:text-rose-400 bg-neutral-800 hover:bg-neutral-800/80 border border-neutral-700/60 rounded-lg transition-colors"
      title="Sign out of Cloudflare Access"
    >
      <Icon name="logout" className="w-3.5 h-3.5" />
      <span class="hidden md:inline">Sign out</span>
    </a>
  </div>
</header>
