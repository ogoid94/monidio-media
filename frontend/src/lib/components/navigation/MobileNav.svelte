<script lang="ts">
  import { page } from '$app/stores';
  import { visibleKinds } from '$lib/stores/preferences';
  import { TRACKING_NAV_ITEMS, catalogNavItems, isPathActive } from './NavLinks';
  import Icon from './Icons.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';

  let isDrawerOpen = false;

  // Home and three sections fit in the bar; the other sections go under "More"
  const BAR_ITEMS = 4;
  $: catalogItems = catalogNavItems($visibleKinds);
  $: mobileTabs = catalogItems.slice(0, BAR_ITEMS);
  $: moreSections = catalogItems.slice(BAR_ITEMS);
  $: isMoreActive =
    [...moreSections, ...TRACKING_NAV_ITEMS].some((item) =>
      isPathActive(item.path, $page.url.pathname)
    ) || $page.url.pathname.startsWith('/actors');

  function toggleDrawer() {
    isDrawerOpen = !isDrawerOpen;
  }

  /** The tab of the page you are on brings you back to its top. */
  function openTab(e: MouseEvent, path: string) {
    if (path !== $page.url.pathname) return;
    e.preventDefault();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function closeDrawer() {
    isDrawerOpen = false;
  }
</script>

<!-- Bottom bar (visible only on < md): symbols, and only the open page shows its name -->
<nav
  class="md:hidden fixed inset-x-0 bottom-0 safe-bottom-bar bottom-bar z-40 flex items-center justify-around select-none"
  aria-label="Primary navigation"
>
  {#each mobileTabs as item (item.path)}
    {@const active = isPathActive(item.path, $page.url.pathname)}
    <a
      href={item.path}
      on:click={(e) => openTab(e, item.path)}
      aria-current={active ? 'page' : undefined}
      aria-label={item.label}
      class="bar-item"
    >
      <span class="nav-pill {active ? 'nav-pill-on' : ''}">
        <Icon name={item.icon} className="w-[22px] h-[22px] shrink-0" />
        {#if active}<span>{item.label}</span>{/if}
      </span>
    </a>
  {/each}

  <!-- "More" menu toggle -->
  <button
    type="button"
    on:click={toggleDrawer}
    class="bar-item"
    aria-label="More"
    aria-expanded={isDrawerOpen}
  >
    <span class="nav-pill {isMoreActive || isDrawerOpen ? 'nav-pill-on' : ''}">
      <Icon name={isDrawerOpen ? 'x' : 'menu'} className="w-[22px] h-[22px] shrink-0" />
      {#if isMoreActive || isDrawerOpen}<span>More</span>{/if}
    </span>
  </button>
</nav>

<!-- Mobile "More" drawer -->
{#if isDrawerOpen}
  <Sheet title="More" bare on:close={closeDrawer}>
    <div class="space-y-3">
      {#each [moreSections, TRACKING_NAV_ITEMS].filter((items) => items.length > 0) as items, i}
        <div class="grid grid-cols-3 gap-2 {i > 0 ? 'pt-3 border-t border-white/[0.08]' : ''}">
          {#each items as item (item.path)}
            {@const active = isPathActive(item.path, $page.url.pathname)}
            <a
              href={item.path}
              aria-current={active ? 'page' : undefined}
              class="more-tile {active ? 'more-tile-on' : ''}"
            >
              <Icon name={item.icon} className="w-[22px] h-[22px]" />
              <span>{item.label}</span>
            </a>
          {/each}
        </div>
      {/each}
    </div>
  </Sheet>
{/if}
