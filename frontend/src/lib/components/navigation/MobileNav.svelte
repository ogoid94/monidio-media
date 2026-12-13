<script lang="ts">
  import { onDestroy } from 'svelte';
  import { page } from '$app/stores';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import {
    PRIMARY_NAV_ITEMS,
    ADMIN_NAV_ITEM,
    FOOTER_NAV_ITEMS,
    isPathActive,
    filterNavByAccess
  } from './NavLinks';
  import Icon from './Icons.svelte';

  let isDrawerOpen = false;

  const mobileTabs = PRIMARY_NAV_ITEMS.filter((i) => i.mobilePrimary);
  $: secondaryTabs = filterNavByAccess(
    PRIMARY_NAV_ITEMS.filter((i) => !i.mobilePrimary),
    $isAdmin
  );
  $: adminItems = filterNavByAccess([ADMIN_NAV_ITEM], $isAdmin);
  $: footerItems = filterNavByAccess(FOOTER_NAV_ITEMS, $isAdmin);
  $: isMoreActive =
    [...secondaryTabs, ...adminItems, ...footerItems].some((item) =>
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

<!-- Floating mobile navigation bar (visible only on < md) -->
<nav
  class="md:hidden fixed safe-bottom-dock left-3 right-3 h-16 glass-dock !rounded-[22px] z-40 flex items-center justify-around px-2 select-none"
  aria-label="Primary navigation"
>
  {#each mobileTabs as item (item.path)}
    {@const active = isPathActive(item.path, $page.url.pathname)}
    <a
      href={item.path}
      on:click={closeDrawer}
      aria-current={active ? 'page' : undefined}
      class="relative flex flex-col items-center justify-center flex-1 h-12 mx-0.5 rounded-[14px] touch-manipulation transition-colors {active
        ? 'bg-gradient-to-br from-indigo-500/25 to-purple-500/15 text-white'
        : 'text-slate-400 hover:text-slate-200'}"
    >
      <Icon name={item.icon} className="w-5 h-5 mb-0.5 {active ? 'text-indigo-300' : 'text-slate-400'}" />
      <span class="text-[10px] font-medium leading-tight">{item.label}</span>
      {#if active}
        <span class="absolute bottom-0.5 w-4 h-0.5 rounded-full bg-indigo-400 shadow-[0_0_8px_#818cf8]" aria-hidden="true"></span>
      {/if}
    </a>
  {/each}

  <!-- "More" menu toggle -->
  <button
    type="button"
    on:click={toggleDrawer}
    class="relative flex flex-col items-center justify-center flex-1 h-12 mx-0.5 rounded-[14px] touch-manipulation transition-colors {isDrawerOpen
      ? 'bg-white/[0.08] text-white'
      : isMoreActive
        ? 'bg-gradient-to-br from-indigo-500/25 to-purple-500/15 text-white'
        : 'text-slate-400 hover:text-slate-200'}"
    aria-label="Toggle navigation drawer"
    aria-expanded={isDrawerOpen}
  >
    <Icon
      name={isDrawerOpen ? 'x' : 'menu'}
      className="w-5 h-5 mb-0.5 {isMoreActive && !isDrawerOpen ? 'text-indigo-300' : ''}"
    />
    <span class="text-[10px] font-medium leading-tight">More</span>
    {#if isMoreActive && !isDrawerOpen}
      <span class="absolute bottom-0.5 w-4 h-0.5 rounded-full bg-indigo-400 shadow-[0_0_8px_#818cf8]" aria-hidden="true"></span>
    {/if}
  </button>
</nav>

<!-- Mobile "More" drawer -->
{#if isDrawerOpen}
  <div class="md:hidden fixed inset-0 z-50 flex flex-col justify-end">
    <!-- Backdrop -->
    <div
      class="absolute inset-0 bg-black/60 backdrop-blur-sm transition-opacity"
      on:click={closeDrawer}
      on:keydown={(e) => e.key === 'Escape' && closeDrawer()}
      role="button"
      tabindex="-1"
      aria-label="Close drawer backdrop"
    ></div>

    <!-- Drawer sheet -->
    <div
      class="relative glass-popover !rounded-t-[24px] !rounded-b-none max-h-[82vh] overflow-y-auto p-4 space-y-4 z-10 safe-pb-drawer"
      role="dialog"
      aria-modal="true"
      aria-label="All sections"
    >
      <div class="mx-auto w-10 h-1 rounded-full bg-white/20" aria-hidden="true"></div>

      <!-- Header -->
      <div class="flex items-center justify-between pb-3 border-b border-white/[0.08]">
        <div class="flex items-center gap-2.5">
          <img src="/logo-mark.png" alt="" class="w-8 h-8 object-contain shrink-0" />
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
            class="flex items-center gap-2.5 h-11 px-3 rounded-[12px] text-xs font-medium border transition-colors {active
              ? 'bg-gradient-to-br from-indigo-500/25 to-purple-500/15 border-indigo-400/35 text-white'
              : 'bg-white/[0.03] border-white/[0.07] text-slate-300 hover:bg-white/[0.07]'}"
          >
            <Icon name={item.icon} className="w-4 h-4 {active ? 'text-indigo-300' : 'text-slate-400'}" />
            <span>{item.label}</span>
          </a>
        {/each}

        {#each adminItems as item (item.path)}
          {@const active = isPathActive(item.path, $page.url.pathname)}
          <a
            href={item.path}
            on:click={closeDrawer}
            aria-current={active ? 'page' : undefined}
            class="flex items-center gap-2.5 h-11 px-3 rounded-[12px] text-xs font-medium border transition-colors {active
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
        {#each footerItems as item (item.path)}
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
          class="w-full h-10 flex items-center justify-center gap-2 text-xs font-semibold text-rose-300 bg-rose-500/10 hover:bg-rose-500/20 border border-rose-400/25 rounded-[10px] transition-colors"
        >
          <Icon name="logout" className="w-4 h-4" />
          <span class="truncate">Sign out ({$currentUser?.email ?? 'Cloudflare Access'})</span>
        </a>
      </div>
    </div>
  </div>
{/if}
