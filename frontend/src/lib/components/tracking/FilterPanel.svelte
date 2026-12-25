<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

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

<div class="glass-card overflow-hidden transition-all duration-200">
  <div class="flex flex-wrap items-center justify-between gap-2.5 p-3.5 sm:p-4">
    <button
      type="button"
      on:click={() => (isOpen = !isOpen)}
      aria-expanded={isOpen}
      class="flex items-center gap-2.5 text-xs sm:text-sm font-semibold text-slate-200 hover:text-white transition-colors group"
    >
      <span class="w-7 h-7 rounded-[8px] bg-white/[0.06] border border-white/10 flex items-center justify-center group-hover:bg-white/10 transition-colors">
        <Icon
          name="chevron-right"
          className="w-3.5 h-3.5 text-slate-400 group-hover:text-white transition-transform duration-200 {isOpen ? 'rotate-90' : ''}"
        />
      </span>
      <span>{title}</span>
      {#if activeCount > 0}
        <span class="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-indigo-500/20 border border-indigo-400/35 text-indigo-200">
          {activeCount} active
        </span>
      {/if}
      {#if hasPendingChanges}
        <span class="px-2 py-0.5 rounded-full text-[10px] font-medium bg-amber-500/15 border border-amber-400/35 text-amber-200">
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
          class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-indigo-500/15 border border-indigo-400/30 text-indigo-200 hover:bg-rose-500/20 hover:border-rose-400/40 hover:text-rose-200 transition-colors"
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
