<script lang="ts">
  import { page } from '$app/stores';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import { sidebarCollapsed, toggleSidebar } from '$lib/stores/ui';
  import { PRIMARY_NAV_ITEMS, ADMIN_NAV_ITEM, FOOTER_NAV_ITEMS } from './NavLinks';
  import Icon from './Icons.svelte';

  function isPathActive(path: string, currentPath: string): boolean {
    if (path === '/') return currentPath === '/';
    return currentPath === path || currentPath.startsWith(path + '/');
  }

  function handleLogout() {
    authStore.logoutLocal();
  }
</script>

<aside
  class="hidden md:flex flex-col h-screen fixed left-0 top-0 bg-neutral-900 border-r border-neutral-800 select-none z-30 transition-all duration-300 ease-in-out {$sidebarCollapsed
    ? 'w-20'
    : 'w-64'}"
>
  <!-- Brand Header -->
  <div
    class="relative flex items-center h-16 border-b border-neutral-800 {$sidebarCollapsed
      ? 'justify-center px-2'
      : 'justify-between px-4'}"
  >
    <a href="/" class="flex items-center gap-3 min-w-0">
      <div class="w-9 h-9 shrink-0 rounded-xl bg-indigo-600 flex items-center justify-center text-white shadow-md shadow-indigo-600/30">
        <Icon name="anime" className="w-5 h-5 text-white" />
      </div>
      {#if !$sidebarCollapsed}
        <div class="truncate">
          <h1 class="text-base font-bold text-neutral-100 tracking-tight truncate">Monidio Media</h1>
          <p class="text-xs text-neutral-400 truncate">Tracker & Discovery</p>
        </div>
      {/if}
    </a>

    <!-- Collapse Toggle Button -->
    <button
      type="button"
      on:click={toggleSidebar}
      class="p-1.5 rounded-lg text-neutral-400 hover:text-white transition-colors {$sidebarCollapsed
        ? 'absolute -right-3 top-5 z-40 bg-neutral-900 border border-neutral-700 shadow-lg hover:bg-neutral-800'
        : 'hover:bg-neutral-800 ml-auto'}"
      title={$sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
    >
      <Icon name={$sidebarCollapsed ? 'chevron-right' : 'chevron-left'} className="w-4 h-4" />
    </button>
  </div>

  <!-- Primary Navigation Links -->
  <div class="flex-1 overflow-y-auto px-3 py-4 space-y-1 overflow-x-hidden">
    {#each PRIMARY_NAV_ITEMS as item}
      {@const active = isPathActive(item.path, $page.url.pathname)}
      <a
        href={item.path}
        title={$sidebarCollapsed ? item.label : undefined}
        class="flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm transition-colors {$sidebarCollapsed ? 'justify-center' : ''} {active
          ? 'bg-neutral-800 text-white font-semibold shadow-sm'
          : 'text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800/60'}"
      >
        <Icon name={item.icon} className="w-5 h-5 min-w-5 {active ? 'text-indigo-400' : 'text-neutral-400'}" />
        {#if !$sidebarCollapsed}
          <span class="truncate">{item.label}</span>
        {/if}
      </a>
    {/each}

    <!-- Admin Section -->
    {#if $isAdmin}
      {@const active = isPathActive(ADMIN_NAV_ITEM.path, $page.url.pathname)}
      <div class="pt-4 mt-4 border-t border-neutral-800/80">
        {#if !$sidebarCollapsed}
          <div class="px-3 pb-2 text-[11px] font-semibold tracking-wider text-neutral-400 uppercase truncate">
            Administration
          </div>
        {/if}
        <a
          href={ADMIN_NAV_ITEM.path}
          title={$sidebarCollapsed ? ADMIN_NAV_ITEM.label : undefined}
          class="flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm transition-colors {$sidebarCollapsed ? 'justify-center' : ''} {active
            ? 'bg-neutral-800 text-amber-300 font-semibold shadow-sm'
            : 'text-neutral-400 hover:text-amber-300 hover:bg-neutral-800/60'}"
        >
          <Icon name={ADMIN_NAV_ITEM.icon} className="w-5 h-5 min-w-5 {active ? 'text-amber-400' : 'text-neutral-400'}" />
          {#if !$sidebarCollapsed}
            <span class="truncate">{ADMIN_NAV_ITEM.label}</span>
            <span class="ml-auto text-[10px] font-bold px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-400 border border-amber-500/30">
              Admin
            </span>
          {/if}
        </a>
      </div>
    {/if}

    <!-- Secondary Links -->
    <div class="pt-4 mt-4 border-t border-neutral-800/80">
      {#each FOOTER_NAV_ITEMS as item}
        {@const active = isPathActive(item.path, $page.url.pathname)}
        <a
          href={item.path}
          title={$sidebarCollapsed ? item.label : undefined}
          class="flex items-center gap-3 px-3 py-2 rounded-lg text-xs transition-colors {$sidebarCollapsed ? 'justify-center' : ''} {active
            ? 'bg-neutral-800 text-white font-semibold'
            : 'text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800/60'}"
        >
          <Icon name={item.icon} className="w-4 h-4 min-w-4 {active ? 'text-indigo-400' : 'text-neutral-400'}" />
          {#if !$sidebarCollapsed}
            <span class="truncate">{item.label}</span>
          {/if}
        </a>
      {/each}
    </div>
  </div>

  <!-- User Profile & Cloudflare Logout Card -->
  <div class="p-3 border-t border-neutral-800 bg-neutral-900/80">
    <div class="flex items-center justify-between gap-2 px-2 py-2 rounded-lg bg-neutral-950/60 border border-neutral-800 {$sidebarCollapsed ? 'justify-center' : ''}">
      {#if !$sidebarCollapsed}
        <div class="min-w-0 flex-1">
          <div class="flex items-center gap-1.5">
            <p class="text-xs font-medium text-neutral-200 truncate" title={$currentUser?.email ?? 'Connecting...'}>
              {$currentUser?.display_name || $currentUser?.email || 'Guest'}
            </p>
            {#if $isAdmin}
              <span class="px-1.5 py-0.2 text-[9px] font-bold rounded bg-amber-500/20 text-amber-400 border border-amber-500/30">
                Admin
              </span>
            {/if}
          </div>
          <p class="text-[10px] text-neutral-400 truncate">
            {$currentUser?.email ?? 'Cloudflare Access'}
          </p>
        </div>
      {/if}

      <!-- Cloudflare Access Logout Link -->
      <a
        href={$currentUser?.logout_url ?? '/cdn-cgi/access/logout'}
        rel="external"
        on:click={handleLogout}
        class="p-1.5 text-neutral-400 hover:text-rose-400 hover:bg-neutral-800 rounded transition-colors"
        title="Sign out of Cloudflare Access"
      >
        <Icon name="logout" className="w-4 h-4" />
      </a>
    </div>
  </div>
</aside>
