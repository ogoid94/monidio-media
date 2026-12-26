<script lang="ts">
  /**
   * The whole cover of a board game in a frame of any shape. Boxes are square, wide or tall; a
   * blurred copy of the picture fills the rest, so that all frames look alike.
   */
  export let url: string;
  export let alt: string;
  export let imageClass = '';
</script>

<img
  src={url}
  alt=""
  aria-hidden="true"
  loading="lazy"
  decoding="async"
  referrerpolicy="no-referrer"
  class="absolute inset-0 w-full h-full object-cover scale-125 blur-xl brightness-90 select-none"
/>
<img
  src={url}
  {alt}
  loading="lazy"
  decoding="async"
  referrerpolicy="no-referrer"
  on:error
  class="relative w-full h-full object-contain select-none {imageClass}"
/>
