<script lang="ts">
  import { page } from '$app/stores';
  import { menuCollapsed, setMenuCollapsed, visibleKinds } from '$lib/stores/preferences';
  import { TRACKING_NAV_ITEMS, catalogNavItems, isPathActive, type NavItem } from './NavLinks';
  import Icon from './Icons.svelte';

  let groups: NavItem[][] = [];

  $: collapsed = $menuCollapsed;
  $: groups = [catalogNavItems($visibleKinds), TRACKING_NAV_ITEMS];
  $: pathname = $page.url.pathname;
</script>

<!-- Main menu on computers; its width is --panel-width (app.css) -->
<aside
  class="side-panel hidden md:flex flex-col fixed inset-y-0 left-0 z-40 border-r border-slate-900/[0.08] dark:border-white/[0.06] bg-white dark:bg-[#120e0f] select-none"
>
  <a
    href="/"
    class="flex items-center gap-2.5 h-16 shrink-0 px-[18px] outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent-400/50"
    aria-label="Monidio Media home"
    title="Monidio Media"
  >
    <img src="/logo-mark.png?v=2" alt="" class="w-9 h-9 object-contain shrink-0" />
    {#if !collapsed}
      <span class="text-base font-extrabold tracking-tight text-white truncate" style="font-stretch: 110%;">
        Monidio Media
      </span>
    {/if}
  </a>

  <!-- The names beside the icons stand outside the panel, so it can't scroll while collapsed -->
  <nav
    class="flex-1 min-h-0 px-3 py-2 {collapsed ? '' : 'overflow-y-auto overflow-x-hidden'}"
    aria-label="Primary navigation"
  >
    {#each groups as items, i}
      {#if i > 0}
        <div class="h-px bg-white/[0.08] my-2" aria-hidden="true"></div>
      {/if}
      {#each items as item (item.path)}
        {@const active = isPathActive(item.path, pathname)}
        <a
          href={item.path}
          aria-label={collapsed ? item.label : undefined}
          aria-current={active ? 'page' : undefined}
          class="panel-link group {active
            ? 'text-white bg-accent-500/15 shadow-[inset_3px_0_0_#f2415a]'
            : 'text-slate-300 hover:text-white hover:bg-white/[0.06]'}"
        >
          <Icon
            name={item.icon}
            className="w-[18px] h-[18px] shrink-0 {active ? 'text-accent-400' : 'text-slate-400'}"
          />
          {#if collapsed}
            <span
              class="glass-popover pointer-events-none absolute left-full top-1/2 -translate-y-1/2 ml-3 px-2.5 py-1.5 whitespace-nowrap text-xs text-slate-100 opacity-0 transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100"
              aria-hidden="true"
            >
              {item.label}
            </span>
          {:else}
            <span class="truncate">{item.label}</span>
          {/if}
        </a>
      {/each}
    {/each}
  </nav>

  <div class="shrink-0 px-3 py-2 border-t border-slate-900/[0.08] dark:border-white/[0.06]">
    <button
      type="button"
      on:click={() => setMenuCollapsed(!collapsed)}
      aria-expanded={!collapsed}
      aria-label={collapsed ? 'Expand menu' : 'Collapse menu'}
      title={collapsed ? 'Expand menu' : 'Collapse menu'}
      class="panel-link w-full text-slate-400 hover:text-white hover:bg-white/[0.06]"
    >
      <Icon name={collapsed ? 'chevron-right' : 'chevron-left'} className="w-[18px] h-[18px] shrink-0" />
      {#if !collapsed}<span>Collapse</span>{/if}
    </button>
  </div>
</aside>
