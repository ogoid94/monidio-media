<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** Marks the released episodes of a season, or logs a rewatch once all are watched. */
  export let noun = 'Season';
  export let total: number;
  export let released: number;
  export let left: number;
  export let busy = false;

  $: hasUnreleased = total > released;
  $: allWatched = released > 0 && left === 0;
</script>

{#if released > 0 && !(allWatched && hasUnreleased)}
  <button
    type="button"
    disabled={busy}
    on:click
    class={allWatched ? 'glass-control' : 'btn-primary-action'}
  >
    {#if busy}
      <Icon name="loader" className="w-3.5 h-3.5 animate-spin" />
      <span>Marking...</span>
    {:else if allWatched}
      <span class="text-emerald-400 font-bold">✓</span>
      <span>{noun} Watched (+ Rewatch All)</span>
    {:else}
      <Icon name="check" className="w-4 h-4 shrink-0" />
      <span>Mark {hasUnreleased ? 'Aired' : noun} as Watched ({left} left)</span>
    {/if}
  </button>
{/if}
