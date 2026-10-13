<script lang="ts">
  import { currentUser } from '$lib/stores/auth';
</script>

<svelte:head>
  <title>Settings — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Settings</h1>
    <p class="text-sm text-neutral-400 mt-1">
      Account configuration, timezone preferences, and theme choices.
    </p>
  </div>

  <div class="space-y-4 max-w-2xl">
    <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-4">
      <h3 class="text-base font-semibold text-neutral-200">Account</h3>
      <div class="text-sm text-neutral-400 space-y-2">
        <p><span class="text-neutral-300 font-medium">Email:</span> {$currentUser?.email ?? 'Loading...'}</p>
        <p><span class="text-neutral-300 font-medium">Display Name:</span> {$currentUser?.display_name ?? 'Not set'}</p>
        <p><span class="text-neutral-300 font-medium">Timezone:</span> {$currentUser?.settings?.timezone ?? 'Europe/Zurich'}</p>
        <p><span class="text-neutral-300 font-medium">Theme:</span> {$currentUser?.settings?.theme ?? 'dark'}</p>
      </div>
    </div>
  </div>
</section>
