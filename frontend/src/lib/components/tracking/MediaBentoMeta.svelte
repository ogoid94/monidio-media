<script lang="ts">
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let title = '';
  export let redditQuery: string | null = null;
  export let trailerUrl: string | null = null;
  export let languages: string[] = [];
  export let originCountry: string | null = null;

  $: effectiveRedditQuery = redditQuery || `${title} reddit`;
</script>

<div class="grid grid-cols-1 md:grid-cols-3 gap-5 items-stretch">
  <!-- Card 1 -->
  <div class="glass-card p-6 flex flex-col justify-start">
    <slot name="card-1" />
  </div>

  <!-- Card 2 -->
  <div class="glass-card p-6 flex flex-col justify-start">
    <slot name="card-2" />
  </div>

  <!-- Card 3: Audio & Languages + Watch & Discuss -->
  <div class="glass-card p-6 flex flex-col justify-start">
    <slot name="card-3">
      <div>
        <h2 class="bento-label mb-3.5">Audio & Languages</h2>
        {#if languages && languages.length > 0}
          <div class="flex flex-wrap gap-1.5">
            {#each languages as lang (lang)}
              <span class="meta-chip">{lang}</span>
            {/each}
          </div>
        {:else if originCountry}
          <div class="flex flex-wrap gap-1.5">
            <span class="meta-chip">{originCountry}</span>
          </div>
        {:else}
          <p class="text-xs text-slate-500">No language metadata reported.</p>
        {/if}
      </div>

      <div class="pt-4 mt-4 border-t border-white/[0.07]">
        <span class="bento-label block mb-2.5">Watch & Discuss</span>
        <div class="flex flex-wrap items-center gap-2.5">
          {#if trailerUrl}
            <a
              href={trailerUrl}
              target="_blank"
              rel="noopener noreferrer"
              class="glass-control hover:!border-rose-400/50"
            >
              <Icon name="play" className="w-4 h-4 text-rose-400" />
              <span>Watch Trailer</span>
            </a>
          {/if}
          <a
            href={`https://www.google.com/search?q=${encodeURIComponent(effectiveRedditQuery)}`}
            target="_blank"
            rel="noopener noreferrer"
            title="Search Reddit discussions on Google"
            class="glass-control hover:!border-orange-400/50"
          >
            <Icon name="reddit" className="w-4 h-4 text-[#FF4500]" />
            <span>Reddit</span>
          </a>
        </div>
      </div>
    </slot>
  </div>
</div>
