<script lang="ts">
  import type { ComponentProps } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import MediaCard from './MediaCard.svelte';

  /** A titled row of poster cards that scrolls sideways. */
  export let title: string;
  export let href: string;
  export let cards: ComponentProps<typeof MediaCard>[];
  export let loading = false;

  const CARD = 'w-[155px] sm:w-[170px] md:w-[180px] shrink-0';
  let shelf: HTMLDivElement | undefined;

  const scroll = (direction: -1 | 1) =>
    shelf?.scrollBy({ left: direction * shelf.clientWidth * 0.8, behavior: 'smooth' });
</script>

{#if loading || cards.length > 0}
  <div class="space-y-4">
    <div class="flex items-center justify-between gap-3">
      <h2>
        <a {href} class="section-link">
          {title} <Icon name="chevron-right" className="section-link-arrow" />
        </a>
      </h2>
      <div class="hidden md:flex items-center gap-1">
        <button
          type="button"
          on:click={() => scroll(-1)}
          aria-label="Scroll {title} left"
          class="shelf-arrow"
        >
          <Icon name="chevron-left" className="w-4 h-4" />
        </button>
        <button
          type="button"
          on:click={() => scroll(1)}
          aria-label="Scroll {title} right"
          class="shelf-arrow"
        >
          <Icon name="chevron-right" className="w-4 h-4" />
        </button>
      </div>
    </div>

    {#if loading}
      <div class="flex gap-4 overflow-hidden animate-pulse">
        {#each Array(7) as _}
          <div class="{CARD} aspect-[2/3] rounded-[6px] bg-white/[0.06]"></div>
        {/each}
      </div>
    {:else}
      <div
        bind:this={shelf}
        class="flex gap-4 overflow-x-auto no-scrollbar snap-x snap-mandatory scroll-smooth pb-2"
      >
        {#each cards as card, i (i)}
          <div class="{CARD} snap-start flex">
            <MediaCard {...card} />
          </div>
        {/each}
      </div>
    {/if}
  </div>
{/if}
