<script lang="ts">
  import { onMount } from 'svelte';
  import { authStore } from '$lib/stores/auth';
  import { sidebarCollapsed } from '$lib/stores/ui';
  import DesktopNav from '$lib/components/navigation/DesktopNav.svelte';
  import MobileNav from '$lib/components/navigation/MobileNav.svelte';
  import Header from '$lib/components/navigation/Header.svelte';
  import '../app.css';

  onMount(() => {
    authStore.fetchMe();
  });
</script>

<div class="relative min-h-screen text-[#f3f5f8] flex flex-col antialiased">
  <!-- Ambient light blooms (fixed, non-interactive) -->
  <div
    class="pointer-events-none fixed inset-0 z-0 overflow-hidden transform-gpu"
    style="contain: strict; will-change: transform;"
    aria-hidden="true"
  >
    <div class="absolute -top-40 -left-32 w-[560px] h-[560px] rounded-full bg-indigo-500/[0.07] blur-[130px]"></div>
    <div class="absolute top-1/3 -right-40 w-[520px] h-[520px] rounded-full bg-sky-500/[0.05] blur-[130px]"></div>
    <div class="absolute -bottom-48 left-1/3 w-[600px] h-[600px] rounded-full bg-purple-500/[0.05] blur-[130px]"></div>
  </div>

  <!-- Full-width sticky top header bar -->
  <Header />

  <!-- Floating spatial navigation dock (desktop, floats below the top bar) -->
  <DesktopNav />

  <!-- Main content (padded left on desktop to clear the floating dock) -->
  <div
    class="relative z-10 flex flex-col flex-1 transition-[padding] duration-300 ease-out {$sidebarCollapsed
      ? 'md:pl-24'
      : 'md:pl-[256px]'}"
  >
    <!-- Routed page content (bottom padding clears the floating mobile bar) -->
    <main class="flex-1 p-4 md:p-8 pb-28 md:pb-8 max-w-[1536px] w-full mx-auto">
      <slot />
    </main>
  </div>

  <!-- Floating mobile navigation bar -->
  <MobileNav />
</div>
