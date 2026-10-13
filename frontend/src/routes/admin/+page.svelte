<script lang="ts">
  import { isAdmin, authLoading } from '$lib/stores/auth';
</script>

<svelte:head>
  <title>Administration — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Administration</h1>
    <p class="text-sm text-neutral-400 mt-1">
      System health, background job execution lanes, and operational backups.
    </p>
  </div>

  {#if $authLoading}
    <div class="p-8 rounded-xl bg-neutral-900 border border-neutral-800 text-center text-neutral-400 text-sm">
      Checking permissions...
    </div>
  {:else if !$isAdmin}
    <div class="p-8 rounded-xl bg-rose-950/20 border border-rose-900/40 text-center space-y-2">
      <h3 class="text-base font-semibold text-rose-400">Access Restricted</h3>
      <p class="text-xs text-neutral-400">
        You do not have administrative privileges. Contact your system administrator to request access.
      </p>
    </div>
  {:else}
    <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
      <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-2">
        <h3 class="text-base font-semibold text-neutral-200">Job Lanes</h3>
        <p class="text-xs text-neutral-400">
          Manage bulk ingestion lane (concurrency 1) and other background task lanes (concurrency 2).
        </p>
      </div>

      <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-2">
        <h3 class="text-base font-semibold text-neutral-200">Cache Metrics</h3>
        <p class="text-xs text-neutral-400">
          Inspect bounded TTLCache sizes, hit/miss ratios, and purge entries.
        </p>
      </div>

      <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-2">
        <h3 class="text-base font-semibold text-neutral-200">Backup History</h3>
        <p class="text-xs text-neutral-400">
          Monitor nightly catalog-excluded pg_dump executions and 14-day retention.
        </p>
      </div>
    </div>
  {/if}
</section>
