<script lang="ts">
  import Rail from '$lib/components/ui/Rail.svelte';

  /** Pictures of a video game; each opens in full size on its own page. */
  export let title: string;
  export let screenshots: { thumbnail_url: string; url: string }[];
</script>

<section class="glass-card flat-section p-4 md:p-6">
  <h2 class="bento-label mb-3.5">Screenshots</h2>
  <Rail label="Screenshots" inset>
    {#each screenshots as shot, i (shot.url)}
      <a
        href={shot.url}
        target="_blank"
        rel="noopener noreferrer"
        class="shrink-0 w-64 sm:w-80 aspect-video rounded-[6px] overflow-hidden border border-white/10 bg-[#181213]"
      >
        <img
          src={shot.thumbnail_url}
          alt="{title}, screenshot {i + 1}"
          loading="lazy"
          decoding="async"
          referrerpolicy="no-referrer"
          class="w-full h-full object-cover hover:scale-[1.03] transition-transform duration-500"
        />
      </a>
    {/each}
  </Rail>
</section>
