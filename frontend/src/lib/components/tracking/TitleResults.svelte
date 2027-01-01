<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api, type TitleCardItem } from '$lib/api';
  import type { paths } from '$lib/api';
  import ResultsGrid from '$lib/components/ui/ResultsGrid.svelte';
  import { titleResults } from '$lib/stores/discoverState';
  import { errorDetail } from '$lib/utils/action';
  import { titleCard } from '$lib/utils/cards';
  import type { TitleKind } from '$lib/utils/media';
  import MediaCard from './MediaCard.svelte';

  type Query<P extends '/api/v1/books' | '/api/v1/boardgames' | '/api/v1/games'> = NonNullable<
    paths[P]['get']['parameters']['query']
  >;

  /** Search or browse results of books, board games or video games. Loads its own data. */
  export let kind: TitleKind;
  /** Filters for the API; a change loads the results again. */
  export let query: Query<'/api/v1/books'> | Query<'/api/v1/boardgames'> | Query<'/api/v1/games'>;
  export let emptyMessage: string;
  export let emptySubMessage: string | null = null;
  export let emptyActionLabel: string | null = null;
  /** Number the cards, for trending lists. */
  export let ranked = false;

  const dispatch = createEventDispatcher<{ emptyAction: void }>();

  let items: TitleCardItem[] = [];
  let cursor: string | null = null;
  let loading = false;
  let loadingMore = false;
  let error: string | null = null;
  let activeRequestId = 0;

  $: key = JSON.stringify(query);
  $: open(key);

  function open(newKey: string) {
    const saved = titleResults[kind];
    if (saved?.key === newKey && saved.items.length > 0) {
      // Back from a detail page: show the same results at once
      activeRequestId += 1;
      ({ items, cursor } = saved);
      loading = false;
      error = null;
    } else {
      void load(true);
    }
  }

  function request(next: string | undefined) {
    const params = { query: { ...query, cursor: next } };
    if (kind === 'book') {
      return api.GET('/api/v1/books', { params: params as { query: Query<'/api/v1/books'> } });
    }
    return kind === 'boardgame'
      ? api.GET('/api/v1/boardgames', { params: params as { query: Query<'/api/v1/boardgames'> } })
      : api.GET('/api/v1/games', { params: params as { query: Query<'/api/v1/games'> } });
  }

  async function load(reset: boolean) {
    const reqId = ++activeRequestId;
    const requestKey = key;
    loading = reset;
    loadingMore = !reset;
    error = null;
    const { data, error: failure } = await request(reset ? undefined : (cursor ?? undefined)).catch(
      () => ({ data: undefined, error: undefined })
    );
    if (reqId !== activeRequestId) return;
    loading = false;
    loadingMore = false;
    if (!data) {
      if (reset) items = [];
      error = errorDetail(failure) ?? 'Failed to load the titles.';
      return;
    }
    const seen = new Set(reset ? [] : items.map((i) => i.external_id));
    const added = (data.items ?? []).filter((i) => !seen.has(i.external_id));
    items = reset ? added : [...items, ...added];
    cursor = data.next_cursor ?? null;
    titleResults[kind] = { key: requestKey, items, cursor };
  }
</script>

<ResultsGrid
  {loading}
  {loadingMore}
  {error}
  empty={items.length === 0}
  count={items.length}
  {emptyMessage}
  {emptySubMessage}
  {emptyActionLabel}
  hasMore={cursor !== null}
  square={kind === 'boardgame'}
  on:retry={() => load(true)}
  on:loadMore={() => load(false)}
  on:emptyAction={() => dispatch('emptyAction')}
>
  {#each items as item, i (item.external_id)}
    <MediaCard {...titleCard(item)} rank={ranked ? i + 1 : null} square={kind === 'boardgame'} />
  {/each}
</ResultsGrid>
