<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let you: number | null | undefined = null;
  export let tmdb: number | null | undefined = null;
  export let imdb: number | null | undefined = null;
  export let mal: number | null | undefined = null;
  export let anilist: number | null | undefined = null;
  /** Without boxes, for rows in a list. */
  export let plain = false;

  $: badges = [
    { id: 'tmdb', name: 'TMDB score', icon: 'w-[22px] h-4', text: tmdb != null ? `★ ${tmdb.toFixed(1)}` : '' },
    { id: 'imdb', name: 'IMDb score', icon: 'w-8 h-4', text: imdb != null ? `★ ${imdb.toFixed(1)}` : '' },
    { id: 'mal', name: 'MAL score', icon: 'w-4 h-4', text: mal != null ? `★ ${mal.toFixed(2)}` : '' },
    { id: 'anilist', name: 'AniList score', icon: 'w-4 h-4', text: anilist != null ? `${anilist}%` : '' }
  ].filter((b) => b.text);
  $: badgeClass = plain
    ? 'inline-flex items-center gap-1.5 text-xs font-semibold text-slate-200 whitespace-nowrap'
    : 'glass-control !h-8 !px-2.5 text-slate-100 font-semibold';
</script>

{#if you != null}
  <span class={badgeClass} title="Your rating">You ★ {you}</span>
{/if}
{#each badges as badge (badge.id)}
  <span class={badgeClass} title={badge.name}>
    <span class="score-logo"><Icon name={badge.id} className="{badge.icon} shrink-0" /></span>
    <span>{badge.text}</span>
  </span>
{/each}
