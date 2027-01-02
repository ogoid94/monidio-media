<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** Filters of a list: a button, next to `actions`, that opens them in a window (on phones in a menu
   * from the bottom). On phones the buttons float above the bottom bar; on computers they stand
   * at the right above the titles, with the filters in use below. */
  export let title = 'Filters & Sorting';
  export let activeCount = 0;
  export let chips: { id: string; label: string }[] = [];
  /** Changes with the chosen filters, so that closing the menu applies them too. */
  export let signature = '';

  const dispatch = createEventDispatcher<{
    apply: void;
    reset: void;
    removeChip: string;
  }>();

  let isOpen = false;
  let signatureBefore = '';

  function open() {
    signatureBefore = signature;
    isOpen = true;
  }

  function close(action: 'apply' | 'reset' | null) {
    isOpen = false;
    if (action) dispatch(action);
    else if (signature !== signatureBefore) dispatch('apply');
  }
</script>

<div class="filter-dock" role="group" aria-label="Filters">
  <button
    type="button"
    on:click={open}
    aria-haspopup="dialog"
    class="dock-button {activeCount > 0 ? 'dock-button-on' : ''}"
  >
    <Icon name="filter" className="w-4 h-4" />
    Filters
    {#if activeCount > 0}<span class="dock-count">{activeCount}</span>{/if}
  </button>
  <slot name="actions" />
</div>

{#if chips.length > 0}
  <div class="max-md:hidden order-last basis-full flex flex-wrap items-center justify-end gap-1.5">
    {#each chips as chip (chip.id)}
      <button
        type="button"
        on:click={() => dispatch('removeChip', chip.id)}
        aria-label="Remove filter {chip.label}"
        class="filter-chip bg-accent-500/15 border-accent-400/30 text-accent-200"
      >
        {chip.label} ✕
      </button>
    {/each}
  </div>
{/if}

{#if isOpen}
  <Sheet {title} modal tall className="md:!max-w-3xl" on:close={() => close(null)}>
    <div class="filter-sheet space-y-4">
      <slot name="hide" />
      <slot />
      <div class="sheet-actions">
        <button type="button" on:click={() => close('reset')} class="glass-control flex-1">
          Reset All
        </button>
        <button type="button" on:click={() => close('apply')} class="btn-primary-action flex-1">
          Apply Filters
        </button>
      </div>
    </div>
  </Sheet>
{/if}
