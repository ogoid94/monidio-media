<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let you: number | null | undefined = null;
  export let tmdb: number | null | undefined = null;
  export let imdb: number | null | undefined = null;
  export let mal: number | null | undefined = null;
  export let anilist: number | null | undefined = null;
  export let small = false;

  $: badges = [
    { id: 'tmdb', name: 'TMDB score', icon: 'w-10 h-4', text: tmdb != null ? `★ ${tmdb.toFixed(1)}` : '' },
    { id: 'imdb', name: 'IMDb score', icon: 'w-10 h-4', text: imdb != null ? `★ ${imdb.toFixed(1)}` : '' },
    { id: 'mal', name: 'MAL score', icon: 'w-5 h-5', text: mal != null ? `★ ${mal.toFixed(2)}` : '' },
    { id: 'anilist', name: 'AniList score', icon: 'w-5 h-5', text: anilist != null ? `${anilist}%` : '' }
  ].filter((b) => b.text);
  $: badgeClass = `${small ? 'meta-chip' : 'glass-control !h-8 !px-2.5'} text-slate-100 font-semibold`;
</script>

{#if you != null}
  <span class={badgeClass} title="Your rating">You ★ {you}</span>
{/if}
{#each badges as badge (badge.id)}
  <span class={badgeClass} title={badge.name}>
    <Icon name={badge.id} className="{badge.icon} shrink-0" />
    <span>{badge.text}</span>
  </span>
{/each}
