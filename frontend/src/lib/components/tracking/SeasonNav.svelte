<script lang="ts">
  /** Links to the previous and next season. */
  export let seasons: { season_number: number; name?: string }[];
  export let current: number;
  export let hrefFor: (seasonNumber: number) => string;

  const shortLabel = (n: number) => (n === 0 ? 'Specials' : `S${n}`);
  const linkClass =
    'px-2.5 py-1.5 sm:py-0.5 rounded-[4px] text-slate-300 hover:text-white hover:bg-white/[0.08] transition-colors font-medium';

  $: sorted = [...seasons].sort((a, b) => a.season_number - b.season_number);
  $: index = sorted.findIndex((s) => s.season_number === current);
  $: previous = index > 0 ? sorted[index - 1] : null;
  $: next = index >= 0 ? (sorted[index + 1] ?? null) : null;
</script>

{#if previous || next}
  <nav
    aria-label="Season navigation"
    class="relative z-30 backdrop-blur-md inline-flex items-center gap-1 rounded-[4px] bg-white/[0.04] border border-white/10 px-2 py-1 text-xs"
  >
    {#if previous}
      <a href={hrefFor(previous.season_number)} title={previous.name} class={linkClass}>
        ← {shortLabel(previous.season_number)}
      </a>
      <span class="text-slate-600">·</span>
    {/if}
    <span class="px-2 py-0.5 font-bold text-accent-300">{shortLabel(current)}</span>
    {#if next}
      <span class="text-slate-600">·</span>
      <a href={hrefFor(next.season_number)} title={next.name} class={linkClass}>
        {shortLabel(next.season_number)} →
      </a>
    {/if}
  </nav>
{/if}
