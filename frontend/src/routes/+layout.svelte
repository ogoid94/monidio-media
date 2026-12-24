<script lang="ts">
  import { onMount } from 'svelte';
  import { afterNavigate } from '$app/navigation';
  import { markInAppNavigation } from '$lib/stores/navigation';
  import { authStore } from '$lib/stores/auth';
  import { sidebarCollapsed } from '$lib/stores/ui';
  import '$lib/stores/theme';
  import DesktopNav from '$lib/components/navigation/DesktopNav.svelte';
  import MobileNav from '$lib/components/navigation/MobileNav.svelte';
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

<div class="relative safe-x min-h-screen text-slate-900 dark:text-[#f3f5f8] flex flex-col antialiased">
  <!-- Subtle ambient surface shading (dark mode only, fixed, non-interactive) -->
  <div
    class="hidden dark:block pointer-events-none fixed inset-0 z-0 overflow-hidden"
    style="contain: strict; background: radial-gradient(circle 460px at 10% 5%, rgba(99, 102, 241, 0.035), transparent 70%), radial-gradient(circle 420px at 92% 40%, rgba(14, 165, 233, 0.03), transparent 70%), radial-gradient(circle 460px at 38% 95%, rgba(168, 85, 247, 0.03), transparent 70%);"
    aria-hidden="true"
  ></div>

  <!-- Behind the phone's clock and battery icons (zero height elsewhere) -->
  <div class="fixed inset-x-0 top-0 z-50 safe-top-strip" aria-hidden="true"></div>

  <!-- Full-width sticky top header bar -->
  <Header />

  <!-- Floating spatial navigation dock (desktop, floats below the top bar) -->
  <DesktopNav />

  <!-- Main content (padded left on desktop to clear the floating dock) -->
  <div
    class="relative z-10 flex flex-col flex-1 transition-[padding] duration-300 ease-out {$sidebarCollapsed
      ? 'md:pl-24 lg:pl-28'
      : 'md:pl-[264px] lg:pl-[272px]'}"
  >
    <!-- Routed page content (bottom padding clears the floating mobile bar + safe area) -->
    <main class="flex-1 p-4 md:p-8 safe-pb-main md:pb-8 max-w-[1536px] w-full mx-auto">
      <slot />
    </main>
  </div>

  <!-- Floating mobile navigation bar -->
  <MobileNav />

  <!-- Global toast notifications -->
  <ToastHost />
</div>
