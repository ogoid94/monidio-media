<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import PresetChips from '$lib/components/ui/PresetChips.svelte';
  import SegmentedTabs from '$lib/components/ui/SegmentedTabs.svelte';

  /** Minimum rating and votes, from IMDb or TMDB. */
  export let source: 'imdb' | 'tmdb';
  export let minRating = '';
  export let minVotes = '';

  const dispatch = createEventDispatcher<{ sourceChange: 'imdb' | 'tmdb' }>();

  const preset = (value: string) => {
    const n = Number(value);
    return { value, label: !value ? 'Any' : n >= 1000 ? `${n / 1000}k+` : `${value}+` };
  };
  const RATINGS = ['', '5', '6', '6.5', '7', '7.5', '8', '8.5'].map(preset);
  const VOTES = {
    imdb: ['', '1000', '25000', '50000', '100000', '250000', '500000'].map(preset),
    tmdb: ['', '100', '500', '1000', '5000', '10000', '25000'].map(preset)
  };

  $: name = source === 'imdb' ? 'IMDb' : 'TMDB';
</script>

<div class="glass-inset p-3.5 space-y-3">
  <div class="flex items-center justify-between gap-3">
    <span class="bento-label">Rating Source</span>
    <SegmentedTabs
      label="Rating source"
      tabs={[
        { id: 'imdb', label: 'IMDb' },
        { id: 'tmdb', label: 'TMDB' }
      ]}
      value={source}
      on:change={(e) => dispatch('sourceChange', e.detail)}
    />
  </div>
  <PresetChips label="{name} Minimum Rating" options={RATINGS} bind:value={minRating} />
  <PresetChips label="{name} Minimum Votes" options={VOTES[source]} bind:value={minVotes} />
</div>
