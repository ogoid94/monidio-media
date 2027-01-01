<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { isPhone } from '$lib/utils/overlay';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** Filters of a list: a card on computers; on phones a button that floats above the bottom bar,
   * next to `actions`, and opens the filters in a menu from the bottom. The slot `hide` shows only
   * there, because on computers SectionPage has its own row for it. */
  export let title = 'Filters & Sorting';
  export let activeCount = 0;
  export let isOpen = false;
  export let chips: { id: string; label: string }[] = [];
  export let hasPendingChanges = false;
  /** Changes with the chosen filters, so that closing the menu on a phone applies them too. */
  export let signature = '';

  const dispatch = createEventDispatcher<{
    apply: void;
    reset: void;
    removeChip: string;
  }>();

  let signatureBefore = '';

  function openSheet() {
    signatureBefore = signature;
    isOpen = true;
  }

  function closeSheet(action: 'apply' | 'reset' | null) {
    isOpen = false;
    if (action) dispatch(action);
    else if (signature !== signatureBefore) dispatch('apply');
  }
</script>

{#if $isPhone}
  <div class="filter-dock" role="group" aria-label="Filters">
    <button type="button" on:click={openSheet} aria-haspopup="dialog" class="dock-button">
      <Icon name="filter" className="w-4 h-4" />
      Filters
      {#if activeCount > 0}<span class="dock-count">{activeCount}</span>{/if}
    </button>
    <slot name="actions" />
  </div>
  {#if isOpen}
    <Sheet {title} on:close={() => closeSheet(null)}>
      <div class="space-y-4">
        <slot name="hide" />
        <slot />
        <div class="sheet-actions">
          <button
            type="button"
            on:click={() => closeSheet('reset')}
            class="glass-control flex-1"
          >
            Reset All
          </button>
          <button
            type="button"
            on:click={() => closeSheet('apply')}
            class="btn-primary-action flex-1"
          >
            Apply Filters
          </button>
        </div>
      </div>
    </Sheet>
  {/if}
{:else}
<div class="glass-card overflow-hidden transition-all duration-200">
  <div class="flex flex-wrap items-center justify-between gap-2.5 p-3.5 sm:p-4">
    <button
      type="button"
      on:click={() => (isOpen = !isOpen)}
      aria-expanded={isOpen}
      class="flex items-center gap-2.5 text-xs sm:text-sm font-semibold text-slate-200 hover:text-white transition-colors group"
    >
      <span class="w-7 h-7 squircle bg-white/[0.06] border border-white/10 flex items-center justify-center group-hover:bg-white/10 transition-colors">
        <Icon
          name="chevron-right"
          className="w-3.5 h-3.5 text-slate-400 group-hover:text-white transition-transform duration-200 {isOpen ? 'rotate-90' : ''}"
        />
      </span>
      <span>{title}</span>
      {#if activeCount > 0}
        <span class="px-2 py-0.5 squircle-sm text-[10px] font-bold bg-accent-500/20 border border-accent-400/35 text-accent-200">
          {activeCount} active
        </span>
      {/if}
      {#if hasPendingChanges}
        <span class="px-2 py-0.5 squircle-sm text-[10px] font-medium bg-amber-500/15 border border-amber-400/35 text-amber-200">
          Unapplied
        </span>
      {/if}
    </button>

    <div class="flex flex-wrap items-center gap-2">
      <slot name="actions" />
      {#if activeCount > 0}
        <button
          type="button"
          on:click={() => dispatch('reset')}
          class="glass-control hover:!text-rose-300 hover:!border-rose-400/35"
        >
          Reset All
        </button>
      {/if}
      {#if hasPendingChanges && !isOpen}
      <button
        type="button"
        on:click={() => dispatch('apply')}
        class="btn-primary-action"
      >
        Apply Filters
      </button>
      {/if}
    </div>
  </div>

  {#if !isOpen && chips.length > 0}
    <div class="px-3.5 sm:px-4 pb-3.5 flex flex-wrap items-center gap-1.5">
      {#each chips as chip (chip.id)}
        <button
          type="button"
          on:click={() => dispatch('removeChip', chip.id)}
          class="inline-flex items-center gap-1.5 px-2.5 py-1 squircle-sm text-[11px] font-medium bg-accent-500/15 border border-accent-400/30 text-accent-200 hover:bg-rose-500/20 hover:border-rose-400/40 hover:text-rose-200 transition-colors"
          title="Remove filter"
        >
          <span>{chip.label}</span>
          <span class="text-[10px] opacity-80">✕</span>
        </button>
      {/each}
    </div>
  {/if}

  {#if isOpen}
    <div class="p-4 sm:p-5 pt-4 border-t border-white/[0.08] space-y-4 bg-black/20">
      <slot />
      <div class="pt-3 border-t border-white/[0.07] flex items-center justify-end gap-2">
        {#if activeCount > 0}
          <button
            type="button"
            on:click={() => dispatch('reset')}
            class="glass-control hover:!text-rose-300 hover:!border-rose-400/35"
          >
            Reset All
          </button>
        {/if}
        <button
          type="button"
          on:click={() => dispatch('apply')}
          class="btn-primary-action"
        >
          Apply Filters
        </button>
      </div>
    </div>
  {/if}
</div>
{/if}
