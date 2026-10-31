<script lang="ts">
  import { page } from '$app/stores';
  import { isAdmin } from '$lib/stores/auth';
  import { sidebarCollapsed, toggleSidebar } from '$lib/stores/ui';
  import {
    PRIMARY_NAV_ITEMS,
    ADMIN_NAV_ITEM,
    FOOTER_NAV_ITEMS,
    isPathActive,
    filterNavByAccess
  } from './NavLinks';
  import DockLink from './DockLink.svelte';
  import Icon from './Icons.svelte';

  $: visiblePrimary = filterNavByAccess(PRIMARY_NAV_ITEMS, $isAdmin);
  $: catalogItems = visiblePrimary.filter((i) => i.group === 'catalog');
  $: trackingItems = visiblePrimary.filter((i) => i.group !== 'catalog');
  $: adminItems = filterNavByAccess([ADMIN_NAV_ITEM], $isAdmin);
  $: footerItems = filterNavByAccess(FOOTER_NAV_ITEMS, $isAdmin);

  $: collapsed = $sidebarCollapsed;
  $: pathname = $page.url.pathname;
</script>

<aside
  class="hidden md:flex flex-col fixed left-6 lg:left-8 top-[80px] z-30 h-fit max-h-[calc(100vh-96px)] glass-dock p-2 select-none transition-[width] duration-300 ease-out {collapsed
    ? 'w-[64px]'
    : 'w-56'}"
  aria-label="Primary navigation"
>
  <nav
    class="flex flex-col gap-1 {collapsed ? 'overflow-visible' : 'overflow-y-auto overflow-x-hidden'}"
  >
    {#each catalogItems as item (item.path)}
      <DockLink {item} {collapsed} active={isPathActive(item.path, pathname)} />
    {/each}

    <div class="h-px bg-white/[0.08] my-1.5 mx-2 shrink-0" aria-hidden="true"></div>

    {#each trackingItems as item (item.path)}
      <DockLink {item} {collapsed} active={isPathActive(item.path, pathname)} />
    {/each}

    <div class="h-px bg-white/[0.08] my-1.5 mx-2 shrink-0" aria-hidden="true"></div>

    {#each adminItems as item (item.path)}
      <DockLink
        {item}
        {collapsed}
        tone="admin"
        active={isPathActive(item.path, pathname)}
      >
        <span
          slot="trailing"
          class="ml-auto text-[9px] font-bold uppercase tracking-wider px-1.5 py-0.5 rounded-[6px] bg-amber-500/15 text-amber-300 border border-amber-400/30"
        >
          Admin
        </span>
      </DockLink>
    {/each}

    {#each footerItems as item (item.path)}
      <DockLink {item} {collapsed} active={isPathActive(item.path, pathname)} />
    {/each}

    <button
      type="button"
      on:click={toggleSidebar}
      class="mt-0.5 h-10 w-full inline-flex items-center gap-3 rounded-[13px] text-[13px] font-semibold text-slate-400 hover:text-slate-100 hover:bg-white/[0.06] transition-colors {collapsed
        ? 'justify-center px-0'
        : 'px-3'}"
      aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
      aria-expanded={!collapsed}
      title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
    >
      <Icon name={collapsed ? 'chevron-right' : 'chevron-left'} className="w-[18px] h-[18px] shrink-0" />
      {#if !collapsed}
        <span class="truncate">Collapse</span>
      {/if}
    </button>
  </nav>
</aside>
