<script lang="ts">
  import { page } from '$app/stores';
  import { visibleKinds } from '$lib/stores/preferences';
  import { sidebarCollapsed, toggleSidebar } from '$lib/stores/ui';
  import { TRACKING_NAV_ITEMS, catalogNavItems, isPathActive } from './NavLinks';
  import DockLink from './DockLink.svelte';
  import Icon from './Icons.svelte';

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
    {#each catalogNavItems($visibleKinds) as item (item.path)}
      <DockLink {item} {collapsed} active={isPathActive(item.path, pathname)} />
    {/each}

    <div class="h-px bg-white/[0.08] my-1.5 mx-2 shrink-0" aria-hidden="true"></div>

    {#each TRACKING_NAV_ITEMS as item (item.path)}
      <DockLink {item} {collapsed} active={isPathActive(item.path, pathname)} />
    {/each}

    <div class="pt-1 flex {collapsed ? 'justify-center' : 'justify-end px-1'}">
      <button
        type="button"
        on:click={toggleSidebar}
        class="h-8 w-8 inline-flex items-center justify-center rounded-[8px] text-slate-400 hover:text-slate-100 hover:bg-white/[0.06] transition-colors"
        aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        aria-expanded={!collapsed}
        title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
      >
        <Icon name={collapsed ? 'chevron-right' : 'chevron-left'} className="w-4 h-4 shrink-0" />
      </button>
    </div>
  </nav>
</aside>
