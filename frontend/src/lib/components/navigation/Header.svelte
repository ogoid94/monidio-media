<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import { resolvedTheme, toggleTheme } from '$lib/stores/theme';
  import { featuredOnTop } from '$lib/stores/ui';
  import { visibleKinds } from '$lib/stores/preferences';
  import { loadOwnPages, loadWaiting, waitingCount, waitingText } from '$lib/stores/waiting';
  import { isPhone } from '$lib/utils/overlay';
  import { TRACKING_NAV_ITEMS, isPathActive } from './NavLinks';
  import Icon from './Icons.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import SpotlightSearch from './SpotlightSearch.svelte';

  const HIDE_THRESHOLD = 56;
  const SCROLL_DELTA = 10;

  let mobileSearchOpen = false;
  let profileMenuOpen = false;
  let headerHidden = false;
  let atTop = true;
  let lastScrollY = 0;
  let lastPathname = '';

  function handleScroll() {
    if (typeof window === 'undefined') return;
    atTop = window.scrollY < 24;
    if (mobileSearchOpen) {
      headerHidden = false;
      return;
    }
    const currentY = Math.max(0, window.scrollY);
    if (currentY <= HIDE_THRESHOLD) {
      headerHidden = false;
      lastScrollY = currentY;
      return;
    }
    if (currentY - lastScrollY > SCROLL_DELTA) {
      headerHidden = true;
      profileMenuOpen = false;
      lastScrollY = currentY;
    } else if (lastScrollY - currentY > SCROLL_DELTA) {
      headerHidden = false;
      lastScrollY = currentY;
    }
  }

  onMount(() => {
    lastScrollY = Math.max(0, window.scrollY);
    atTop = window.scrollY < 24;
    window.addEventListener('scroll', handleScroll, { passive: true });
    return () => {
      window.removeEventListener('scroll', handleScroll);
    };
  });

  $: if ($page.url.pathname !== lastPathname) {
    lastPathname = $page.url.pathname;
    headerHidden = false;
    profileMenuOpen = false;
    lastScrollY = 0;
  }

  $: if (mobileSearchOpen) {
    headerHidden = false;
  }

  // Bars that stick below the header follow it (`.below-header` in app.css)
  $: if (typeof document !== 'undefined') {
    document.documentElement.classList.toggle('header-hidden', headerHidden && !mobileSearchOpen);
  }

  $: seeThrough = $featuredOnTop && atTop;
  $: userLabel = $currentUser?.display_name || $currentUser?.email || 'Account';
  $: userInitial = userLabel.trim().charAt(0).toUpperCase() || 'U';

  // On phones the links take the menu's step in the history back first, which closes it
  function closeOnComputer() {
    if (!$isPhone) profileMenuOpen = false;
  }

  // Phones have the user's own pages under "More". Counted again when a section is hidden or shown.
  $: if ($currentUser && !$isPhone && $visibleKinds) void loadWaiting();

  function toggleMenu() {
    profileMenuOpen = !profileMenuOpen;
    if (profileMenuOpen && !$isPhone) void loadOwnPages();
  }

  function handleLogout() {
    profileMenuOpen = false;
    authStore.logoutLocal();
  }
</script>

<header
  class="w-full sticky top-0 z-40 safe-top-header px-4 md:px-8 flex items-center justify-between gap-3 md:gap-6 border-b select-none motion-safe:transition duration-200 ease-out {seeThrough
    ? 'bg-white dark:bg-[#120e0f] md:bg-white/85 md:dark:bg-[#120e0f]/80 md:backdrop-blur-xl border-slate-900/[0.08] dark:border-white/[0.06] md:!bg-transparent md:!backdrop-blur-none md:!border-transparent'
    : 'bg-white dark:bg-[#120e0f] md:bg-white/85 md:dark:bg-[#120e0f]/80 md:backdrop-blur-xl border-slate-900/[0.08] dark:border-white/[0.06]'} {headerHidden &&
  !mobileSearchOpen
    ? '-translate-y-full md:translate-y-0'
    : ''}"
