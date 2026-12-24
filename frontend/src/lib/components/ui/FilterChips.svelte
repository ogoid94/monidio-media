<script lang="ts">
  /** Three-state chips: off, include (+), exclude (−). Without `canExclude` just on and off. */
  export let label: string;
  export let options: { id: string; label: string }[];
  export let included: string[] = [];
  export let excluded: string[] = [];
  export let canExclude = true;

  function cycle(id: string) {
    if (included.includes(id)) {
      included = included.filter((x) => x !== id);
      if (canExclude) excluded = [...excluded, id];
    } else if (excluded.includes(id)) {
      excluded = excluded.filter((x) => x !== id);
    } else {
      included = [...included, id];
    }
  }
</script>

<div role="group" aria-label={label}>
  <div class="flex items-center justify-between gap-3 mb-2">
    <span class="bento-label">{label}</span>
    {#if canExclude}
      <span class="text-[11px] text-slate-400 text-right">Tap to include (+), again to exclude (−)</span>
    {/if}
  </div>
  <div class="flex flex-wrap gap-1.5">
    {#each options as { id, label: name } (id)}
      {@const isIncluded = included.includes(id)}
      {@const isExcluded = excluded.includes(id)}
      <button
        type="button"
        on:click={() => cycle(id)}
        aria-pressed={isIncluded || isExcluded}
        class="filter-chip {isIncluded
          ? 'bg-indigo-600/30 text-indigo-200 border-indigo-500/50 font-semibold'
          : isExcluded
            ? 'bg-rose-600/30 text-rose-200 border-rose-500/50 font-semibold'
            : ''}"
      >
        {isIncluded && canExclude ? '+ ' : isExcluded ? '− ' : ''}{name}
      </button>
    {/each}
  </div>
</div>
