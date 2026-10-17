<script lang="ts">
  import { createEventDispatcher } from 'svelte';

  export let activeCount = 0;
  export let isOpen = false;

  const dispatch = createEventDispatcher<{
    apply: void;
    reset: void;
  }>();
</script>

<div class="rounded-2xl bg-neutral-900/80 backdrop-blur-md border border-neutral-800 shadow-lg overflow-hidden transition-all duration-200">
  <div class="flex items-center justify-between p-3 sm:p-4 bg-gradient-to-r from-neutral-900/90 to-neutral-900/60">
    <button
      type="button"
      on:click={() => (isOpen = !isOpen)}
      class="flex items-center gap-2.5 text-xs sm:text-sm font-semibold text-neutral-200 hover:text-white transition-colors group"
    >
      <div class="w-6 h-6 rounded-lg bg-neutral-800 flex items-center justify-center group-hover:bg-neutral-700 transition-colors">
        <svg
          class="w-3.5 h-3.5 text-neutral-400 group-hover:text-neutral-200 transition-transform duration-200 {isOpen ? 'rotate-90' : ''}"
          fill="none"
          stroke="currentColor"
          viewBox="0 0 24 24"
        >
          <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5" d="M9 5l7 7-7 7" />
        </svg>
      </div>
      <span>Filters & Sorting</span>
      {#if activeCount > 0}
        <span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-500 text-white shadow-sm shadow-indigo-950">
          {activeCount} active
        </span>
      {/if}
    </button>

    <div class="flex items-center gap-2">
      {#if activeCount > 0}
        <button
          type="button"
          on:click={() => dispatch('reset')}
          class="px-2.5 py-1.5 rounded-lg text-xs font-medium text-neutral-400 hover:text-rose-300 hover:bg-rose-950/30 transition-colors"
        >
          Reset All
        </button>
      {/if}
      <button
        type="button"
        on:click={() => dispatch('apply')}
        class="px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white transition-all shadow-md shadow-indigo-950/40 hover:scale-[1.02] active:scale-[0.98]"
      >
        Apply Filters
      </button>
    </div>
  </div>

  {#if isOpen}
    <div class="p-4 sm:p-5 pt-3 border-t border-neutral-800/70 space-y-4 bg-neutral-950/40">
      <slot />
    </div>
  {/if}
</div>