>
  <!-- On computers the logo is in the side panel -->
  <div class="md:hidden flex items-center shrink-0">
    <a
      href="/"
      class="group inline-flex items-center gap-2.5 min-w-0 outline-none focus-visible:ring-2 focus-visible:ring-accent-400/50 squircle "
      aria-label="Monidio Media home"
      title="Monidio Media"
    >
      <img
        src="/logo-mark.png?v=2"
        alt=""
        class="w-9 h-9 object-contain shrink-0 transition-transform duration-150 group-hover:scale-105"
      />
    </a>
  </div>

  <!-- Title and tabs of the page on computers (PageTop.svelte) -->
  <div id="header-slot" class="hidden md:flex items-center gap-4 flex-1 min-w-0"></div>

  <button
    type="button"
    on:click={() => (mobileSearchOpen = true)}
    class="search-field sm:hidden"
  >
    <Icon name="search" className="w-4 h-4 shrink-0" />
    Search titles and people
  </button>

  <SpotlightSearch bind:mobileOpen={mobileSearchOpen} on:close={() => (mobileSearchOpen = false)} />

  <div class="flex items-center justify-end gap-2.5 shrink-0">
    <div class="relative">
      <button
        type="button"
        on:click={toggleMenu}
        aria-haspopup="menu"
        aria-expanded={profileMenuOpen}
        aria-label={$waitingCount && !$isPhone ? `Account menu, ${$waitingCount} waiting` : 'Account menu'}
        title={userLabel}
        class="account-button"
      >
        {userInitial}
        {#if $waitingCount > 0}<span class="account-count" aria-hidden="true">{$waitingCount}</span>{/if}
      </button>

      {#if profileMenuOpen}
        <Sheet
          title="Account menu"
          role="menu"
          width={$isPhone ? 240 : 360}
          align="right"
          bare
          on:close={() => (profileMenuOpen = false)}
        >
          {#if $currentUser?.email}
            <div class="px-2.5 py-1.5 border-b border-white/[0.08] mb-1">
              <p class="text-[11px] font-medium text-slate-400 truncate">{$currentUser.email}</p>
            </div>
          {/if}

          {#if !$isPhone}
            <div class="grid grid-cols-2 gap-2 p-1 pb-2 mb-1 border-b border-white/[0.08]">
              {#each TRACKING_NAV_ITEMS as item (item.path)}
                {@const active = isPathActive(item.path, $page.url.pathname)}
                <a
                  href={item.path}
                  role="menuitem"
                  aria-current={active ? 'page' : undefined}
                  on:click={closeOnComputer}
                  class="own-page {active ? 'own-page-on' : ''}"
                >
                  <Icon name={item.icon} className="w-[18px] h-[18px] text-accent-400" />
                  <span class="mt-1.5 block text-sm font-semibold text-white">{item.label}</span>
                  <span class="block h-[1.125rem] text-xs text-slate-400 truncate">
                    {$waitingText[item.path]}
                  </span>
                </a>
              {/each}
            </div>
          {/if}

          <button
            type="button"
            role="menuitemcheckbox"
            aria-checked={$resolvedTheme === 'dark'}
            aria-label="Dark mode"
            on:click={toggleTheme}
            class="menu-row w-full text-slate-200"
          >
            <Icon
              name={$resolvedTheme === 'dark' ? 'moon' : 'sun'}
              className="w-4 h-4 text-slate-400 shrink-0"
            />
            <span>{$resolvedTheme === 'dark' ? 'Dark' : 'Light'}</span>
            <span class="theme-switch" aria-hidden="true">
              <span class={$resolvedTheme === 'dark' ? 'on' : ''}><Icon name="moon" className="w-3.5 h-3.5" /></span>
              <span class={$resolvedTheme === 'light' ? 'on' : ''}><Icon name="sun" className="w-3.5 h-3.5" /></span>
            </span>
          </button>

          <a
            href="/settings"
            role="menuitem"
            on:click={closeOnComputer}
            class="menu-row text-slate-200"
          >
            <Icon name="settings" className="w-4 h-4 text-slate-400 shrink-0" />
            <span>Settings</span>
          </a>

          {#if $isAdmin}
            <a
              href="/admin"
              role="menuitem"
              on:click={closeOnComputer}
              class="menu-row text-amber-300"
            >
              <Icon name="admin" className="w-4 h-4 shrink-0" />
              <span>Admin</span>
            </a>
          {/if}

          <a
            href="/about"
            role="menuitem"
            on:click={closeOnComputer}
            class="menu-row text-slate-200"
          >
            <Icon name="about" className="w-4 h-4 text-slate-400 shrink-0" />
            <span>About{' '}<span class="max-md:hidden">&amp; Shortcuts</span></span>
          </a>

          <div class="pt-1 mt-1 border-t border-white/[0.08]">
            <a
              href={$currentUser?.logout_url ?? '/cdn-cgi/access/logout'}
              rel="external"
              role="menuitem"
              on:click={handleLogout}
              class="menu-row text-rose-400"
            >
              <Icon name="logout" className="w-4 h-4 shrink-0" />
              <span>Sign out</span>
            </a>
          </div>
        </Sheet>
      {/if}
    </div>
  </div>
</header>
