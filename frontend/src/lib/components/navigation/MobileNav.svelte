<script lang="ts">
  import { onDestroy } from 'svelte';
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
  import { swipeDown } from '$lib/utils/swipe';
  import { fade, fly } from 'svelte/transition';

  let isDrawerOpen = false;
  /** Length of the menu's movement, in ms; none for people who turned movement off. */
  const slide =
    typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches
      ? 0
      : 200;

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

  $: if (typeof document !== 'undefined') {
    document.body.style.overflow = isDrawerOpen ? 'hidden' : '';
  }

  onDestroy(() => {
    if (typeof document !== 'undefined') {
      document.body.style.overflow = '';
    }
  });

  function toggleDrawer() {
    isDrawerOpen = !isDrawerOpen;
  }

  function closeDrawer() {
    isDrawerOpen = false;
  }

  function handleLogout() {
    authStore.logoutLocal();
  }
</script>

<svelte:window on:keydown={(e) => isDrawerOpen && e.key === 'Escape' && closeDrawer()} />

<!-- Bottom bar (visible only on < md) -->
<nav
  class="md:hidden fixed inset-x-0 bottom-0 safe-bottom-bar bottom-bar z-40 flex items-center justify-around select-none"
  aria-label="Primary navigation"
>
  {#each mobileTabs as item (item.path)}
    {@const active = isPathActive(item.path, $page.url.pathname)}
    <a
      href={item.path}
      on:click={closeDrawer}
      aria-current={active ? 'page' : undefined}
      class="relative flex flex-col items-center justify-center flex-1 h-12 mx-0.5 rounded-[6px] touch-manipulation transition-colors {active
        ? 'text-accent-400'
        : 'text-slate-400 hover:text-slate-200'}"
    >
      <Icon name={item.icon} className="w-5 h-5 mb-0.5 " />
      <span class="text-[11.5px] font-semibold leading-tight whitespace-nowrap">{item.label}</span>
    </a>
  {/each}

  <!-- "More" menu toggle -->
  <button
    type="button"
    on:click={toggleDrawer}
    class="relative flex flex-col items-center justify-center flex-1 h-12 mx-0.5 rounded-[6px] touch-manipulation transition-colors {isDrawerOpen
      ? 'text-white'
      : isMoreActive
        ? 'text-accent-400'
        : 'text-slate-400 hover:text-slate-200'}"
    aria-label="Toggle navigation drawer"
    aria-expanded={isDrawerOpen}
  >
    <Icon
      name={isDrawerOpen ? 'x' : 'menu'}
      className="w-5 h-5 mb-0.5"
    />
    <span class="text-[11.5px] font-semibold leading-tight whitespace-nowrap">More</span>
  </button>
</nav>

<!-- Mobile "More" drawer -->
{#if isDrawerOpen}
  <div class="md:hidden fixed inset-0 z-50 flex flex-col justify-end">
    <!-- Backdrop -->
    <div
      transition:fade={{ duration: slide }}
      class="absolute inset-0 bg-black/60"
      on:click={closeDrawer}
      on:keydown={(e) => e.key === 'Escape' && closeDrawer()}
      role="button"
      tabindex="-1"
      aria-label="Close drawer backdrop"
    ></div>

    <!-- Drawer sheet: the backdrop, the X, Escape or a swipe down close it -->
    <div
      use:swipeDown={closeDrawer}
      transition:fly={{ y: 400, duration: slide }}
      class="relative glass-popover !rounded-t-[12px] !rounded-b-none max-h-[82vh] overflow-y-auto overscroll-contain p-4 space-y-4 z-10 safe-pb-drawer"
      role="dialog"
      aria-modal="true"
      aria-label="All sections"
    >
      <div class="mx-auto w-10 h-1 rounded-full bg-slate-500/60" aria-hidden="true"></div>

      <!-- Header -->
      <div class="flex items-center justify-between pb-3 border-b border-white/[0.08]">
        <div class="flex items-center gap-2.5">
          <img src="/logo-mark.png?v=2" alt="" class="w-8 h-8 object-contain shrink-0" />
          <span class="font-bold text-sm text-slate-100">Monidio Media</span>
        </div>
        <button
          type="button"
          on:click={closeDrawer}
          class="glass-control !h-8 !w-8 !px-0"
          aria-label="Close drawer"
        >
          <Icon name="x" className="w-4 h-4" />
        </button>
      </div>

      <!-- Secondary navigation grid -->
      <div class="grid grid-cols-2 gap-2">
        {#each secondaryTabs as item (item.path)}
          {@const active = isPathActive(item.path, $page.url.pathname)}
          <a
            href={item.path}
            on:click={closeDrawer}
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
            on:click={closeDrawer}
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
          <a href={item.path} on:click={closeDrawer} class="glass-control flex-1">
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
  </div>
{/if}
