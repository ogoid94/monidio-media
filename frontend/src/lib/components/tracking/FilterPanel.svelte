<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { isPhone } from '$lib/utils/overlay';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** Filters of a list: a card on computers; on phones chips for the row of SectionPage, and the
   * filters themselves in a menu from the bottom. */
  export let title = 'Filters & Sorting';
  export let activeCount = 0;
  export let isOpen = false;
  export let chips: { id: string; label: string }[] = [];
  export let hasPendingChanges = false;

  const dispatch = createEventDispatcher<{
    apply: void;
    reset: void;
    removeChip: string;
  }>();
</script>

{#if $isPhone}
  <button
    type="button"
    on:click={() => (isOpen = true)}
    aria-haspopup="dialog"
    class="filter-chip font-semibold"
  >
    <Icon name="filter" className="w-4 h-4" />
    Filters{activeCount > 0 ? ` (${activeCount})` : ''}
  </button>
  <slot name="actions" />
  {#each chips as chip (chip.id)}
    <button
      type="button"
      aria-pressed="true"
      on:click={() => dispatch('removeChip', chip.id)}
      aria-label="Remove filter {chip.label}"
      class="filter-chip bg-accent-500/15 border-accent-400/30 text-accent-200"
    >
      {chip.label} ✕
    </button>
  {/each}
  {#if isOpen}
    <Sheet {title} on:close={() => (isOpen = false)}>
      <div class="space-y-4">
        <slot />
        <div class="sheet-actions">
          <button
            type="button"
            on:click={() => {
              isOpen = false;
              dispatch('reset');
            }}
            class="glass-control flex-1"
          >
            Reset All
          </button>
          <button
            type="button"
            on:click={() => {
              isOpen = false;
              dispatch('apply');
            }}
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
      <span class="w-7 h-7 rounded-[6px] bg-white/[0.06] border border-white/10 flex items-center justify-center group-hover:bg-white/10 transition-colors">
        <Icon
          name="chevron-right"
          className="w-3.5 h-3.5 text-slate-400 group-hover:text-white transition-transform duration-200 {isOpen ? 'rotate-90' : ''}"
        />
      </span>
      <span>{title}</span>
      {#if activeCount > 0}
        <span class="px-2 py-0.5 rounded-[4px] text-[10px] font-bold bg-accent-500/20 border border-accent-400/35 text-accent-200">
          {activeCount} active
        </span>
      {/if}
      {#if hasPendingChanges}
        <span class="px-2 py-0.5 rounded-[4px] text-[10px] font-medium bg-amber-500/15 border border-amber-400/35 text-amber-200">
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
          class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[4px] text-[11px] font-medium bg-accent-500/15 border border-accent-400/30 text-accent-200 hover:bg-rose-500/20 hover:border-rose-400/40 hover:text-rose-200 transition-colors"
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
