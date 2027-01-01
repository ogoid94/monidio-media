<script lang="ts">
  import { onMount } from 'svelte';
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** A row of cards that scrolls sideways. Fingers and touchpads move it freely; with a mouse,
   * arrows appear at the ends. Describes itself to screen readers with `label`. */
  export let label: string;
  /** Space between the cards. */
  export let gap = 'gap-3 md:gap-4';
  /** The row stands in a card, so it ends at the edges of that card instead of the page. */
  export let inset = false;

  let row: HTMLDivElement;
  let near = false;
  let canBack = false;
  let canForward = false;

  function measure() {
    if (!row) return;
    canBack = row.scrollLeft > 4;
    canForward = row.scrollWidth - row.clientWidth - row.scrollLeft > 4;
  }

  /** Moves by the cards that fit, and stops at the start of a card. */
  function page(direction: -1 | 1) {
    const edge = parseFloat(getComputedStyle(row).paddingLeft) || 0;
    const starts = [...row.children].map((card) => (card as HTMLElement).offsetLeft - edge);
    const target = row.scrollLeft + direction * (row.clientWidth - 2 * edge);
    const left =
      direction > 0
        ? (starts.filter((x) => x <= target && x > row.scrollLeft + 4).pop() ?? target)
        : (starts.find((x) => x >= target) ?? 0);
    row.scrollTo({ left, behavior: 'smooth' });
  }

  /** Once the row comes near the screen, all its pictures load, so none is missing in a swipe. */
  function loadPictures() {
    if (!near) return;
    for (const img of row.querySelectorAll<HTMLImageElement>('img[loading="lazy"]')) {
      img.loading = 'eager';
    }
  }

  onMount(() => {
    const sizes = new ResizeObserver(measure);
    sizes.observe(row);
    const cards = new MutationObserver(() => {
      measure();
      loadPictures();
    });
    cards.observe(row, { childList: true, subtree: true });
    const visible = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return;
        near = true;
        loadPictures();
        visible.disconnect();
      },
      { rootMargin: '300px 0px' }
    );
    visible.observe(row);
    return () => {
      sizes.disconnect();
      cards.disconnect();
      visible.disconnect();
    };
  });

</script>

<div class="rail-frame relative {inset ? 'rail-inset' : ''}">
  <div bind:this={row} on:scroll={measure} class="rail {gap}" role="group" aria-label={label}>
    <slot />
  </div>
  {#if canBack}
    <button
      type="button"
      class="rail-arrow rail-arrow-left"
      aria-label="Scroll {label} left"
      on:click={() => page(-1)}
    >
      <Icon name="chevron-left" className="w-6 h-6" />
    </button>
  {/if}
  {#if canForward}
    <button
      type="button"
      class="rail-arrow rail-arrow-right"
      aria-label="Scroll {label} right"
      on:click={() => page(1)}
    >
      <Icon name="chevron-right" className="w-6 h-6" />
    </button>
  {/if}
</div>
