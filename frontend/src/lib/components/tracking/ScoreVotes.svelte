<script lang="ts">
  import { formatCompact } from '$lib/utils/dates';

  /** Number of votes behind a score; short on phones, where the scores stand in two columns. */
  export let votes: number | null | undefined = null;
</script>

{#if votes}
  <span class="score-votes" title="{votes.toLocaleString()} votes">
    <span class="sm:hidden">{formatCompact(votes)}</span>
    <span class="hidden sm:inline">({votes.toLocaleString()})</span>
  </span>
{/if}
