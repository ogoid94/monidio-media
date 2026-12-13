<script lang="ts">
  import { createEventDispatcher } from 'svelte';

  export let checked = false;
  export let label = '';
  export let id: string | undefined = undefined;
  export let disabled = false;

  const dispatch = createEventDispatcher<{ change: boolean }>();

  function toggle() {
    if (disabled) return;
    checked = !checked;
    dispatch('change', checked);
  }
</script>

<div class="inline-flex items-center gap-2.5 select-none {disabled ? 'opacity-50 cursor-not-allowed' : ''}">
  <button
    {id}
    type="button"
    role="switch"
    aria-checked={checked}
    aria-label={label || undefined}
    {disabled}
    on:click={toggle}
    class="relative inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full border transition-colors duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/50 disabled:cursor-not-allowed {checked
      ? 'bg-indigo-600 border-indigo-500'
      : 'bg-slate-200 dark:bg-[#080a12] border-slate-300 dark:border-white/15 hover:border-slate-400 dark:hover:border-white/25'}"
  >
    <span
      class="pointer-events-none inline-block h-3.5 w-3.5 rounded-full bg-white shadow-sm transition-transform duration-150 {checked
        ? 'translate-x-[18px]'
        : 'translate-x-[3px]'}"
    ></span>
  </button>
  {#if label}
    <button
      type="button"
      {disabled}
      on:click={toggle}
      class="text-xs font-medium text-slate-300 hover:text-white transition-colors text-left cursor-pointer disabled:cursor-not-allowed"
    >
      {label}
    </button>
  {/if}
</div>
