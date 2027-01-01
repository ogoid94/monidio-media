<script lang="ts" generics="T extends string">
  import { createEventDispatcher } from 'svelte';

  type Direction = 'asc' | 'desc';

  /** Choice of sort order with a button that turns it around. */
  export let options: readonly { id: T; label: string; fixed?: boolean }[];
  export let value: T;
  export let dir: Direction = 'desc';
  /** Describes the choice to screen readers. */
  export let label = 'Sort by';

  const dispatch = createEventDispatcher<{ change: { value: T; dir: Direction } }>();

  // An order such as "Best Match" has only one direction
  $: fixed = options.find((option) => option.id === value)?.fixed ?? false;

  function choose(e: Event) {
    const next = (e.currentTarget as HTMLSelectElement).value as T;
    dispatch('change', { value: next, dir: next === 'title' ? 'asc' : 'desc' });
  }
</script>

<div class="sort-control flex items-center gap-1.5 max-sm:w-full">
  <select aria-label={label} {value} on:change={choose} class="glass-input !py-1.5 max-sm:flex-1 min-w-0">
    {#each options as option (option.id)}
      <option value={option.id}>{option.label}</option>
    {/each}
  </select>
  {#if !fixed}
    <button
      type="button"
      on:click={() => dispatch('change', { value, dir: dir === 'desc' ? 'asc' : 'desc' })}
      aria-label="Sort direction: {dir === 'desc' ? 'descending' : 'ascending'}"
      title={dir === 'desc' ? 'Descending' : 'Ascending'}
      class="glass-control !px-3"
    >
      {dir === 'desc' ? '↓' : '↑'}
    </button>
  {/if}
</div>
