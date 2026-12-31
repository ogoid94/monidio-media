<script lang="ts">
  import { createEventDispatcher } from 'svelte';

  export let checked = false;
  export let label: string;
  export let description = '';

  const dispatch = createEventDispatcher<{ change: boolean }>();

  function toggle() {
    checked = !checked;
    dispatch('change', checked);
  }
</script>

<button
  type="button"
  role="switch"
  aria-checked={checked}
  aria-label={label}
  on:click={toggle}
  class="group inline-flex gap-2.5 py-1.5 text-left select-none touch-manipulation focus:outline-none {description
    ? 'items-start'
    : 'items-center'}"
>
  <span
    class="relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors duration-150 group-focus-visible:ring-2 group-focus-visible:ring-accent-400/50 {checked
      ? 'bg-accent-600 border-accent-500'
      : 'bg-slate-200 dark:bg-white/[0.12] border-slate-300 dark:border-white/25 group-hover:border-slate-400 dark:group-hover:border-white/40'}"
  >
    <span
      class="inline-block h-3.5 w-3.5 rounded-full bg-white shadow-sm transition-transform duration-150 {checked
        ? 'translate-x-[18px]'
        : 'translate-x-[3px]'}"
    ></span>
  </span>
  {#if description}
    <span>
      <span class="block text-sm font-medium text-white">{label}</span>
      <span class="block text-xs text-slate-400 mt-0.5">{description}</span>
    </span>
  {:else}
    <span class="text-xs font-medium text-slate-300 group-hover:text-white transition-colors">
      {label}
    </span>
  {/if}
</button>
