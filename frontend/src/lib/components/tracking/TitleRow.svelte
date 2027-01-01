<script lang="ts">
  import type { MediaKind } from '$lib/utils/media';
  import Cover from './Cover.svelte';

  /** A title in a plain list: cover, name, and a line or more below it (default slot). */
  export let href: string;
  export let path: string | null | undefined;
  export let kind: MediaKind;
  export let title: string;
  /** Short text on the right. */
  export let note = '';
  export let coverClass = 'w-[46px]';
</script>

<a {href} class="group flex items-center gap-3.5 py-2 text-xs">
  <Cover {path} {kind} alt="" className="{coverClass} aspect-[2/3] rounded-[6px]" />
  <div class="min-w-0 flex-1">
    <p class="text-sm font-semibold text-slate-100 group-hover:text-accent-300 transition-colors line-clamp-2">
      {title}
    </p>
    <slot />
  </div>
  {#if note}<span class="text-slate-400 shrink-0">{note}</span>{/if}
</a>
