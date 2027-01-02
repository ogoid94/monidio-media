<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { KINDS, tmdbImageUrl, type MediaKind } from '$lib/utils/media';

  /** Small cover of a title. When there is none or it can't be loaded, the `name` stands in its
   * place, or without a name the icon of its section. */
  export let path: string | null | undefined;
  export let kind: MediaKind;
  export let size: 'w200' | 'w300' | 'w500' = 'w200';
  export let alt = '';
  /** The title, for places that don't show it beside the cover. */
  export let name = '';
  /** Width, height and corners. */
  export let className = 'w-12 h-16 squircle';
  export let imageClass = '';

  let failedUrl: string | null = null;
  $: url = tmdbImageUrl(path, size);
</script>

<div
  class="shrink-0 flex items-center justify-center overflow-hidden bg-[#181213] border border-white/10 {className}"
>
  {#if url && url !== failedUrl}
    <img
      src={url}
      {alt}
      loading="lazy"
      referrerpolicy="no-referrer"
      on:error={() => (failedUrl = url)}
      class="w-full h-full object-cover {imageClass}"
    />
  {:else if name}
    <span class="cover-name">{name}</span>
  {:else}
    <Icon name={KINDS[kind].icon} className="w-2/5 h-auto max-w-6 text-slate-500" />
  {/if}
</div>
