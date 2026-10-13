<script lang="ts">
  import { currentUser } from '$lib/stores/auth';
</script>

<svelte:head>
  <title>Discover — Monidio Media</title>
</svelte:head>

<section class="space-y-6">
  <div>
    <h1 class="text-2xl md:text-3xl font-bold tracking-tight text-neutral-100">
      Welcome back{#if $currentUser?.display_name}, {$currentUser.display_name}{/if}
    </h1>
    <p class="text-sm text-neutral-400 mt-1">
      Track movies, television series, and anime with personal lists and syncing.
    </p>
  </div>

  <div class="grid grid-cols-1 md:grid-cols-3 gap-6">
    <a
      href="/anime"
      class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 hover:border-indigo-500/50 transition-colors group"
    >
      <div class="w-10 h-10 rounded-lg bg-indigo-600/20 text-indigo-400 flex items-center justify-center font-bold text-lg mb-4 group-hover:scale-105 transition-transform">
        A
      </div>
      <h3 class="text-lg font-semibold text-neutral-200 group-hover:text-white">Anime Catalog</h3>
      <p class="text-xs text-neutral-400 mt-2">
        Explore anime entries, seasonal trends, and manage your watchlist synced with AniList & MAL.
      </p>
    </a>

    <a
      href="/movies"
      class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 hover:border-indigo-500/50 transition-colors group"
    >
      <div class="w-10 h-10 rounded-lg bg-indigo-600/20 text-indigo-400 flex items-center justify-center font-bold text-lg mb-4 group-hover:scale-105 transition-transform">
        M
      </div>
      <h3 class="text-lg font-semibold text-neutral-200 group-hover:text-white">Movies</h3>
      <p class="text-xs text-neutral-400 mt-2">
        Browse cinematic releases, IMDb ratings, and manage movie watchlists.
      </p>
    </a>

    <a
      href="/tv"
      class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 hover:border-indigo-500/50 transition-colors group"
    >
      <div class="w-10 h-10 rounded-lg bg-indigo-600/20 text-indigo-400 flex items-center justify-center font-bold text-lg mb-4 group-hover:scale-105 transition-transform">
        T
      </div>
      <h3 class="text-lg font-semibold text-neutral-200 group-hover:text-white">TV Shows</h3>
      <p class="text-xs text-neutral-400 mt-2">
        Follow episode progression, season releases, and airing schedules.
      </p>
    </a>
  </div>
</section>
