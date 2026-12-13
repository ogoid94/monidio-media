<script lang="ts">
  import { onMount } from 'svelte';
  import { page } from '$app/stores';
  import { currentUser, authStore } from '$lib/stores/auth';
  import { resolvedTheme, cycleTheme } from '$lib/stores/theme';
  import Icon from './Icons.svelte';
  import SpotlightSearch from './SpotlightSearch.svelte';

  const HIDE_THRESHOLD = 56;
  const SCROLL_DELTA = 10;

  let mobileSearchOpen = false;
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
    lastScrollY = 0;
  }

  $: if (mobileSearchOpen) {
    headerHidden = false;
  }

  function handleLogout() {
    authStore.logoutLocal();
  }
</script>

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

    <a
      href="/settings"
      class="hidden lg:inline-flex glass-control max-w-[220px]"
      title="User settings"
    >
      <Icon name="user" className="w-3.5 h-3.5 text-slate-400" />
      <span class="truncate">{$currentUser?.display_name || $currentUser?.email || 'Authenticated'}</span>
    </a>

    <a
      href={$currentUser?.logout_url ?? '/cdn-cgi/access/logout'}
      rel="external"
      on:click={handleLogout}
      class="hidden md:inline-flex glass-control !w-9 !px-0 hover:!text-rose-300 hover:!border-rose-400/35"
      title="Sign out of Cloudflare Access"
      aria-label="Sign out"
    >
      <Icon name="logout" className="w-4 h-4" />
    </a>
  </div>
</header>
