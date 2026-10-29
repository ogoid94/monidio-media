<script lang="ts">
  export let genres: string[] = [];
  export let selectedGenres: string[] = [];
  export let excludedGenres: string[] = [];

  function toggleGenre(g: string) {
    if (selectedGenres.includes(g)) {
      selectedGenres = selectedGenres.filter((item) => item !== g);
      excludedGenres = [...excludedGenres, g];
    } else if (excludedGenres.includes(g)) {
      excludedGenres = excludedGenres.filter((item) => item !== g);
    } else {
      selectedGenres = [...selectedGenres, g];
    }
  }
</script>

<div>
  <div class="flex items-center justify-between mb-2">
    <span class="bento-label">Genres (Include / Exclude)</span>
    <span class="text-[10px] text-slate-400">Click to include (+), click again to exclude (−)</span>
  </div>
  <div class="flex flex-wrap gap-1.5">
    {#each genres as g (g)}
      {@const isIncluded = selectedGenres.includes(g)}
      {@const isExcluded = excludedGenres.includes(g)}
      <button
        type="button"
        on:click={() => toggleGenre(g)}
        class="{isIncluded
          ? 'meta-chip bg-indigo-600/30 text-indigo-200 border-indigo-500/50 font-semibold shadow-sm'
          : isExcluded
            ? 'meta-chip bg-rose-600/30 text-rose-200 border-rose-500/50 font-semibold shadow-sm'
            : 'meta-chip'}"
        title={isIncluded ? 'Click to exclude' : isExcluded ? 'Click to clear' : 'Click to include'}
      >
        {#if isIncluded}+ {g}{:else if isExcluded}− {g}{:else}{g}{/if}
      </button>
    {/each}
  </div>
</div>
