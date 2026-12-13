<script lang="ts">
  import { tilt } from '$lib/actions/tilt';
  import { tmdbImageUrl } from '$lib/utils/media';

  export let title: string;
  export let posterPath: string | null | undefined = null;
  export let backdropPath: string | null | undefined = null;
  export let status: string | null | undefined = null;
  export let type: string | null | undefined = null;
  export let isAdult = false;
  export let tagline: string | null | undefined = null;
  export let subtitle: string | null | undefined = null;
  export let overview: string | null | undefined = null;
  export let genres: string[] = [];
  export let directorsOrCreators: Array<{ id?: number | null; name: string }> = [];
  export let directorsOrCreatorsLabel = 'Directed by:';
  export let compactPoster = false;
  export let posterFallback = 'No Poster';

  $: backdropUrl = tmdbImageUrl(backdropPath, 'original');
  $: posterUrl = tmdbImageUrl(posterPath, compactPoster ? 'w300' : 'w500');

  $: cleanedOverview = overview
    ? overview
        .replace(/<br\s*\/?>\s*\r?\n?/gi, '\n')
        .replace(/\n{2,}/g, '\n\n')
        .trim()
    : null;
</script>

<div class="glass-card relative z-20 overflow-visible p-4 sm:p-6 md:p-7">
  {#if backdropUrl}
    <div class="absolute inset-0 rounded-[14px] overflow-hidden pointer-events-none z-0">
      <img
        src={backdropUrl}
        alt=""
        class="absolute right-0 top-0 w-full md:w-[72%] h-full object-cover object-center opacity-35 dark:opacity-45"
      />
      <div
        class="absolute inset-0"
        style="background: linear-gradient(90deg, var(--hero-fade-solid) 0%, var(--hero-fade-solid) 26%, var(--hero-fade-mid) 58%, var(--hero-fade-end) 100%);"
      ></div>
      <div
        class="absolute inset-0"
        style="background: linear-gradient(0deg, var(--hero-fade-solid) 0%, var(--hero-fade-bottom) 40%, transparent 100%);"
      ></div>
    </div>
  {/if}

  <div class="relative z-10 flex flex-col md:flex-row {compactPoster ? 'gap-4 sm:gap-6' : 'gap-5 sm:gap-7'}">
    <!-- Interactive 3D Tilt Poster (2:3, no overlay buttons) -->
    <div
      use:tilt
      class="{compactPoster ? 'w-28 sm:w-36 md:w-44' : 'w-36 sm:w-44 md:w-[230px]'} aspect-[2/3] rounded-[16px] overflow-hidden border border-white/15 shadow-2xl shrink-0 relative self-center md:self-start bg-[#080a12]"
    >
      {#if posterUrl}
        <img
          src={posterUrl}
          alt={title}
          class="w-full h-full object-cover select-none"
        />
      {:else}
        <div class="w-full h-full flex items-center justify-center text-xs font-mono text-slate-500">
          {posterFallback}
        </div>
      {/if}
    </div>

    <div class="flex-1 min-w-0 {compactPoster ? 'space-y-4' : 'space-y-5'}">
      <div>
        <slot name="breadcrumb" />

        <div class="flex items-center gap-2.5 flex-wrap {$$slots.breadcrumb ? 'mt-1' : ''}">
          <h1 class="{compactPoster ? 'text-xl sm:text-2xl md:text-3xl' : 'text-2xl sm:text-3xl md:text-4xl'} font-extrabold text-white tracking-tight">
            {title}
            <slot name="title-inline" />
          </h1>
          {#if isAdult}
            <span class="px-2 py-0.5 rounded-[6px] bg-rose-600/80 border border-white/20 text-xs font-bold text-white shadow-sm">
              18+
            </span>
          {/if}
          {#if status}
            <span class="meta-chip">{status}</span>
          {/if}
          {#if type && type !== 'Scripted'}
            <span class="meta-chip !border-indigo-400/35 !bg-indigo-500/15 !text-indigo-200">
              {type}
            </span>
          {/if}
        </div>

        {#if subtitle}
          <p class="text-sm text-slate-400 mt-1">{subtitle}</p>
        {/if}

        {#if tagline}
          <p class="text-sm italic text-indigo-300/85 mt-1 font-medium">"{tagline}"</p>
        {/if}

        <slot name="meta-top" />
      </div>

      <slot name="badges" />

      <slot name="progress" />

      <!-- Inset Tracker Control Bar -->
      <slot name="actions" />

      <!-- Community Ratings Consensus Row -->
      <slot name="ratings" />

      <!-- Genres -->
      {#if genres && genres.length > 0}
        <div class="flex flex-wrap gap-1.5">
          {#each genres as g (g)}
            <span class="meta-chip">{g}</span>
          {/each}
        </div>
      {/if}

      {#if cleanedOverview}
        <p class="text-sm text-slate-300 leading-relaxed pt-1 max-w-4xl whitespace-pre-line">
          {cleanedOverview}
        </p>
      {/if}

      {#if directorsOrCreators && directorsOrCreators.length > 0}
        <p class="text-xs text-slate-400">
          <span class="font-semibold text-slate-300">{directorsOrCreatorsLabel}</span>
          {#each directorsOrCreators as d, i (d.name + i)}
            {#if i > 0}, {/if}
            {#if d.id}
              <a
                href="/actors/{d.id}"
                class="text-slate-200 hover:text-indigo-300 underline decoration-white/20 hover:decoration-indigo-400 transition-colors"
              >
                {d.name}
              </a>
            {:else}
              <span>{d.name}</span>
            {/if}
          {/each}
        </p>
      {/if}

      <slot />
    </div>
  </div>
</div>
