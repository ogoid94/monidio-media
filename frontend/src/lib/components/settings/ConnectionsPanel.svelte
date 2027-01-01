<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { api, type ConnectionResponse } from '$lib/api';
  import ConnectionCard, { describe } from './ConnectionCard.svelte';
  import SettingRow from './SettingRow.svelte';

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

{#each SERVICES as service (service.id)}
  {@const connection = connections.find((item) => item.service === service.id) ?? null}
  <SettingRow
    modal
    icon="link"
    label={service.name}
    value={connection ? describe(connection) : failed ? 'Not loaded' : loaded ? 'Not connected' : ''}
    alert={connection?.status === 'error' || connection?.status === 'signed_out'}
  >
    {#if failed && !connection}
      <p class="text-sm text-rose-400" role="alert">
        The connections could not be loaded.
        <button type="button" class="underline" on:click={refresh}>Try again</button>
      </p>
    {:else if loaded}
      <ConnectionCard
        service={service.id}
        name={service.name}
        {connection}
        on:change={(e) => replace(service.id, e.detail)}
      />
    {/if}
  </SettingRow>
{/each}
