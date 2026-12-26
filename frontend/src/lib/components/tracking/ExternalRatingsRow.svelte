<script lang="ts">
  import type { ExternalRatingItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** Ratings of other sites (MDBList), each with the logo of its site. */
  export let ratings: ExternalRatingItem[] = [];

  interface Source {
    /** Logo in Icons.svelte. */
    icon: string;
    /** Tells two scores of the same site apart. */
    note?: string;
    format: (value: number) => string;
  }

  const percent = (value: number) => `${Math.round(value)}%`;
  const outOf = (max: number, digits: number) => (value: number) =>
    `${value.toFixed(digits)} / ${max}`;

  const SOURCES: Record<string, Source> = {
    rottentomatoes: { icon: 'rottentomatoes', format: percent },
    tomatoesaudience: { icon: 'tomatoesaudience', format: percent },
    metacritic: { icon: 'metacritic', format: outOf(100, 0) },
    metacriticuser: { icon: 'metacritic', note: 'Users', format: outOf(10, 1) },
    letterboxd: { icon: 'letterboxd', format: outOf(5, 1) },
    trakt: { icon: 'trakt', format: percent },
    rogerebert: { icon: 'rogerebert', format: outOf(4, 1) }
  };
</script>

{#each ratings as item (item.source)}
  {@const source = SOURCES[item.source]}
  <svelte:element
    this={item.url ? 'a' : 'span'}
    href={item.url || undefined}
    target={item.url ? '_blank' : undefined}
    rel={item.url ? 'noopener noreferrer' : undefined}
    class="glass-control"
    title={item.label}
  >
    {#if source}
      <Icon name={source.icon} className="w-5 h-5 shrink-0" />
      <span class="sr-only">{item.label}</span>
      {#if source.note}
        <span class="text-slate-400 text-[11px]" aria-hidden="true">{source.note}</span>
      {/if}
    {:else}
      <span class="text-slate-400">{item.label}</span>
    {/if}
    <span class="font-bold text-white">{source ? source.format(item.value) : item.value}</span>
    {#if item.votes != null}
      <span class="text-slate-400 text-[11px]">({item.votes.toLocaleString()})</span>
    {/if}
  </svelte:element>
{/each}
