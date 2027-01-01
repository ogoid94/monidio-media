<script lang="ts">
  import type { ExternalRatingItem } from '$lib/api';
  import Score from './Score.svelte';

  /** Ratings of other sites (MDBList), each with the logo of its site. */
  export let ratings: ExternalRatingItem[] = [];

  interface Source {
    /** Logo in Icons.svelte. */
    icon: string;
    /** Tells two scores of the same site apart. */
    note?: string;
    /** Top of the scale, for the tooltip. */
    max?: number;
    format: (value: number) => string;
  }

  const percent = (value: number) => `${Math.round(value)}%`;
  const digits = (count: number) => (value: number) => value.toFixed(count);

  // Scales differ: Metacritic is out of 100, Letterboxd out of 5, Roger Ebert out of 4
  const SOURCES: Record<string, Source> = {
    rottentomatoes: { icon: 'rottentomatoes', format: percent },
    tomatoesaudience: { icon: 'tomatoesaudience', format: percent },
    metacritic: { icon: 'metacritic', max: 100, format: digits(0) },
    metacriticuser: { icon: 'metacritic', note: 'Users', max: 10, format: digits(1) },
    letterboxd: { icon: 'letterboxd', max: 5, format: digits(1) },
    trakt: { icon: 'trakt', format: percent },
    rogerebert: { icon: 'rogerebert', max: 4, format: digits(1) }
  };
</script>

{#each ratings as item (item.source)}
  {@const source = SOURCES[item.source]}
  <Score
    name={source?.max ? `${item.label} (out of ${source.max})` : item.label}
    icon={source?.icon}
    note={source?.note}
    text={source ? source.format(item.value) : String(item.value)}
    votes={item.votes}
    url={item.url}
  />
{/each}
