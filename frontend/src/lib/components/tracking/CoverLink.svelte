<script lang="ts">
  import { mediaHref, type MediaKind } from '$lib/utils/media';
  import Cover from './Cover.svelte';

  /** Only the cover of a title, as a link, for rows where the cover says enough. */
  export let item: Parameters<typeof mediaHref>[0] & {
    kind: MediaKind;
    title: string;
    poster_path?: string | null;
  };
  /** Said after the title, such as "up to date". */
  export let note = '';
  export let className = 'w-[92px] md:w-28';
</script>

<a
  href={mediaHref(item)}
  title={item.title}
  class="group block shrink-0 rounded-[6px] outline-none focus-visible:ring-2 focus-visible:ring-accent-400 {className}"
>
  <Cover
    path={item.poster_path}
    kind={item.kind}
    name={item.title}
    size="w300"
    className="w-full aspect-[2/3] rounded-[6px] !border-0"
    imageClass="transition-transform duration-500 group-hover:scale-[1.04]"
  />
  <span class="sr-only">{item.title}{note ? `, ${note}` : ''}</span>
</a>
