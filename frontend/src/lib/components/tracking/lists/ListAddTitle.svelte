<script lang="ts">
  import { createEventDispatcher, onDestroy } from 'svelte';
  import { api, type ScreenCardItem } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { toast } from '$lib/stores/toast';
  import { runAction } from '$lib/utils/action';
  import { tmdbImageUrl, type MediaKind } from '$lib/utils/media';

  /** Search box that adds a title to a list. */
  export let listId: string;
  export let existingIds: Set<string>;

  const dispatch = createEventDispatcher<{ added: void }>();

  interface SearchHit {
    key: string;
    kind: MediaKind;
    title: string;
    year: number | null;
    poster: string | null;
    externalId: number;
    mediaId: string | null;
  }
  let query = '';
  let results: SearchHit[] = [];
  let searching = false;
  let open = false;
  let addingKey: string | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let container: HTMLElement | null = null;

  function handleInput() {
    if (timer) clearTimeout(timer);
    const q = query.trim();
    if (q.length < 2) {
      results = [];
      searching = false;
      return;
    }
    open = true;
    timer = setTimeout(() => {
      void runSearch(q);
    }, 250);
  }

  async function runSearch(q: string) {
    searching = true;
    try {
      const [movRes, tvRes, aniRes] = await Promise.all([
        api.GET('/api/v1/movies', { params: { query: { mode: 'search', q } } }),
        api.GET('/api/v1/tv', { params: { query: { mode: 'search', q } } }),
        api.GET('/api/v1/anime', { params: { query: { q, limit: 4 } } })
      ]);
      const screenHit =
        (kind: 'movie' | 'tv') =>
        (m: ScreenCardItem): SearchHit => ({
          key: `${kind}:${m.tmdb_id}`,
          kind,
          title: m.title,
          year: m.release_year ?? null,
          poster: tmdbImageUrl(m.poster_path, 'w200'),
          externalId: m.tmdb_id ?? 0,
          mediaId: null
        });
      results = [
        ...(movRes.data?.items ?? []).slice(0, 3).map(screenHit('movie')),
        ...(tvRes.data?.items ?? []).slice(0, 3).map(screenHit('tv')),
        ...(aniRes.data?.items ?? []).slice(0, 3).map(
          (a): SearchHit => ({
            key: `anime:${a.anilist_id}`,
            kind: 'anime',
            title: a.display_title,
            year: a.season_year ?? null,
            poster: a.cover_image ?? null,
            externalId: a.anilist_id,
            mediaId: a.media_id ?? null
          })
        )
      ];
    } catch {
      results = [];
    } finally {
      searching = false;
    }
  }

  /** The app's own id of a title; asking for its details creates it when needed. */
  async function resolveMediaId({ kind, externalId, mediaId }: SearchHit): Promise<string | null> {
    if (mediaId) return mediaId;
    const { data } =
      kind === 'movie'
        ? await api.GET('/api/v1/movies/{tmdb_id}', { params: { path: { tmdb_id: externalId } } })
        : kind === 'tv'
          ? await api.GET('/api/v1/tv/{tmdb_id}', { params: { path: { tmdb_id: externalId } } })
          : await api.GET('/api/v1/anime/{anilist_id}', {
              params: { path: { anilist_id: externalId } }
            });
    return data?.media_id ?? null;
  }

  async function add(hit: SearchHit) {
    if (addingKey) return;
    addingKey = hit.key;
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

  onDestroy(() => {
    if (timer) clearTimeout(timer);
  });
</script>

<svelte:window on:pointerdown={handleWindowPointerDown} />

<div bind:this={container} class="relative pt-1">
  <div class="relative">
    <input
      type="text"
      bind:value={query}
      on:input={handleInput}
      on:focus={() => query.trim().length >= 2 && (open = true)}
      placeholder="Add a movie, TV show, or anime to this list..."
      aria-label="Add title to list"
      class="glass-input w-full pl-8"
    />
    <span class="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-500 pointer-events-none">
      <Icon name="plus" className="w-3.5 h-3.5" />
    </span>
  </div>

  {#if open && query.trim().length >= 2}
    <div class="glass-popover absolute left-0 right-0 top-full mt-1.5 z-40 max-h-72 overflow-y-auto p-1.5 space-y-1">
      {#if searching}
        <div class="p-3 text-xs text-slate-400 text-center">Searching...</div>
      {:else if results.length === 0}
        <div class="p-3 text-xs text-slate-400 text-center">No matching titles found.</div>
      {:else}
        {#each results as hit (hit.key)}
          <div class="flex items-center justify-between gap-2.5 p-2 rounded-[8px] hover:bg-white/[0.05]">
            <div class="flex items-center gap-2.5 min-w-0">
              {#if hit.poster}
                <img src={hit.poster} alt="" class="w-7 h-10 rounded-[5px] object-cover border border-white/10 shrink-0" loading="lazy" />
              {:else}
                <div class="w-7 h-10 rounded-[5px] bg-[#080a12] border border-white/10 shrink-0"></div>
              {/if}
              <div class="min-w-0">
                <p class="text-xs font-semibold text-slate-100 truncate">{hit.title}</p>
                <p class="text-[10px] font-mono text-slate-400">{hit.year ?? 'TBA'} · {hit.kind.toUpperCase()}</p>
              </div>
            </div>
            <button
              type="button"
              disabled={addingKey === hit.key}
              on:click={() => add(hit)}
              class="glass-control !h-7 !px-2.5 !text-[11px] shrink-0"
            >
              {addingKey === hit.key ? 'Adding...' : '+ Add'}
            </button>
          </div>
        {/each}
      {/if}
    </div>
  {/if}
</div>
