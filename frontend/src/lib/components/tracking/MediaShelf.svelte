<script lang="ts">
  import type { ComponentProps } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import Rail from '$lib/components/ui/Rail.svelte';
  import MediaCard from './MediaCard.svelte';

  /** A titled row of poster cards that scrolls sideways. */
  export let title: string;
  export let href: string;
  export let cards: ComponentProps<typeof MediaCard>[];
  export let loading = false;

  const CARD = 'max-sm:cover-half sm:w-[160px] md:w-[clamp(210px,12vw,290px)] shrink-0';
</script>

{#if loading || cards.length > 0}
  <div class="space-y-3 md:space-y-4">
    <h2>
      <a {href} class="section-link">
        {title} <Icon name="chevron-right" className="section-link-arrow" />
      </a>
    </h2>

    {#if loading}
      <div class="flex gap-3 md:gap-4 overflow-hidden animate-pulse">
        {#each Array(12) as _}
          <div class="{CARD} aspect-[2/3] rounded-[6px] bg-white/[0.06]"></div>
        {/each}
      </div>
    {:else}
      <Rail label={title}>
        {#each cards as card, i (i)}
          <div class="{CARD} flex">
            <MediaCard {...card} />
          </div>
        {/each}
      </Rail>
    {/if}
  </div>
{/if}
