<script lang="ts">
  import { onMount } from 'svelte';
  import { afterNavigate } from '$app/navigation';
  import { markInAppNavigation } from '$lib/stores/navigation';
  import { menuCollapsed } from '$lib/stores/preferences';
  import { authStore } from '$lib/stores/auth';
  import '$lib/stores/theme';
  import MobileNav from '$lib/components/navigation/MobileNav.svelte';
  import SidePanel from '$lib/components/navigation/SidePanel.svelte';
  import Header from '$lib/components/navigation/Header.svelte';
  import ToastHost from '$lib/components/ui/ToastHost.svelte';
  import '../app.css';

  afterNavigate(({ from, type }) => {
    // Filter changes on the same page don't count as somewhere to go back to
    if (from && type !== 'enter' && from.url.pathname !== window.location.pathname) {
      markInAppNavigation();
    }
  });

  onMount(() => {
    authStore.fetchMe();
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js').catch(() => {});
    }
  });
</script>

<div
  class="app-shell relative safe-x min-h-screen text-slate-900 dark:text-[#f7f3f3] flex flex-col antialiased"
  class:menu-collapsed={$menuCollapsed}
>
  <!-- Behind the phone's clock and battery icons (zero height elsewhere) -->
  <div class="fixed inset-x-0 top-0 z-50 safe-top-strip" aria-hidden="true"></div>

  <!-- Main menu on computers -->
  <SidePanel />

  <!-- Sticky header bar -->
  <Header />

  <div class="relative z-10 flex flex-col flex-1">
    <!-- Routed page content (bottom padding clears the bottom bar + safe area) -->
    <main class="flex-1 p-4 md:p-8 safe-pb-main md:pb-8 max-w-[1536px] w-full mx-auto">
      <slot />
    </main>
  </div>

  <!-- Bottom bar on phones -->
  <MobileNav />

  <!-- Global toast notifications -->
  <ToastHost />
</div>
