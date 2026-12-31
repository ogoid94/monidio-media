<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ScoreVotes from './ScoreVotes.svelte';

  /** The score of one site, linking to the title there when the address is known. */
  export let provider: 'tmdb' | 'imdb' | 'mal' | 'anilist';
  export let url: string | null | undefined = null;
  export let score: number | null | undefined = null;
  export let votes: number | null | undefined = null;

  const STYLES = {
    tmdb: { icon: 'w-7 h-5', hover: 'hover:!border-cyan-400/50' },
    imdb: { icon: 'w-10 h-5', hover: 'hover:!border-amber-400/50' },
    mal: { icon: 'w-5 h-5', hover: 'hover:!border-accent-400/50' },
    anilist: { icon: 'w-5 h-5', hover: 'hover:!border-sky-400/50' }
  };

  $: text =
    score == null
      ? 'N/A'
      : provider === 'anilist'
        ? `${score}%`
        : `★ ${score.toFixed(provider === 'mal' ? 2 : 1)}`;
</script>

{#if url || score != null}
  <svelte:element
    this={url ? 'a' : 'span'}
    href={url || undefined}
    target={url ? '_blank' : undefined}
    rel={url ? 'noopener noreferrer' : undefined}
    class="glass-control {url ? STYLES[provider].hover : ''}"
  >
    <span class="score-logo"><Icon name={provider} className="{STYLES[provider].icon} shrink-0" /></span>
    <span class="font-bold text-white">{text}</span>
    <ScoreVotes {votes} />
  </svelte:element>
{/if}
