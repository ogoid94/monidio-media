<script lang="ts">
  import { createEventDispatcher } from 'svelte';

  export let activeCount = 0;
  export let isOpen = false;

  const dispatch = createEventDispatcher<{
    apply: void;
    reset: void;
  }>();
</script>

<div class="rounded-xl bg-neutral-900 border border-neutral-800 overflow-hidden">
  <div class="flex items-center justify-between p-3.5 sm:p-4 bg-neutral-900/90">
    <button
      type="button"
      on:click={() => (isOpen = !isOpen)}
      class="flex items-center gap-2 text-xs sm:text-sm font-semibold text-neutral-200 hover:text-white transition-colors"
    >
      <svg
        class="w-4 h-4 text-neutral-400 transition-transform duration-200 {isOpen ? 'rotate-90' : ''}"
        fill="none"
        stroke="currentColor"
        viewBox="0 0 24 24"
      >
        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5l7 7-7 7" />
      </svg>
      <span>Filters & Sorting</span>
      {#if activeCount > 0}
        <span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-600/80 text-white">
          {activeCount}
        </span>
      {/if}
    </button>

    <div class="flex items-center gap-2">
      {#if activeCount > 0}
        <button
          type="button"
          on:click={() => dispatch('reset')}
          class="text-xs text-neutral-400 hover:text-rose-400 transition-colors px-2 py-1"
        >
          Reset
        </button>
      {/if}
      <button
        type="button"
        on:click={() => dispatch('apply')}
        class="px-3 py-1.5 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-500 transition-colors shadow-sm"
      >
        Apply
      </button>
    </div>
  </div>

  {#if isOpen}
    <div class="p-4 pt-2 border-t border-neutral-800/80 space-y-4">
      <slot />
    </div>
  {/if}
</div>
