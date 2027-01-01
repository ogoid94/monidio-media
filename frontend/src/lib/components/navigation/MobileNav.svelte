<script lang="ts">
  import { page } from '$app/stores';
  import { visibleKinds } from '$lib/stores/preferences';
  import { loadListCount, loadWaiting, waitingShort } from '$lib/stores/waiting';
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
    if (!isDrawerOpen) return;
    void loadWaiting();
    void loadListCount();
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
  <Sheet title="More" bare tall on:close={closeDrawer}>
    {#each [moreSections, TRACKING_NAV_ITEMS].filter((items) => items.length > 0) as items, i}
      <div class="more-group {i > 0 ? 'mt-4' : ''}" style="--rows: {items.length}">
        {#each items as item (item.path)}
          {@const active = isPathActive(item.path, $page.url.pathname)}
          <a
            href={item.path}
            aria-current={active ? 'page' : undefined}
            class="more-row {active ? 'more-row-on' : ''}"
          >
            <Icon name={item.icon} className="w-[22px] h-[22px] shrink-0" />
            <span class="flex-1">{item.label}</span>
            {#if $waitingShort[item.path]}
              <span class="text-sm {item.path === '/lists' ? 'text-slate-400' : 'text-accent-300'}">
                {$waitingShort[item.path]}
              </span>
            {/if}
          </a>
        {/each}
      </div>
    {/each}
  </Sheet>
{/if}
