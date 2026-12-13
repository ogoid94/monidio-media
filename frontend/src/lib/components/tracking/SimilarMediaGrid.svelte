<script lang="ts">
  import MediaCard from '$lib/components/tracking/MediaCard.svelte';

  export let items: any[] = [];
  export let kind: 'movie' | 'tv' | 'anime';
  export let title = 'More Like This';

  $: countNoun =
    kind === 'movie'
      ? items.length === 1
        ? 'movie'
        : 'movies'
      : kind === 'tv'
        ? items.length === 1
          ? 'show'
          : 'shows'
        : items.length === 1
          ? 'anime'
          : 'anime';
</script>

{#if items && items.length > 0}
  <div class="space-y-4">
    <div class="flex items-center justify-between">
      <h2 class="text-lg font-semibold text-white">{title}</h2>
      <span class="text-xs text-slate-400 font-mono">{items.length} {countNoun}</span>
    </div>
    <div class="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-4">
      {#each items as item (item.tmdb_id || item.anilist_id || item.media_id)}
        {#if kind === 'anime'}
          <MediaCard
            kind="anime"
            mediaId={item.media_id}
            anilistId={item.anilist_id}
            title={item.display_title || item.title}
            releaseYear={item.season_year ?? item.release_year ?? null}
            posterPath={item.cover_image ?? item.poster_path ?? null}
            malScore={item.mal_score ?? null}
            anilistScore={item.anilist_average_score ?? null}
            status={item.library_status ?? null}
            isAdult={item.is_adult ?? false}
            airingStatus={item.status ?? null}
          />
        {:else}
          <MediaCard
            {kind}
            tmdbId={item.tmdb_id}
            title={item.title || item.name}
            releaseYear={item.release_year ?? null}
            releaseDate={item.release_date ?? item.first_air_date ?? null}
            isUnreleasedOverride={item.is_unreleased ?? null}
            posterPath={item.poster_path ?? null}
            tmdbRating={item.tmdb_vote_average ?? null}
            imdbRating={item.imdb_rating ?? null}
            status={item.library_status ?? null}
          />
        {/if}
      {/each}
    </div>
  </div>
{/if}
