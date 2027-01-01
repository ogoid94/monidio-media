<script lang="ts" generics="T">
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** A grid of covers that starts with its first row; the arrow at the right of the heading opens the rest. */
  export let items: T[];
  export let key: (item: T) => string | number;
  /** For example "16 entries" */
  export let count: string;
  /** What the arrow opens, for screen readers */
  export let label: string;

  let open = false;
  let grid: HTMLElement;
  let width = 0;
  let columns = 2;

  $: if (grid && width) {
    columns = getComputedStyle(grid).gridTemplateColumns.split(' ').length;
  }
  $: more = items.length > columns;
  $: visible = open ? items : items.slice(0, columns);
</script>

<div class="relative flex items-center justify-between gap-3 min-h-9 group/head">
  <div class="min-w-0"><slot name="title" /></div>
  <div class="flex items-center gap-1 shrink-0">
    <span class="text-xs text-slate-400">{count}</span>
    {#if more}
      <!-- The whole heading row can be clicked -->
      <button
        type="button"
        on:click={() => (open = !open)}
        aria-expanded={open}
        aria-label={label}
        class="w-9 h-9 inline-flex items-center justify-center squircle text-slate-400 group-hover/head:text-accent-300 transition-colors after:absolute after:inset-0"
      >
        <Icon name="chevron-down" className="w-4 h-4 transition-transform {open ? 'rotate-180' : ''}" />
      </button>
    {/if}
  </div>
</div>

<slot name="intro" />

<div class="media-grid-compact" bind:this={grid} bind:clientWidth={width}>
  {#each visible as item (key(item))}
    <slot {item} />
  {/each}
</div>
