<script lang="ts">
  import { createEventDispatcher, onMount } from 'svelte';
  import { api, type AnimeRecommendationItem, type ScreenRecommendationItem } from '$lib/api';
  import { animeCard, screenCard } from '$lib/utils/cards';
  import { inSentence, type MediaKind } from '$lib/utils/media';
  import ResultsGrid from '$lib/components/ui/ResultsGrid.svelte';
  import MediaCard from './MediaCard.svelte';

  /** Personal recommendations of one section (D-11). */
  export let kind: MediaKind;
  export let title: string;

  const dispatch = createEventDispatcher<{ discover: void }>();

  let cards: (ReturnType<typeof animeCard> | ReturnType<typeof screenCard>)[] = [];
  let loading = true;
  let error: string | null = null;
  let missing: { have: number; need: number } | null = null;

  function request() {
    if (kind === 'anime') {
      return api.GET('/api/v1/anime/for-you', { params: { query: { limit: 24 } } });
    }
    return kind === 'movie'
      ? api.GET('/api/v1/movies/for-you', { params: { query: { limit: 20 } } })
      : api.GET('/api/v1/tv/for-you', { params: { query: { limit: 20 } } });
  }

  async function load() {
    loading = true;
    error = null;
    const { data } = await request();
    loading = false;
    if (!data) {
      error = `Failed to load your ${inSentence(title)} recommendations.`;
      return;
    }
    missing = data.insufficient_history
      ? { have: data.current_count ?? 0, need: data.min_required ?? 3 }
      : null;
    cards =
      kind === 'anime'
        ? (data.items as AnimeRecommendationItem[]).map(animeCard)
        : (data.items as ScreenRecommendationItem[]).map((it) => screenCard(it, kind as 'movie' | 'tv'));
  }

  onMount(load);
</script>

<ResultsGrid
  {loading}
  {error}
  empty={cards.length === 0}
  count={cards.length}
  emptyMessage={missing
    ? `Rate or complete at least ${missing.need} ${inSentence(title)} to unlock personalized recommendations (${missing.have}/${missing.need}).`
    : `No personalized ${inSentence(title)} recommendations found yet.`}
  emptyActionLabel="Browse Discover"
  on:retry={load}
  on:emptyAction={() => dispatch('discover')}
>
  {#each cards as card, i (i)}
    <MediaCard {...card} />
  {/each}
</ResultsGrid>
