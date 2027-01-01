<script lang="ts">
  import { slide } from 'svelte/transition';
  import { page } from '$app/stores';
  import { openSection } from '$lib/stores/navigation';
  import { menuCollapsed, setMenuCollapsed, visibleKinds } from '$lib/stores/preferences';
  import type { MediaKind } from '$lib/utils/media';
  import { SECTION_TABS } from '$lib/utils/sections';
  import { TRACKING_NAV_ITEMS, catalogNavItems, isPathActive } from './NavLinks';
  import Icon from './Icons.svelte';

  /** The section whose tabs are listed; one at a time keeps the menu short. */
  let unfolded: MediaKind | null = null;

  $: collapsed = $menuCollapsed;
  $: sections = catalogNavItems($visibleKinds);
  $: pathname = $page.url.pathname;
  $: activeKind = sections.find((item) => item.kind && isPathActive(item.path, pathname))?.kind;
  // Opening a section unfolds it
  $: unfolded = activeKind ?? null;

  const calm =
    typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches;

  /** The tab you are on already brings you back to its top. */
  function openTab(e: MouseEvent, isOpen: boolean) {
    if (!isOpen || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  const look = (active: boolean) =>
    active
      ? 'text-white bg-accent-500/15'
      : 'text-slate-300 hover:text-white hover:bg-white/[0.06]';
  const iconLook = (active: boolean) => (active ? 'text-accent-400' : 'text-slate-400');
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
    {#each sections as item (item.path)}
      {@const active = isPathActive(item.path, pathname)}
      {@const isUnfolded = !collapsed && item.kind != null && item.kind === unfolded}
      <div class="relative">
        <a
          href={item.path}
          aria-label={collapsed ? item.label : undefined}
          aria-current={active ? 'page' : undefined}
          class="panel-link group {look(active)}"
        >
          <Icon name={item.icon} className="w-[18px] h-[18px] shrink-0 {iconLook(active)}" />
          {#if collapsed}
            <span class="panel-hint glass-popover" aria-hidden="true">{item.label}</span>
          {:else}
            <span class="truncate">{item.label}</span>
          {/if}
        </a>
        {#if !collapsed && item.kind}
          <button
            type="button"
            class="panel-fold"
            aria-label="Pages of {item.label}"
            aria-expanded={isUnfolded}
            on:click={() => (unfolded = isUnfolded ? null : (item.kind ?? null))}
          >
            <Icon
              name="chevron-right"
              className="w-4 h-4 transition-transform duration-150 {isUnfolded ? 'rotate-90' : ''}"
            />
          </button>
        {/if}
      </div>
      {#if isUnfolded && item.kind}
        <div transition:slide={{ duration: calm ? 0 : 150 }} class="panel-tabs">
          {#each SECTION_TABS[item.kind] as tab (tab.id)}
            {@const isOpen = $openSection?.kind === item.kind && $openSection.mode === tab.id}
            <a
              href="{item.path}?tab={tab.id}"
              data-sveltekit-replacestate={pathname === item.path ? '' : 'off'}
              aria-current={isOpen ? 'page' : undefined}
              on:click={(e) => openTab(e, isOpen)}
              class="panel-tab {isOpen
                ? 'text-accent-300 font-semibold'
                : 'text-slate-400 hover:text-white'}"
            >
              {tab.label}
            </a>
          {/each}
        </div>
      {/if}
    {/each}

    <div class="h-px bg-white/[0.08] my-2" aria-hidden="true"></div>

    <!-- Your own pages: symbols in one row, or below each other while collapsed -->
    <div class={collapsed ? '' : 'flex justify-between'}>
      {#each TRACKING_NAV_ITEMS as item (item.path)}
        {@const active = isPathActive(item.path, pathname)}
        <a
          href={item.path}
          aria-label={item.label}
          title={collapsed ? undefined : item.label}
          aria-current={active ? 'page' : undefined}
          class="panel-link group {collapsed ? '' : '!px-0 w-8 justify-center'} {look(active)}"
        >
          <Icon name={item.icon} className="w-[18px] h-[18px] shrink-0 {iconLook(active)}" />
          {#if collapsed}
            <span class="panel-hint glass-popover" aria-hidden="true">{item.label}</span>
          {/if}
        </a>
      {/each}
    </div>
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
