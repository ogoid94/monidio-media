<script lang="ts">
  import { page } from '$app/stores';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import { visibleKinds } from '$lib/stores/preferences';
  import {
    ADMIN_NAV_ITEM,
    FOOTER_NAV_ITEMS,
    TRACKING_NAV_ITEMS,
    catalogNavItems,
    isPathActive
  } from './NavLinks';
  import Icon from './Icons.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';

  let isDrawerOpen = false;

  // Home and three sections fit in the bar; the other sections go under "More"
  const BAR_ITEMS = 4;
  $: catalogItems = catalogNavItems($visibleKinds);
  $: mobileTabs = catalogItems.slice(0, BAR_ITEMS);
  $: secondaryTabs = [...catalogItems.slice(BAR_ITEMS), ...TRACKING_NAV_ITEMS];
  $: adminItems = $isAdmin ? [ADMIN_NAV_ITEM] : [];
  $: isMoreActive =
    [...secondaryTabs, ...adminItems, ...FOOTER_NAV_ITEMS].some((item) =>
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

  function handleLogout() {
    authStore.logoutLocal();
  }
</script>

<!-- Bottom bar (visible only on < md) -->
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
      class="relative flex flex-col items-center justify-center flex-1 h-12 rounded-[6px] touch-manipulation transition-colors {active
        ? 'text-accent-400'
        : 'text-slate-400 hover:text-slate-200'}"
    >
      <span class="nav-pill {active ? 'bg-accent-500/20' : ''}">
        <Icon name={item.icon} className="w-5 h-5" />
      </span>
      <span class="text-[12.5px] font-semibold leading-tight whitespace-nowrap">{item.label}</span>
    </a>
  {/each}

  <!-- "More" menu toggle -->
  <button
    type="button"
    on:click={toggleDrawer}
    class="relative flex flex-col items-center justify-center flex-1 h-12 rounded-[6px] touch-manipulation transition-colors {isDrawerOpen
      ? 'text-white'
      : isMoreActive
        ? 'text-accent-400'
        : 'text-slate-400 hover:text-slate-200'}"
    aria-label="Toggle navigation drawer"
    aria-expanded={isDrawerOpen}
  >
    <span class="nav-pill {isMoreActive && !isDrawerOpen ? 'bg-accent-500/20' : ''}">
      <Icon name={isDrawerOpen ? 'x' : 'menu'} className="w-5 h-5" />
    </span>
    <span class="text-[12.5px] font-semibold leading-tight whitespace-nowrap">More</span>
  </button>
</nav>

<!-- Mobile "More" drawer -->
{#if isDrawerOpen}
  <Sheet title="All sections" on:close={closeDrawer}>
    <div slot="header" class="flex items-center gap-2.5">
      <img src="/logo-mark.png?v=2" alt="" class="w-8 h-8 object-contain shrink-0" />
      <span class="font-bold text-sm text-slate-100">Monidio Media</span>
    </div>
    <div class="space-y-4">
      <!-- Secondary navigation grid -->
      <div class="grid grid-cols-2 gap-2">
        {#each secondaryTabs as item (item.path)}
          {@const active = isPathActive(item.path, $page.url.pathname)}
          <a
            href={item.path}
            aria-current={active ? 'page' : undefined}
            class="flex items-center gap-2.5 h-11 px-3 rounded-[6px] text-sm font-medium border transition-colors {active
              ? 'bg-accent-500/15 border-accent-400/30 text-white'
              : 'bg-white/[0.03] border-white/[0.07] text-slate-300 hover:bg-white/[0.07]'}"
          >
            <Icon name={item.icon} className="w-4 h-4 {active ? 'text-accent-300' : 'text-slate-400'}" />
            <span>{item.label}</span>
          </a>
        {/each}

        {#each adminItems as item (item.path)}
          {@const active = isPathActive(item.path, $page.url.pathname)}
          <a
            href={item.path}
            aria-current={active ? 'page' : undefined}
            class="flex items-center gap-2.5 h-11 px-3 rounded-[6px] text-sm font-medium border transition-colors {active
              ? 'bg-gradient-to-br from-amber-500/20 to-orange-500/10 border-amber-400/35 text-amber-100'
              : 'bg-amber-500/[0.05] border-amber-400/15 text-amber-200/90 hover:bg-amber-500/10'}"
          >
            <Icon name={item.icon} className="w-4 h-4 text-amber-400" />
            <span>{item.label}</span>
          </a>
        {/each}
      </div>

      <!-- Footer links -->
      <div class="pt-3 flex gap-2 border-t border-white/[0.08]">
        {#each FOOTER_NAV_ITEMS as item (item.path)}
          <a href={item.path} class="glass-control flex-1">
            <Icon name={item.icon} className="w-4 h-4 text-slate-400" />
            {item.label}
          </a>
        {/each}
      </div>

      <!-- Cloudflare Access logout -->
      <div class="pt-3 border-t border-white/[0.08]">
        <a
          href={$currentUser?.logout_url ?? '/cdn-cgi/access/logout'}
          rel="external"
          on:click={handleLogout}
          class="w-full h-10 flex items-center justify-center gap-2 text-xs font-semibold text-rose-300 bg-rose-500/10 hover:bg-rose-500/20 border border-rose-400/25 rounded-[6px] transition-colors"
        >
          <Icon name="logout" className="w-4 h-4" />
          <span class="truncate">Sign out ({$currentUser?.email ?? 'Cloudflare Access'})</span>
        </a>
      </div>
    </div>
  </Sheet>
{/if}
