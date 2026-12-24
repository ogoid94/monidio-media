<script lang="ts">
  import type { AnimeCardItem, ScreenCardItem } from '$lib/api';
  import { animeCard, screenCard } from '$lib/utils/cards';
  import type { MediaKind } from '$lib/utils/media';
  import MediaCard from './MediaCard.svelte';

  export let items: (AnimeCardItem | ScreenCardItem)[] = [];
  export let kind: MediaKind;

  $: cards = items.map((item) =>
    'anilist_id' in item ? animeCard(item) : screenCard(item, kind === 'tv' ? 'tv' : 'movie')
  );
</script>

{#if cards.length > 0}
  <div class="space-y-4">
    <h2 class="text-lg font-semibold text-white">More Like This</h2>
    <div class="media-grid-compact">
      {#each cards as card, i (i)}
        <MediaCard {...card} />
      {/each}
    </div>
  </div>
{/if}
