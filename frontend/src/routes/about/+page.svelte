<script lang="ts">
  import { CHANGES } from '$lib/changes';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import PageTop from '$lib/components/ui/PageTop.svelte';

  const SOURCES = [
    { name: 'TMDB', icon: 'tmdb', use: 'Movies, TV and pictures', url: 'https://www.themoviedb.org' },
    { name: 'IMDb', icon: 'imdb', use: 'Ratings', url: 'https://www.imdb.com' },
    { name: 'AniList', icon: 'anilist', use: 'Anime and air dates', url: 'https://anilist.co' },
    { name: 'MyAnimeList', icon: 'mal', use: 'Anime scores', url: 'https://myanimelist.net' },
    { name: 'Open Library', icon: 'book', use: 'Books, by the Internet Archive', url: 'https://openlibrary.org' },
    { name: 'BoardGameGeek', icon: 'dice', use: 'Board games, from a file', url: 'https://boardgamegeek.com' },
    { name: 'IGDB', icon: 'gamepad', use: 'Video games', url: 'https://www.igdb.com' }
  ];
  const SHORTCUTS = [
    { keys: '⌘K or Ctrl+K', text: 'Search' },
    { keys: '↑ ↓', text: 'Move through the results' },
    { keys: 'Enter', text: 'Open the result' },
    { keys: 'Esc', text: 'Close search and menus' }
  ];
  const FIRST = 3;

  let all = false;
  $: changes = all ? CHANGES : CHANGES.slice(0, FIRST);
  const formatDay = (day: string) =>
    new Date(`${day}T12:00`).toLocaleDateString(undefined, {
      day: 'numeric',
      month: 'long',
      year: 'numeric'
    });
</script>

<svelte:head>
  <title>About - Monidio Media</title>
</svelte:head>

<section class="space-y-9">
  <div>
    <PageTop title="About" />
    <p class="mt-1 text-sm text-slate-400">Monidio Media, version {__APP_VERSION__}</p>
  </div>

  <section class="space-y-3">
    <h2 class="text-base font-bold text-white">Where the data comes from</h2>
    <div class="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-2.5">
      {#each SOURCES as source (source.name)}
        <a
          href={source.url}
          target="_blank"
          rel="noopener noreferrer"
          class="soft-tile p-4 block outline-none transition-opacity hover:opacity-80 focus-visible:ring-2 focus-visible:ring-accent-400/50"
        >
          <span class="flex h-7 items-center text-slate-200">
            <Icon name={source.icon} className="h-6 w-auto max-w-[3.5rem]" />
          </span>
          <span class="mt-3 block text-sm font-semibold text-white">{source.name}</span>
          <span class="block text-xs text-slate-400">{source.use}</span>
        </a>
      {/each}
    </div>
    <div class="space-y-1 text-xs text-slate-400 max-w-3xl">
      <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
      <p>Information courtesy of IMDb (https://www.imdb.com). Used with permission.</p>
    </div>
  </section>

  <div class="grid grid-cols-1 items-start gap-x-12 gap-y-9 lg:grid-cols-[minmax(0,1fr)_22rem]">
    <section>
      <h2 class="text-base font-bold text-white mb-1">What is new</h2>
      {#each changes as change (change.version)}
        <article class="line-row !items-start !gap-4">
          <p class="w-12 shrink-0 font-semibold text-accent-400">{change.version}</p>
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-baseline justify-between gap-x-4">
              <h3 class="font-semibold text-white">{change.title}</h3>
              <time datetime={change.date} class="text-xs text-slate-400">{formatDay(change.date)}</time>
            </div>
            <ul class="mt-1 space-y-0.5 text-slate-300">
              {#each change.points as point (point)}<li>{point}</li>{/each}
            </ul>
          </div>
        </article>
      {/each}
      <button type="button" class="glass-control mt-4" aria-expanded={all} on:click={() => (all = !all)}>
        {all ? 'Fewer versions' : 'All versions'}
      </button>
    </section>

    <section class="hidden lg:block">
      <h2 class="text-base font-bold text-white mb-1">Keyboard</h2>
      {#each SHORTCUTS as shortcut (shortcut.text)}
        <div class="line-row justify-between">
          <span class="text-slate-300">{shortcut.text}</span>
          <kbd class="font-sans text-xs font-semibold text-slate-200">{shortcut.keys}</kbd>
        </div>
      {/each}
    </section>
  </div>
</section>
