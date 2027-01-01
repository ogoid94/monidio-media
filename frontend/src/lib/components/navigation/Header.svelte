<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import { resolvedTheme, toggleTheme } from '$lib/stores/theme';
  import { featuredOnTop } from '$lib/stores/ui';
  import Icon from './Icons.svelte';
  import SpotlightSearch from './SpotlightSearch.svelte';

  const HIDE_THRESHOLD = 56;
  const SCROLL_DELTA = 10;

  let mobileSearchOpen = false;
  let profileMenuOpen = false;
  let profileMenuEl: HTMLElement | null = null;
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

  function handleWindowPointerDown(e: PointerEvent) {
    if (profileMenuOpen && profileMenuEl && !profileMenuEl.contains(e.target as Node)) {
      profileMenuOpen = false;
    }
  }

  function handleWindowKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && profileMenuOpen) {
      profileMenuOpen = false;
    }
  }

  function handleLogout() {
    profileMenuOpen = false;
    authStore.logoutLocal();
  }
</script>

<svelte:window on:pointerdown={handleWindowPointerDown} on:keydown={handleWindowKeydown} />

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
    <div bind:this={profileMenuEl} class="relative">
      <button
        type="button"
        on:click={() => (profileMenuOpen = !profileMenuOpen)}
        aria-haspopup="menu"
        aria-expanded={profileMenuOpen}
        aria-label="Account menu"
        title={userLabel}
        class="account-button"
      >
        {userInitial}
      </button>

      {#if profileMenuOpen}
        <div
          class="glass-popover absolute right-0 top-full mt-2 w-60 p-1.5 z-50 space-y-0.5"
          role="menu"
          aria-label="Account menu"
        >
          {#if $currentUser?.email}
            <div class="px-2.5 py-1.5 border-b border-white/[0.08] mb-1">
              <p class="text-[11px] font-medium text-slate-400 truncate">{$currentUser.email}</p>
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
            on:click={() => (profileMenuOpen = false)}
            class="menu-row text-slate-200"
          >
            <Icon name="settings" className="w-4 h-4 text-slate-400 shrink-0" />
            <span>Settings</span>
          </a>

          {#if $isAdmin}
            <a
              href="/admin"
              role="menuitem"
              on:click={() => (profileMenuOpen = false)}
              class="menu-row text-amber-300"
            >
              <Icon name="admin" className="w-4 h-4 shrink-0" />
              <span>Admin</span>
            </a>
          {/if}

          <a
            href="/about"
            role="menuitem"
            on:click={() => (profileMenuOpen = false)}
            class="menu-row text-slate-200"
          >
            <Icon name="about" className="w-4 h-4 text-slate-400 shrink-0" />
            <span>About<span class="max-md:hidden"> &amp; Shortcuts</span></span>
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
        </div>
      {/if}
    </div>
  </div>
</header>
