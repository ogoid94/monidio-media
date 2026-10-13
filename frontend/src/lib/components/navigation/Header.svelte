<script lang="ts">
  import { page } from '$app/stores';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import Icon from './Icons.svelte';

  $: sectionTitle = getSectionTitle($page.url.pathname);

  function getSectionTitle(path: string): string {
    if (path === '/') return 'Discover';
    if (path.startsWith('/anime')) return 'Anime';
    if (path.startsWith('/movies')) return 'Movies';
    if (path.startsWith('/tv')) return 'TV Shows';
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
</script>

<header class="h-16 bg-neutral-900/80 backdrop-blur-md border-b border-neutral-800 sticky top-0 z-20 flex items-center justify-between px-4 md:px-8 select-none">
  <!-- Section Title -->
  <div class="flex items-center gap-3">
    <h2 class="text-lg font-semibold text-neutral-100 tracking-tight">
      {sectionTitle}
    </h2>
  </div>

  <!-- User Status & Actions -->
  <div class="flex items-center gap-3">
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
