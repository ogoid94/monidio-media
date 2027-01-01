<script lang="ts">
  import { onMount } from 'svelte';
  import { goto } from '$app/navigation';
  import { api, type ListItemResponse, type ListSummaryResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import CoverLink from '$lib/components/tracking/CoverLink.svelte';
  import ListForm from '$lib/components/tracking/lists/ListForm.svelte';
  import Rail from '$lib/components/ui/Rail.svelte';
  import PageTop from '$lib/components/ui/PageTop.svelte';

  /** Covers in a row; the page of the list has all of them. */
  const ROW_LENGTH = 30;

  let lists: ListSummaryResponse[] = [];
  let titles: Record<string, ListItemResponse[]> = {};
  let loading = true;
  let error = false;
  let creating = false;

  async function load() {
    loading = true;
    const { data } = await api.GET('/api/v1/lists');
    error = !data;
    // Favourites stands first
    lists = [...(data ?? [])].sort(
      (a, b) => Number(b.kind === 'favourites') - Number(a.kind === 'favourites')
    );
    loading = false;
    await Promise.all(
      lists
        .filter((list) => list.item_count > 0)
        .map(async (list) => {
          const res = await api.GET('/api/v1/lists/{list_id}/items', {
            params: { path: { list_id: list.id }, query: { limit: ROW_LENGTH } }
          });
          titles = { ...titles, [list.id]: res.data?.items ?? [] };
        })
    );
  }

  async function create(name: string, description: string | null) {
    const { data, response } = await api.POST('/api/v1/lists', { body: { name, description } });
    if (!data) return `Failed to create list (${response.status}).`;
    await goto(`/lists/${data.id}`);
    return null;
  }

  onMount(load);
</script>

<svelte:head>
  <title>Lists - Monidio Media</title>
</svelte:head>

<section class="space-y-8">
  <PageTop title="Lists">
    <button
      slot="actions"
      type="button"
      aria-expanded={creating}
      on:click={() => (creating = !creating)}
      class="glass-control shrink-0"
    >
      <Icon name={creating ? 'x' : 'plus'} className="w-4 h-4" />
      {creating ? 'Close' : 'New List'}
    </button>
  </PageTop>

  {#if creating}
    <div class="glass-card p-4 max-w-xl">
      <ListForm submitLabel="Create List" save={create} on:cancel={() => (creating = false)} />
    </div>
  {/if}

  {#if loading}
    {#each { length: 2 } as _}
      <div class="h-44 glass-card animate-pulse"></div>
    {/each}
  {:else if error}
    <div class="glass-card p-8 text-center space-y-3">
      <p class="text-sm text-rose-400">The lists could not be loaded.</p>
      <button type="button" on:click={load} class="glass-control">Try Again</button>
    </div>
  {/if}

  {#each lists as list (list.id)}
    <div class="space-y-3">
      <h2>
        <a href="/lists/{list.id}" class="section-link">
          {#if list.kind === 'favourites'}<span class="text-accent-300" aria-hidden="true">♥</span>{/if}
          {list.name}
          <span class="text-sm font-semibold text-slate-400">{list.item_count}</span>
          <Icon name="chevron-right" className="section-link-arrow" />
        </a>
      </h2>
      {#if list.item_count === 0}
        <p class="text-sm text-slate-400">No titles yet. Open the list to add some.</p>
      {:else if titles[list.id]}
        <Rail label={list.name}>
          {#each titles[list.id] as item (item.media_id)}
            <CoverLink {item} />
          {/each}
        </Rail>
      {:else}
        <div class="h-[138px] md:h-[168px]"></div>
      {/if}
    </div>
  {/each}
</section>
