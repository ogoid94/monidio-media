<script lang="ts">
  /** Pictures of a video game; each opens in full size on its own page. */
  export let title: string;
  export let screenshots: { thumbnail_url: string; url: string }[];
</script>

<section class="glass-card p-6">
  <h2 class="bento-label mb-3.5">Screenshots</h2>
  <div class="flex gap-3 overflow-x-auto pb-2 -mb-2 snap-x">
    {#each screenshots as shot, i (shot.url)}
      <a
        href={shot.url}
        target="_blank"
        rel="noopener noreferrer"
        class="shrink-0 w-64 sm:w-80 aspect-video rounded-[12px] overflow-hidden border border-white/10 bg-[#080a12] snap-start"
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
  </div>
</section>
