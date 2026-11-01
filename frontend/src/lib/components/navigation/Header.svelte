<script lang="ts">
  import { page } from '$app/stores';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import Icon from './Icons.svelte';
  import SpotlightSearch from './SpotlightSearch.svelte';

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

  function getCrumbs(path: string): Crumb[] {
    if (path === '/') return [{ label: 'Discover', href: null }];
    const section = SECTIONS.find((s) => path === s.prefix || path.startsWith(s.prefix + '/'));
    if (!section) return [{ label: 'Monidio Media', href: null }];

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

  function handleLogout() {
    authStore.logoutLocal();
  }
</script>

<header
  class="w-full sticky top-0 z-40 h-16 px-4 md:px-6 flex items-center justify-between gap-4 bg-[#06070b]/80 backdrop-blur-xl border-b border-white/[0.06] select-none"
>
  <div class="flex items-center gap-3 min-w-0 shrink sm:flex-1">
    <a
      href="/"
      class="w-9 h-9 shrink-0 rounded-[11px] bg-gradient-to-br from-indigo-500 to-purple-600 shadow-lg shadow-indigo-500/25 border border-white/25 flex items-center justify-center outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50"
      aria-label="Monidio Media home"
      title="Monidio Media home"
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

  <SpotlightSearch />

  <div class="flex items-center justify-end gap-2.5 shrink-0 sm:flex-1">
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
