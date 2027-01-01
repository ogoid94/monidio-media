<script lang="ts">
  import { tilt } from '$lib/actions/tilt';
  import { tmdbImageUrl } from '$lib/utils/media';
  import BoxCover from './BoxCover.svelte';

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
  /** Show the whole picture in a square frame: the covers of board games have no common shape. */
  export let boxCover = false;
  export let blurOverview = false;

  let overviewRevealed = false;
  let lastTitle = '';
  $: if (title !== lastTitle) {
    lastTitle = title;
    overviewRevealed = false;
  }

  $: backdropUrl = tmdbImageUrl(backdropPath, 'original');
  $: posterUrl = tmdbImageUrl(posterPath, compactPoster ? 'w300' : 'w500');
  let posterFailed = false;
  $: if (posterUrl) posterFailed = false;

  $: cleanedOverview = overview
    ? overview
        .replace(/<br\s*\/?>\s*\r?\n?/gi, '\n')
        .replace(/\n{2,}/g, '\n\n')
        .trim()
    : null;
</script>

<section class="relative z-20">
  {#if backdropUrl}
    <div
      class="pointer-events-none absolute -top-28 sm:-top-16 md:-top-20 -inset-x-4 md:-inset-x-8 h-[376px] sm:h-[398px] md:h-[468px] overflow-hidden z-0"
      aria-hidden="true"
    >
      <img
        src={backdropUrl}
        alt=""
        class="w-full h-full object-cover object-[center_25%] opacity-55 dark:opacity-50"
      />
      <div
        class="absolute inset-0"
        style="background: linear-gradient(180deg, transparent 0%, transparent 22%, var(--hero-fade-mid) 68%, var(--canvas-bg) 100%);"
      ></div>
      <div
        class="absolute inset-0"
        style="background: linear-gradient(90deg, var(--canvas-bg) 0%, transparent 14%, transparent 86%, var(--canvas-bg) 100%);"
      ></div>
    </div>
  {/if}

  <div
    class="hero relative z-10 grid grid-cols-[auto_minmax(0,1fr)] md:flex {compactPoster
      ? 'gap-4 md:gap-6'
      : 'gap-4 md:gap-7'} {backdropUrl ? 'pt-12 sm:pt-32 md:pt-40' : 'pt-1'} pb-2"
  >
    <!-- Interactive 3D Tilt Poster (2:3 or square, no overlay buttons) -->
    <div
      use:tilt
      class="{compactPoster ? 'w-24 sm:w-36 md:w-44' : boxCover ? 'w-32 sm:w-56 md:w-[270px]' : 'w-28 sm:w-44 md:w-[225px]'} {boxCover ? 'aspect-square' : 'aspect-[2/3]'} rounded-[6px] overflow-hidden border border-white/15 poster-shadow shrink-0 relative self-start bg-[#181213]"
    >
      {#if posterUrl && !posterFailed && boxCover}
        <BoxCover url={posterUrl} alt={title} on:error={() => (posterFailed = true)} />
      {:else if posterUrl && !posterFailed}
        <img
          src={posterUrl}
          alt={title}
          referrerpolicy="no-referrer"
          on:error={() => (posterFailed = true)}
          class="w-full h-full select-none object-cover"
        />
      {:else}
        <div class="w-full h-full flex items-center justify-center text-xs text-slate-500">
          {posterFallback}
        </div>
      {/if}
    </div>

    <!-- On phones the title stands beside the poster and the rest below both (`.hero` in app.css) -->
    <div class="hero-body md:flex-1 min-w-0 {backdropUrl ? 'md:pt-10' : ''} {compactPoster ? 'md:space-y-4' : 'md:space-y-5'}">
      <div class="hero-title">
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
            <span class="meta-chip !border-accent-400/35 !bg-accent-500/15 !text-accent-200">
              {type}
            </span>
          {/if}
        </div>

        {#if subtitle}
          <p class="text-sm text-slate-400 mt-1">{subtitle}</p>
        {/if}

        {#if tagline}
          <p class="text-sm italic text-accent-300/85 mt-1 font-medium">"{tagline}"</p>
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
        {#if blurOverview && !overviewRevealed}
          <div class="pt-1 max-w-4xl">
            <button
              type="button"
              on:click={() => (overviewRevealed = true)}
              title="Click to reveal description"
              class="text-left block w-full group"
            >
              <p class="text-sm text-slate-300 leading-relaxed whitespace-pre-line blur-sm select-none group-hover:opacity-85 transition-all">
                {cleanedOverview}
              </p>
              <span class="inline-block mt-1.5 meta-chip !text-[11px] text-accent-300">
                Spoiler hidden — click to reveal
              </span>
            </button>
          </div>
        {:else}
          <p class="text-sm text-slate-300 leading-relaxed pt-1 max-w-4xl whitespace-pre-line">
            {cleanedOverview}
          </p>
        {/if}
      {/if}

      {#if directorsOrCreators && directorsOrCreators.length > 0}
        <p class="text-xs text-slate-400">
          <span class="font-semibold text-slate-300">{directorsOrCreatorsLabel}</span>
          {#each directorsOrCreators as d, i (d.name + i)}
            {#if i > 0}, {/if}
            {#if d.id}
              <a
                href="/actors/{d.id}"
                class="text-slate-200 hover:text-accent-300 underline decoration-white/20 hover:decoration-accent-400 transition-colors"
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
</section>
