<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import type { LibraryStatusSummary } from '$lib/api';
  import { statusOptions, type LibraryStatus, type MediaKind } from '$lib/utils/media';
  import Cover from './Cover.svelte';

  /** The statuses of the library as tiles with their number and latest covers. The chosen one filters
   * the list; choosing it again shows everything. */
  export let kind: MediaKind | '' = '';
  export let status: LibraryStatus | '' = '';
  export let summary: LibraryStatusSummary[] = [];

  const dispatch = createEventDispatcher<{ change: void }>();
  const ORDER: LibraryStatus[] = ['watching', 'plan_to_watch', 'completed', 'dropped'];

  $: labels = new Map(statusOptions(kind).map((s) => [s.id, s.label]));
  $: tiles = ORDER.map((id) => ({
    id,
    label: labels.get(id) ?? id,
    ...summary.find((s) => s.status === id)
  }));

  function choose(id: LibraryStatus) {
    status = status === id ? '' : id;
    dispatch('change');
  }
</script>

<div class="status-tiles" role="group" aria-label="Library status">
  {#each tiles as tile (tile.id)}
    <button
      type="button"
      class="status-tile"
      data-status={tile.id}
      aria-pressed={status === tile.id}
      on:click={() => choose(tile.id)}
    >
      <span class="status-tile-covers" aria-hidden="true">
        {#each tile.covers ?? [] as cover (cover.poster_path)}
          <Cover path={cover.poster_path} kind={cover.kind} size="w200" className="h-full aspect-[2/3] !border-0" />
        {/each}
      </span>
      <span class="status-tile-count">{tile.count ?? '–'}</span>
      <span class="relative text-sm font-semibold text-slate-100">{tile.label}</span>
    </button>
  {/each}
</div>
