<script lang="ts">
  import { tmdbImageUrl } from '$lib/utils/media';

  export let cast: Array<{
    id?: number | null;
    name: string;
    character?: string | null;
    profile_path?: string | null;
  }> = [];
  export let title = 'Cast';
</script>

{#if cast && cast.length > 0}
  <div class="space-y-4">
    <h2 class="text-lg font-semibold text-white">{title}</h2>
    <div
      class="flex gap-3 overflow-x-auto no-scrollbar pb-2 -mx-4 px-4 sm:mx-0 sm:px-0 sm:pb-0 sm:overflow-visible sm:grid sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 sm:gap-4"
    >
      {#each cast as c, i (c.id ?? c.name + i)}
        <svelte:element
          this={c.id ? 'a' : 'div'}
          href={c.id ? `/actors/${c.id}` : undefined}
          class="w-32 sm:w-auto shrink-0 glass-card-interactive !rounded-[16px] overflow-hidden flex flex-col group hover:-translate-y-1"
        >
          <div class="aspect-[3/4] bg-[#080a12] relative overflow-hidden">
            {#if c.profile_path}
              <img
                src={tmdbImageUrl(c.profile_path, 'w300')}
                alt={c.name}
                loading="lazy"
                class="w-full h-full object-cover transform-gpu will-change-transform transition-transform duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] group-hover:scale-[1.05]"
              />
            {:else}
              <div class="w-full h-full flex items-center justify-center text-xs text-slate-600">
                No Photo
              </div>
            {/if}
            <div class="absolute inset-0 bg-gradient-to-t from-[#05060b]/80 via-transparent to-transparent pointer-events-none"></div>
          </div>
          <div class="p-3 flex-1 flex flex-col justify-between">
            <p class="text-xs sm:text-sm font-bold text-slate-100 group-hover:text-indigo-300 transition-colors line-clamp-1">
              {c.name}
            </p>
            {#if c.character}
              <p class="text-xs text-indigo-300/90 font-medium line-clamp-1 mt-0.5">{c.character}</p>
            {/if}
          </div>
        </svelte:element>
      {/each}
    </div>
  </div>
{/if}
