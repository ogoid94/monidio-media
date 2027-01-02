<script lang="ts">
  import { createEventDispatcher, onDestroy } from 'svelte';
  import { api } from '$lib/api';
  import { visibleKinds } from '$lib/stores/preferences';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { toast } from '$lib/stores/toast';
  import { runAction } from '$lib/utils/action';
  import { formatYear } from '$lib/utils/dates';
  import { kindLabel } from '$lib/utils/media';
  import Cover from '../Cover.svelte';
  import { searchAsYouType, type SearchCard } from '$lib/utils/titleSearch';

  /** Search box that adds a title to a list. */
  export let listId: string;
  export let existingIds: Set<string>;

  const dispatch = createEventDispatcher<{ added: void }>();

  let query = '';
  let results: SearchCard[] = [];
  let searching = false;
  let open = false;
  let addingKey: string | null = null;
  let cancelSearch = () => {};
  let container: HTMLElement | null = null;

  const providerId = (card: SearchCard) =>
    'externalId' in card ? card.externalId : 'anilistId' in card ? card.anilistId : card.tmdbId;
  const keyOf = (card: SearchCard) => `${card.kind}:${providerId(card)}`;

  function handleInput() {
    cancelSearch();
    const q = query.trim();
    if (q.length < 2) {
      results = [];
      searching = false;
      return;
    }
    open = true;
    searching = true;
    cancelSearch = searchAsYouType($visibleKinds, q, 3, (cards, isSearching) => {
      results = cards;
      searching = isSearching;
    });
  }

  /** The app's own id of a title; asking for its details creates it when needed. */
  async function resolveMediaId(card: SearchCard): Promise<string | null> {
    if ('mediaId' in card && card.mediaId) return card.mediaId;
    const detail = await fetchDetail(card);
    return detail.data?.media_id ?? null;
  }

  function fetchDetail(card: SearchCard) {
    if ('externalId' in card) {
      const params = { path: { external_id: card.externalId } };
      if (card.kind === 'book') return api.GET('/api/v1/books/{external_id}', { params });
      return card.kind === 'boardgame'
        ? api.GET('/api/v1/boardgames/{external_id}', { params })
        : api.GET('/api/v1/games/{external_id}', { params });
    }
    if ('anilistId' in card) {
      return api.GET('/api/v1/anime/{anilist_id}', {
        params: { path: { anilist_id: card.anilistId } }
      });
    }
    const params = { path: { tmdb_id: card.tmdbId ?? 0 } };
    return card.kind === 'movie'
      ? api.GET('/api/v1/movies/{tmdb_id}', { params })
      : api.GET('/api/v1/tv/{tmdb_id}', { params });
  }

  async function add(hit: SearchCard) {
    if (addingKey) return;
    addingKey = keyOf(hit);
    const mediaId = await resolveMediaId(hit).catch(() => null);
    if (!mediaId) {
      toast.error(`Could not add "${hit.title}" to this list.`);
    } else if (existingIds.has(mediaId)) {
      toast.info(`"${hit.title}" is already in this list.`);
    } else {
      const added = await runAction(
        api.POST('/api/v1/lists/{list_id}/items', {
          params: { path: { list_id: listId } },
          body: { media_id: mediaId }
        }),
        `Failed to add "${hit.title}"`
      );
      if (added) {
        toast.success(`Added "${hit.title}" to list.`);
        query = '';
        results = [];
        open = false;
        dispatch('added');
      }
    }
    addingKey = null;
  }

  function handleWindowPointerDown(e: PointerEvent) {
    if (open && container && !container.contains(e.target as Node)) open = false;
  }

  function handleWindowKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') open = false;
  }

  onDestroy(() => cancelSearch());
</script>

<svelte:window on:pointerdown={handleWindowPointerDown} on:keydown={handleWindowKeydown} />

<div bind:this={container} class="relative pt-1">
  <div class="relative">
    <input
      type="text"
      bind:value={query}
      on:input={handleInput}
      on:focus={() => query.trim().length >= 2 && (open = true)}
      placeholder="Add a title to this list..."
      aria-label="Add title to list"
      class="glass-input w-full pl-8"
    />
    <span class="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
      <Icon name="plus" className="w-3.5 h-3.5" />
    </span>
  </div>

  {#if open && query.trim().length >= 2}
    <div class="glass-popover absolute left-0 right-0 top-full mt-1.5 z-40 max-h-72 overflow-y-auto p-1.5 space-y-1">
      {#if results.length === 0}
        <div class="p-3 text-xs text-slate-400 text-center">
          {searching ? 'Searching...' : 'No matching titles found.'}
        </div>
      {:else}
        {#each results as hit (keyOf(hit))}
          <button
            type="button"
            disabled={addingKey === keyOf(hit)}
            on:click={() => add(hit)}
            class="w-full text-left flex items-center justify-between gap-2.5 p-2 squircle outline-none hover:bg-white/[0.05] focus-visible:bg-white/[0.08]"
          >
            <span class="flex items-center gap-2.5 min-w-0">
              <Cover path={hit.posterPath} kind={hit.kind} className="w-7 h-10 rounded-[5px]" />
              <span class="min-w-0">
                <span class="block text-xs font-semibold text-slate-100 truncate">{hit.title}</span>
                <span class="block text-[10px] text-slate-400">{hit.releaseYear == null
                    ? ''
                    : `${formatYear(hit.releaseYear)} · `}{kindLabel(hit.kind)}</span>
              </span>
            </span>
            <span class="glass-control !h-7 !px-2.5 !text-[11px] shrink-0">
              {addingKey === keyOf(hit) ? 'Adding...' : '+ Add'}
            </span>
          </button>
        {/each}
      {/if}
    </div>
  {/if}
</div>
