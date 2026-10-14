<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type AnimeCardItem } from '$lib/api';

  let items: AnimeCardItem[] = [];
  let nextCursor: string | null = null;
  let loading = false;
  let error: string | null = null;

  let q = '';
  let season = '';
  let seasonYear = '';
  let format = '';
  let sort: 'popularity' | 'anilist_score' | 'mal_score' | 'mal_members' | 'season_year' = 'popularity';

  async function fetchCatalog(reset = false) {
    loading = true;
    error = null;
    if (reset) {
      items = [];
      nextCursor = null;
    }

    const { data, error: apiErr } = await api.GET('/api/v1/anime', {
      params: {
        query: {
          q: q.trim() || undefined,
          season: season || undefined,
          season_year: seasonYear ? Number(seasonYear) : undefined,
          format: format || undefined,
          sort,
          limit: 24,
          cursor: reset ? undefined : (nextCursor ?? undefined)
        }
      }
    });

    if (apiErr || !data) {
      error = 'Failed to load anime catalog.';
    } else {
      items = reset ? data.items : [...items, ...data.items];
      nextCursor = data.next_cursor ?? null;
    }
    loading = false;
  }

  onMount(() => {
    fetchCatalog(true);
  });
</script>

<svelte:head>
  <title>Anime — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Anime</h1>
    <p class="text-sm text-neutral-400 mt-1">
      Browse the AniList & MAL catalog.
    </p>
  </div>

  <!-- Filter Panel -->
  <form
    on:submit|preventDefault={() => fetchCatalog(true)}
    class="p-4 rounded-xl bg-neutral-900 border border-neutral-800 grid grid-cols-1 sm:grid-cols-2 md:grid-cols-6 gap-3"
  >
    <div class="sm:col-span-2">
      <label for="anime-search" class="block text-xs font-medium text-neutral-400 mb-1">Search Title</label>
      <input
        id="anime-search"
        type="search"
        bind:value={q}
        placeholder="English or Romaji title..."
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
      />
    </div>

    <div>
      <label for="anime-season" class="block text-xs font-medium text-neutral-400 mb-1">Season</label>
      <select
        id="anime-season"
        bind:value={season}
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
      >
        <option value="">All Seasons</option>
        <option value="WINTER">Winter</option>
        <option value="SPRING">Spring</option>
        <option value="SUMMER">Summer</option>
        <option value="FALL">Fall</option>
      </select>
    </div>

    <div>
      <label for="anime-year" class="block text-xs font-medium text-neutral-400 mb-1">Year</label>
      <input
        id="anime-year"
        type="number"
        min="1960"
        max="2100"
        bind:value={seasonYear}
        placeholder="e.g. 2025"
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
      />
    </div>

    <div>
      <label for="anime-format" class="block text-xs font-medium text-neutral-400 mb-1">Format</label>
      <select
        id="anime-format"
        bind:value={format}
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
      >
        <option value="">All Formats</option>
        <option value="TV">TV</option>
        <option value="MOVIE">Movie</option>
        <option value="OVA">OVA</option>
        <option value="ONA">ONA</option>
        <option value="SPECIAL">Special</option>
      </select>
    </div>

    <div>
      <label for="anime-sort" class="block text-xs font-medium text-neutral-400 mb-1">Sort By</label>
      <select
        id="anime-sort"
        bind:value={sort}
        on:change={() => fetchCatalog(true)}
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
      >
        <option value="popularity">AniList Popularity</option>
        <option value="mal_members">MAL Members</option>
        <option value="mal_score">MAL Score</option>
        <option value="anilist_score">AniList Score</option>
        <option value="season_year">Release Year</option>
      </select>
    </div>

    <div class="sm:col-span-2 md:col-span-6 flex justify-end">
      <button
        type="submit"
        class="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold text-white"
      >
        Apply Filters
      </button>
    </div>
  </form>

  {#if error}
    <div class="p-4 rounded-xl bg-rose-950/30 border border-rose-800/50 text-xs text-rose-300">
      {error}
    </div>
  {/if}

  <!-- Media Grid -->
  {#if items.length > 0}
    <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
      {#each items as item (item.anilist_id)}
        <a
          href="/anime/{item.anilist_id}"
          class="group rounded-xl bg-neutral-900 border border-neutral-800 overflow-hidden hover:border-indigo-500/50 transition-colors flex flex-col"
        >
          <div class="aspect-[2/3] bg-neutral-950 relative overflow-hidden">
            {#if item.cover_image}
              <img
                src={item.cover_image}
                alt={item.display_title}
                loading="lazy"
                class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-200"
              />
            {:else}
              <div class="w-full h-full flex items-center justify-center text-xs text-neutral-600">
                No Cover
              </div>
            {/if}
            {#if item.is_adult}
              <span class="absolute top-2 left-2 px-1.5 py-0.5 rounded bg-rose-600 text-[10px] font-bold text-white">
                18+
              </span>
            {/if}
          </div>

          <div class="p-3 flex-1 flex flex-col justify-between space-y-2">
            <div>
              <h3 class="text-xs font-semibold text-neutral-100 line-clamp-2 group-hover:text-indigo-400">
                {item.display_title}
              </h3>
              <p class="text-[11px] text-neutral-400 mt-0.5">
                {item.format ?? 'ANIME'} · {item.season_year ?? 'TBA'}
              </p>
            </div>

            <div class="flex items-center justify-between text-[11px] text-neutral-300 pt-1 border-t border-neutral-800/80">
              <span title="AniList Score">
                AL: {item.anilist_average_score != null ? `${(item.anilist_average_score / 10).toFixed(1)}` : '—'}
              </span>
              <span title="MyAnimeList Score">
                MAL: {item.mal_score != null ? item.mal_score.toFixed(2) : '—'}
              </span>
            </div>
          </div>
        </a>
      {/each}
    </div>
  {:else if !loading}
    <div class="p-8 rounded-xl bg-neutral-900 border border-neutral-800 text-center">
      <p class="text-neutral-400 text-sm">
        No anime entries found. Run the AniList Ingest job in Admin to populate the catalog.
      </p>
    </div>
  {/if}

  {#if nextCursor}
    <div class="flex justify-center pt-4">
      <button
        type="button"
        disabled={loading}
        on:click={() => fetchCatalog(false)}
        class="px-5 py-2.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 disabled:opacity-50 text-xs font-semibold text-neutral-200"
      >
        {loading ? 'Loading...' : 'Load More'}
      </button>
    </div>
  {/if}
</section>
