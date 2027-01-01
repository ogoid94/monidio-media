<script lang="ts">
  import { toHeader } from '$lib/utils/toHeader';

  /** Title of a page with its tabs (default slot). On computers both stand in the header, on phones
   * at the top of the page. `actions` stands beside the title. */
  export let title: string;
</script>

<div use:toHeader class="page-top">
  <div class="flex items-center justify-between gap-3 md:contents">
    <h1 class="page-title">{title}</h1>
    {#if $$slots.actions}<div class="shrink-0 md:order-last"><slot name="actions" /></div>{/if}
  </div>
  <slot />
</div>
