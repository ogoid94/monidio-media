<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { KINDS, tmdbImageUrl, type MediaKind } from '$lib/utils/media';
  import BoxCover from './BoxCover.svelte';

  /** Picture of a title in a wide frame: its backdrop, or the whole poster on a blurred copy of
   * itself when it has none. Fills its parent, which needs `relative overflow-hidden`. */
  export let item: { backdrop_path?: string | null; poster_path?: string | null; title: string };
  export let kind: MediaKind;
  export let imageClass = '';

  let failed: string[] = [];
  $: wide = tmdbImageUrl(item.backdrop_path, 'w780');
  $: poster = tmdbImageUrl(item.poster_path, 'w300');
</script>

{#if wide && !failed.includes(wide)}
  <img
    src={wide}
    alt=""
    loading="lazy"
    decoding="async"
    referrerpolicy="no-referrer"
    on:error={() => (failed = [...failed, wide ?? ''])}
    class="w-full h-full object-cover {imageClass}"
  />
{:else if poster && !failed.includes(poster)}
  <BoxCover
    url={poster}
    alt=""
    {imageClass}
    on:error={() => (failed = [...failed, poster ?? ''])}
  />
{:else}
  <div class="w-full h-full flex items-center justify-center text-slate-500">
    <Icon name={KINDS[kind].icon} className="w-8 h-8" />
  </div>
{/if}
