<script lang="ts">
  import { page } from '$app/stores';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import { sidebarCollapsed, toggleSidebar } from '$lib/stores/ui';
  import { PRIMARY_NAV_ITEMS, ADMIN_NAV_ITEM, FOOTER_NAV_ITEMS } from './NavLinks';
  import DockLink from './DockLink.svelte';
  import Icon from './Icons.svelte';

  const catalogItems = PRIMARY_NAV_ITEMS.filter((i) => i.group === 'catalog');
  const trackingItems = PRIMARY_NAV_ITEMS.filter((i) => i.group !== 'catalog');

  function isPathActive(path: string, currentPath: string): boolean {
    if (path === '/') return currentPath === '/';
    return currentPath === path || currentPath.startsWith(path + '/');
  }

  function handleLogout() {
    authStore.logoutLocal();
  }

  $: collapsed = $sidebarCollapsed;
  $: pathname = $page.url.pathname;
  $: userLabel = $currentUser?.display_name || $currentUser?.email || 'Guest';
  $: userInitial = userLabel.trim().charAt(0).toUpperCase() || '?';
</script>

<aside
  class="hidden md:flex flex-col fixed left-3.5 top-3.5 bottom-3.5 z-40 glass-dock select-none transition-[width] duration-300 ease-out {collapsed
    ? 'w-[68px]'
    : 'w-60'}"
  aria-label="Primary navigation"
>
  <!-- Brand mark -->
  <a
    href="/"
    class="flex items-center gap-3 h-[72px] shrink-0 outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50 rounded-t-[26px] {collapsed
      ? 'justify-center px-0'
      : 'px-4'}"
    aria-label="Monidio home"
  >
    <span
      class="w-10 h-10 shrink-0 rounded-[14px] bg-gradient-to-br from-indigo-500 to-purple-600 shadow-lg shadow-indigo-500/30 border border-white/25 flex items-center justify-center"
    >
      <Icon name="anime" className="w-5 h-5 text-white" />
    </span>
    {#if !collapsed}
      <span class="min-w-0">
        <span class="block text-[15px] font-bold tracking-tight text-white truncate">Monidio</span>
        <span class="block text-[10px] font-medium uppercase tracking-[0.14em] text-slate-400 truncate">Media Tracker</span>
      </span>
    {/if}
  </a>

  <div class="h-px bg-white/[0.08] mx-3 shrink-0" aria-hidden="true"></div>

  <!-- Groups 1 & 2. Collapsed dock stays overflow-visible so tooltips are not clipped. -->
  <nav
    class="flex-1 min-h-0 px-2.5 py-3 flex flex-col gap-1 {collapsed ? 'overflow-visible' : 'overflow-y-auto overflow-x-hidden'}"
  >
    {#if !collapsed}
      <span class="bento-label px-3 pt-1 pb-1.5 !text-[10px]">Discover</span>
    {/if}
    {#each catalogItems as item (item.path)}
      <DockLink {item} {collapsed} active={isPathActive(item.path, pathname)} />
    {/each}

    <div class="h-px bg-white/[0.08] my-1.5 mx-2" aria-hidden="true"></div>

    {#if !collapsed}
      <span class="bento-label px-3 pt-1 pb-1.5 !text-[10px]">Tracking</span>
    {/if}
    {#each trackingItems as item (item.path)}
      <DockLink {item} {collapsed} active={isPathActive(item.path, pathname)} />
    {/each}
  </nav>

  <!-- Group 3: system & footer -->
  <div class="shrink-0 px-2.5 pb-2.5 pt-2 flex flex-col gap-1 border-t border-white/[0.07]">
    {#if $isAdmin}
      <DockLink
        item={ADMIN_NAV_ITEM}
        {collapsed}
        tone="admin"
        active={isPathActive(ADMIN_NAV_ITEM.path, pathname)}
      >
        <span
          slot="trailing"
          class="ml-auto text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded-[6px] bg-amber-500/15 text-amber-300 border border-amber-400/30"
        >
          Admin
        </span>
      </DockLink>
    {/if}

    {#each FOOTER_NAV_ITEMS as item (item.path)}
      <DockLink {item} {collapsed} active={isPathActive(item.path, pathname)} />
    {/each}

    <!-- User identity & Cloudflare Access logout -->
    <div
      class="mt-1 flex items-center gap-2 glass-inset !rounded-[12px] {collapsed ? 'flex-col p-1.5' : 'p-2'}"
    >
      <span
        class="w-8 h-8 shrink-0 rounded-[10px] bg-gradient-to-br from-slate-600/60 to-slate-800/60 border border-white/10 flex items-center justify-center text-xs font-bold text-slate-100"
        title={$currentUser?.email ?? 'Cloudflare Access'}
      >
        {userInitial}
      </span>
      {#if !collapsed}
        <span class="min-w-0 flex-1">
          <span class="block text-xs font-semibold text-slate-100 truncate" title={$currentUser?.email ?? 'Connecting...'}>
            {userLabel}
          </span>
          <span class="block text-[10px] text-slate-400 truncate">
            {$currentUser?.email ?? 'Cloudflare Access'}
          </span>
        </span>
      {/if}
      <a
        href={$currentUser?.logout_url ?? '/cdn-cgi/access/logout'}
        rel="external"
        on:click={handleLogout}
        class="w-8 h-8 shrink-0 inline-flex items-center justify-center rounded-[10px] text-slate-400 hover:text-rose-300 hover:bg-rose-500/10 transition-colors"
        title="Sign out of Cloudflare Access"
        aria-label="Sign out"
      >
        <Icon name="logout" className="w-4 h-4" />
      </a>
    </div>

    <!-- Expand / collapse -->
    <button
      type="button"
      on:click={toggleSidebar}
      class="mt-1 h-8 w-full inline-flex items-center gap-2 rounded-[10px] text-[11px] font-semibold text-slate-400 hover:text-slate-100 hover:bg-white/[0.06] transition-colors {collapsed
        ? 'justify-center'
        : 'px-3'}"
      aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
      aria-expanded={!collapsed}
      title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
    >
      <Icon name={collapsed ? 'chevron-right' : 'chevron-left'} className="w-4 h-4" />
      {#if !collapsed}
        <span>Collapse</span>
      {/if}
    </button>
  </div>
</aside>
