<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let activeCount = 0;
  export let isOpen = false;

  const dispatch = createEventDispatcher<{
    apply: void;
    reset: void;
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
      <span class="w-7 h-7 rounded-[9px] bg-white/[0.06] border border-white/10 flex items-center justify-center group-hover:bg-white/10 transition-colors">
        <Icon
          name="chevron-right"
          className="w-3.5 h-3.5 text-slate-400 group-hover:text-white transition-transform duration-200 {isOpen ? 'rotate-90' : ''}"
        />
      </span>
      <span>Filters & Sorting</span>
      {#if activeCount > 0}
        <span class="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold bg-indigo-500/25 border border-indigo-400/40 text-indigo-200">
          {activeCount} active
        </span>
      {/if}
    </button>

    <div class="flex items-center gap-2">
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

  {#if isOpen}
    <div class="p-4 sm:p-5 pt-4 border-t border-white/[0.08] space-y-4 bg-black/20">
      <slot />
    </div>
  {/if}
</div>
