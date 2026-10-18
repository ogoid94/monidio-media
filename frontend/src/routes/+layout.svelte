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

<div class="min-h-screen bg-neutral-950 text-neutral-100 flex flex-col antialiased">
  <!-- Desktop Left Vertical Sidebar (Hidden on mobile) -->
  <DesktopNav />

  <!-- Main Content Layout (Padded left on desktop to clear sidebar) -->
  <div
    class="flex flex-col flex-1 min-h-screen transition-all duration-300 ease-in-out {$sidebarCollapsed
      ? 'md:pl-20'
      : 'md:pl-64'}"
  >
    <!-- Top Header -->
    <Header />

    <!-- Routed Page Content Slot -->
    <main class="flex-1 p-4 md:p-8 pb-24 md:pb-8 max-w-[1536px] w-full mx-auto">
      <slot />
    </main>
  </div>

  <!-- Mobile Bottom Navigation Bar (Hidden on desktop) -->
  <MobileNav />
</div>
