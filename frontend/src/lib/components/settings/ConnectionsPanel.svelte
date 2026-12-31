<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { api, type ConnectionResponse } from '$lib/api';
  import ConnectionCard from './ConnectionCard.svelte';

  /** Accounts of streaming apps that are kept in sync (PRD §14). */

  const SERVICES = [
    { id: 'stremio', name: 'Stremio' },
    { id: 'nuvio', name: 'Nuvio' }
  ] as const;

  let connections: ConnectionResponse[] = [];
  let loaded = false;
  let failed = false;
  let timer: ReturnType<typeof setInterval> | undefined;

  export async function refresh() {
    try {
      const { data } = await api.GET('/api/v1/connections');
      failed = !data;
      if (data) connections = data.items;
    } catch {
      failed = true;
    }
    loaded = true;
  }

  function replace(service: string, connection: ConnectionResponse | null) {
    connections = connections.filter((item) => item.service !== service);
    if (connection) connections = [...connections, connection];
  }

  /** Often while something is going on, otherwise now and then: the app syncs by itself too. */
  function schedule(isWorking: boolean) {
    clearInterval(timer);
    timer = setInterval(refresh, isWorking ? 2000 : 60_000);
  }

  $: isWorking = connections.some((c) => c.status === 'waiting' || c.status === 'running');
  $: schedule(isWorking);

  onMount(refresh);
  onDestroy(() => clearInterval(timer));
</script>

<div class="glass-card p-6 space-y-4">
  <div>
    <h2 class="text-base font-bold text-white">Connected Apps</h2>
    <p class="text-xs text-slate-400 mt-0.5">
      Movies, shows and anime you watch or save there are added here, checked every 30 minutes.
      Nothing is ever deleted on either side.
    </p>
  </div>

  {#if failed && !connections.length}
    <p class="text-xs text-rose-400 font-medium" role="alert">
      The connections could not be loaded.
      <button type="button" class="underline" on:click={refresh}>Try again</button>
    </p>
  {:else if loaded}
    {#each SERVICES as service (service.id)}
      <ConnectionCard
        service={service.id}
        name={service.name}
        connection={connections.find((item) => item.service === service.id) ?? null}
        on:change={(e) => replace(service.id, e.detail)}
      />
    {/each}
  {/if}
</div>
