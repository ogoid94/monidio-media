<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { currentUser, isAdmin, authStore } from '$lib/stores/auth';
  import { resolvedTheme, cycleTheme } from '$lib/stores/theme';
  import Icon from './Icons.svelte';
  import SpotlightSearch from './SpotlightSearch.svelte';

  const HIDE_THRESHOLD = 56;
  const SCROLL_DELTA = 10;

  let mobileSearchOpen = false;
  let profileMenuOpen = false;
  let profileMenuEl: HTMLElement | null = null;
  let headerHidden = false;
  let lastScrollY = 0;
  let lastPathname = '';

  function handleScroll() {
    if (typeof window === 'undefined') return;
    if (window.innerWidth >= 768 || mobileSearchOpen) {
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
      lastScrollY = currentY;
    } else if (lastScrollY - currentY > SCROLL_DELTA) {
      headerHidden = false;
      lastScrollY = currentY;
    }
  }

  onMount(() => {
    lastScrollY = Math.max(0, window.scrollY);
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
  class="w-full sticky top-0 z-40 safe-top-header px-4 md:px-6 flex items-center justify-between gap-4 bg-white/85 dark:bg-[#06070b]/80 backdrop-blur-xl border-b border-slate-900/[0.08] dark:border-white/[0.06] select-none motion-safe:transition-transform duration-200 ease-out {headerHidden &&
  !mobileSearchOpen
    ? '-translate-y-full md:translate-y-0'
    : ''}"
>
  <div class="flex items-center min-w-0 shrink sm:flex-1">
    <a
      href="/"
      class="group inline-flex items-center gap-2.5 min-w-0 outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50 rounded-[10px] pr-1"
      aria-label="Monidio Media home"
      title="Monidio Media"
    >
      <img
        src="/logo-mark.png"
        alt=""
        class="w-9 h-9 object-contain shrink-0 transition-transform duration-150 group-hover:scale-105"
      />
      <span class="text-base sm:text-lg font-bold tracking-tight text-white truncate">
        Monidio Media
      </span>
    </a>
  </div>

  <SpotlightSearch bind:mobileOpen={mobileSearchOpen} on:close={() => (mobileSearchOpen = false)} />

  <div class="flex items-center justify-end gap-2.5 shrink-0 sm:flex-1">
    <button
      type="button"
      on:click={() => (mobileSearchOpen = true)}
      class="sm:hidden glass-control !w-9 !px-0"
      aria-label="Open search"
    >
      <Icon name="search" className="w-4 h-4 text-indigo-400" />
    </button>

    <button
      type="button"
      on:click={cycleTheme}
      class="glass-control !w-9 !px-0"
      title={$resolvedTheme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
      aria-label={$resolvedTheme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
    >
      <Icon name={$resolvedTheme === 'dark' ? 'sun' : 'moon'} className="w-4 h-4" />
    </button>

    <div bind:this={profileMenuEl} class="relative hidden md:inline-block">
      <button
        type="button"
        on:click={() => (profileMenuOpen = !profileMenuOpen)}
        aria-haspopup="menu"
        aria-expanded={profileMenuOpen}
        aria-label="Account menu"
        class="glass-control max-w-[210px] !pl-2 !pr-2.5"
      >
        <span class="w-5 h-5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-400/30 text-[10px] font-bold inline-flex items-center justify-center shrink-0">
          {userInitial}
        </span>
        <span class="truncate">{userLabel}</span>
        <Icon
          name="chevron-down"
          className="w-3.5 h-3.5 text-slate-400 shrink-0 transition-transform duration-150 {profileMenuOpen ? 'rotate-180' : ''}"
        />
      </button>

      {#if profileMenuOpen}
        <div
          class="glass-popover absolute right-0 top-full mt-2 w-56 p-1.5 z-50 space-y-0.5"
          role="menu"
          aria-label="Account menu"
        >
          {#if $currentUser?.email}
            <div class="px-2.5 py-1.5 border-b border-white/[0.08] mb-1">
              <p class="text-[11px] font-medium text-slate-400 truncate">{$currentUser.email}</p>
            </div>
          {/if}

          {#if $isAdmin}
            <a
              href="/admin"
              role="menuitem"
              on:click={() => (profileMenuOpen = false)}
              class="flex items-center gap-2.5 px-2.5 py-2 rounded-[8px] text-xs font-medium text-amber-300 hover:bg-white/[0.06] transition-colors"
            >
              <Icon name="admin" className="w-4 h-4 shrink-0" />
              <span>Admin</span>
            </a>
          {/if}

          <a
            href="/settings"
            role="menuitem"
            on:click={() => (profileMenuOpen = false)}
            class="flex items-center gap-2.5 px-2.5 py-2 rounded-[8px] text-xs font-medium text-slate-200 hover:bg-white/[0.06] transition-colors"
          >
            <Icon name="settings" className="w-4 h-4 text-slate-400 shrink-0" />
            <span>Settings</span>
          </a>

          <a
            href="/about"
            role="menuitem"
            on:click={() => (profileMenuOpen = false)}
            class="flex items-center gap-2.5 px-2.5 py-2 rounded-[8px] text-xs font-medium text-slate-200 hover:bg-white/[0.06] transition-colors"
          >
            <Icon name="about" className="w-4 h-4 text-slate-400 shrink-0" />
            <span>About &amp; Shortcuts</span>
          </a>

          <div class="pt-1 mt-1 border-t border-white/[0.08]">
            <a
              href={$currentUser?.logout_url ?? '/cdn-cgi/access/logout'}
              rel="external"
              role="menuitem"
              on:click={handleLogout}
              class="flex items-center gap-2.5 px-2.5 py-2 rounded-[8px] text-xs font-medium text-rose-400 hover:bg-rose-500/15 transition-colors"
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
