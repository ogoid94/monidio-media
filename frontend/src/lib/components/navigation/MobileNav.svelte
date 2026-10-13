<script lang="ts">
  import { page } from '$app/stores';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import { PRIMARY_NAV_ITEMS, ADMIN_NAV_ITEM, FOOTER_NAV_ITEMS } from './NavLinks';
  import Icon from './Icons.svelte';

  let isDrawerOpen = false;

  const mobileTabs = PRIMARY_NAV_ITEMS.filter((i) => i.mobilePrimary);
  const secondaryTabs = PRIMARY_NAV_ITEMS.filter((i) => !i.mobilePrimary);

  function isPathActive(path: string, currentPath: string): boolean {
    if (path === '/') return currentPath === '/';
    return currentPath === path || currentPath.startsWith(path + '/');
  }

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

<!-- Mobile Bottom Navigation Bar (Visible only on < md) -->
<nav class="md:hidden fixed bottom-0 left-0 right-0 h-16 bg-neutral-900 border-t border-neutral-800 z-40 flex items-center justify-around px-2 select-none">
  {#each mobileTabs as item}
    {@const active = isPathActive(item.path, $page.url.pathname)}
    <a
      href={item.path}
      on:click={closeDrawer}
      class="flex flex-col items-center justify-center flex-1 h-full py-1 text-xs transition-colors {active
        ? 'text-indigo-400 font-semibold'
        : 'text-neutral-400 hover:text-neutral-200'}"
    >
      <Icon name={item.icon} className="w-5 h-5 mb-0.5 {active ? 'text-indigo-400' : 'text-neutral-400'}" />
      <span class="text-[10px] leading-tight">{item.label}</span>
    </a>
  {/each}

  <!-- "More" Menu Toggle -->
  <button
    type="button"
    on:click={toggleDrawer}
    class="flex flex-col items-center justify-center flex-1 h-full py-1 text-xs transition-colors {isDrawerOpen
      ? 'text-indigo-400 font-semibold'
      : 'text-neutral-400 hover:text-neutral-200'}"
    aria-label="Toggle navigation drawer"
  >
    <Icon name={isDrawerOpen ? 'x' : 'menu'} className="w-5 h-5 mb-0.5" />
    <span class="text-[10px] leading-tight">More</span>
  </button>
</nav>

<!-- Mobile "More" Drawer Slide-Over Modal -->
{#if isDrawerOpen}
  <div class="md:hidden fixed inset-0 z-50 flex flex-col justify-end">
    <!-- Backdrop -->
    <div
      class="absolute inset-0 bg-black/60 backdrop-blur-xs transition-opacity"
      on:click={closeDrawer}
      on:keydown={(e) => e.key === 'Escape' && closeDrawer()}
      role="button"
      tabindex="-1"
      aria-label="Close drawer backdrop"
    ></div>

    <!-- Drawer Sheet -->
    <div class="relative bg-neutral-900 border-t border-neutral-800 rounded-t-2xl max-h-[80vh] overflow-y-auto p-4 space-y-4 shadow-2xl z-10 pb-20">
      <!-- Header -->
      <div class="flex items-center justify-between border-b border-neutral-800 pb-3">
        <div class="flex items-center gap-2">
          <div class="w-6 h-6 rounded bg-indigo-600 flex items-center justify-center text-white">
            <Icon name="anime" className="w-4 h-4" />
          </div>
          <span class="font-bold text-sm text-neutral-100">All Sections</span>
        </div>
        <button
          type="button"
          on:click={closeDrawer}
          class="p-1 rounded-md text-neutral-400 hover:text-neutral-200 hover:bg-neutral-800"
          aria-label="Close drawer"
        >
          <Icon name="x" className="w-5 h-5" />
        </button>
      </div>

      <!-- Secondary Navigation Grid -->
      <div class="grid grid-cols-2 gap-2">
        {#each secondaryTabs as item}
          {@const active = isPathActive(item.path, $page.url.pathname)}
          <a
            href={item.path}
            on:click={closeDrawer}
            class="flex items-center gap-2.5 p-2.5 rounded-lg text-xs {active
              ? 'bg-neutral-800 text-white font-medium border border-indigo-500/30'
              : 'bg-neutral-950/60 text-neutral-300 hover:bg-neutral-800'}"
          >
            <Icon name={item.icon} className="w-4 h-4 {active ? 'text-indigo-400' : 'text-neutral-400'}" />
            <span>{item.label}</span>
          </a>
        {/each}

        <!-- Admin Tab (if admin) -->
        {#if $isAdmin}
          {@const active = isPathActive(ADMIN_NAV_ITEM.path, $page.url.pathname)}
          <a
            href={ADMIN_NAV_ITEM.path}
            on:click={closeDrawer}
            class="flex items-center gap-2.5 p-2.5 rounded-lg text-xs {active
              ? 'bg-neutral-800 text-amber-300 font-medium border border-amber-500/40'
              : 'bg-neutral-950/60 text-neutral-300 hover:bg-neutral-800'}"
          >
            <Icon name={ADMIN_NAV_ITEM.icon} className="w-4 h-4 text-amber-400" />
            <span>Admin</span>
            <span class="ml-auto text-[9px] px-1 py-0.2 rounded bg-amber-500/20 text-amber-400">Admin</span>
          </a>
        {/if}
      </div>

      <!-- Footer Links -->
      <div class="border-t border-neutral-800 pt-3 flex gap-2">
        {#each FOOTER_NAV_ITEMS as item}
          <a
            href={item.path}
            on:click={closeDrawer}
            class="flex-1 text-center py-2 text-xs rounded-lg bg-neutral-950/50 text-neutral-400 hover:text-neutral-200"
          >
            {item.label}
          </a>
        {/each}
      </div>

      <!-- Cloudflare Logout in Drawer -->
      <div class="border-t border-neutral-800 pt-3">
        <a
          href={$currentUser?.logout_url ?? '/cdn-cgi/access/logout'}
          rel="external"
          on:click={handleLogout}
          class="w-full flex items-center justify-center gap-2 py-2 text-xs font-medium text-rose-400 bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/20 rounded-lg transition-colors"
        >
          <Icon name="logout" className="w-4 h-4" />
          <span>Sign out ({$currentUser?.email ?? 'Cloudflare Access'})</span>
        </a>
      </div>
    </div>
  </div>
{/if}
