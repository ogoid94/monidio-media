<script lang="ts">
  import Score from './Score.svelte';

  /** The score of one site, linking to the title there when the address is known. */
  export let provider: 'tmdb' | 'imdb' | 'mal' | 'anilist';
  export let url: string | null | undefined = null;
  export let score: number | null | undefined = null;
  export let votes: number | null | undefined = null;

  const SITES = {
    tmdb: { name: 'TMDB', icon: 'w-7 h-5' },
    imdb: { name: 'IMDb', icon: 'w-9 h-[18px]' },
    mal: { name: 'MyAnimeList', icon: 'w-6 h-6' },
    anilist: { name: 'AniList', icon: 'w-6 h-6' }
  };

  $: text =
    score == null
      ? 'N/A'
      : provider === 'anilist'
        ? `${score}%`
        : score.toFixed(provider === 'mal' ? 2 : 1);
</script>

{#if url || score != null}
  <Score
    name={SITES[provider].name}
    icon={provider}
    iconClass={SITES[provider].icon}
    {text}
    {votes}
    {url}
  />
{/if}
