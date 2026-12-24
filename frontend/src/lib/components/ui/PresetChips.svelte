<script lang="ts">
  /** Single-choice chips such as "Any, 6+, 7+"; clicking the active one clears it. */
  export let label: string;
  export let options: { value: string; label: string }[];
  export let value = '';
</script>

<div role="group" aria-label={label}>
  <span class="block text-xs font-semibold text-slate-300 mb-1.5">{label}</span>
  <div class="flex flex-wrap gap-1.5">
    {#each options as opt (opt.value)}
      <button
        type="button"
        aria-pressed={value === opt.value}
        on:click={() => (value = value === opt.value ? '' : opt.value)}
        class="filter-chip font-mono {value === opt.value ? 'glass-control-active font-bold' : ''}"
      >
        {opt.label}
      </button>
    {/each}
  </div>
</div>
