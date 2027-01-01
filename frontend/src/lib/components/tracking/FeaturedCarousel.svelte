<script lang="ts">
  import { onMount } from 'svelte';
  import { fade } from 'svelte/transition';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { featuredOnTop } from '$lib/stores/ui';
  import { epCode } from '$lib/utils/episodes';
  import type { FeaturedSlide } from '$lib/utils/featured';
  import { KINDS, formatLibraryStatus, tmdbImageUrl, type LibraryStatus } from '$lib/utils/media';
  import { quickAdd } from '$lib/utils/quickAdd';
  import Cover from './Cover.svelte';

  /** The big titles at the top of Home, one after the other. Empty (still loading) it only keeps
   * its place. */
  export let slides: FeaturedSlide[];
  /** After a status was saved, so the shelves below can show it too. */
  export let onSaved: (slide: FeaturedSlide, status: string) => void = () => {};
  /** Marks the next episode of a title watched last. */
  export let onMarkNext: (slide: FeaturedSlide) => Promise<unknown> = async () => {};

  const SECONDS = 6;
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const duration = calm ? 0 : 500;

  let currentKey: string | null = null;
  let busy: string | null = null;
  let paused = calm;
  /** The pointer is on the title's buttons, which must not change under it, or the keyboard is in
   * the carousel. */
  let hovered = false;
  let focused = false;
  let tabHidden = false;

  // By key, so the title stays when others are added or change
  $: index = Math.max(0, slides.findIndex((s) => s.key === currentKey));
  $: slide = slides[index] as FeaturedSlide | undefined;
  $: status = slide?.status ?? null;
  // A show is finished episode by episode
  $: canFinish = slide?.kind === 'movie' && !slide.unreleased && status !== 'completed';
  $: nextEpisode = slide?.entry?.next_episode ?? null;
  $: waiting = hovered || focused || tabHidden || busy !== null;

  /** A title without a wide picture gets its poster, blurred. */
  const backdrop = (s: FeaturedSlide) => s.backdropUrl ?? tmdbImageUrl(s.posterPath, 'w500');

  $: changeTo(index);
  function changeTo(at: number) {
    // The buttons of the last title went away without a mouseleave
    hovered = false;
    // Load the next picture now, so it is there when it is shown
    const next = slides[(at + 1) % slides.length];
    const url = next && backdrop(next);
    if (url) {
      const picture = new Image();
      picture.referrerPolicy = 'no-referrer';
      picture.src = url;
    }
  }

  function show(at: number) {
    currentKey = slides[(at + slides.length) % slides.length]?.key ?? null;
  }

  // The page header is see-through while this is behind it
  onMount(() => {
    featuredOnTop.set(true);
    return () => featuredOnTop.set(false);
  });

  async function save(next: LibraryStatus) {
    if (!slide || busy) return;
    const target = slide;
    currentKey = target.key;
    busy = next;
    const saved = await quickAdd(
      { kind: target.kind, title: target.title, tmdbId: target.tmdbId },
      next
    );
    if (saved) onSaved(target, saved.status);
    busy = null;
  }

  async function markNext() {
    if (!slide || busy) return;
    currentKey = slide.key;
    busy = 'next';
    await onMarkNext(slide);
    busy = null;
  }

  /** A click also focuses a button; only the keyboard should hold the carousel. */
  function onFocusIn(e: FocusEvent) {
    focused = (e.target as HTMLElement).matches(':focus-visible');
  }
</script>

<svelte:document on:visibilitychange={() => (tabHidden = document.hidden)} />

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<section
  class="relative min-h-[362px] flex flex-col justify-end gap-3"
  aria-roledescription="carousel"
  aria-label="Featured titles"
  on:focusin={onFocusIn}
  on:focusout={() => (focused = false)}
>
  <div
    class="pointer-events-none absolute -top-24 -bottom-10 left-1/2 -translate-x-1/2 overflow-hidden"
    style="width: calc(100vw - var(--panel-width));"
    aria-hidden="true"
  >
    {#key slide?.key}
      {#if slide && backdrop(slide)}
        <div class="absolute inset-0" transition:fade={{ duration }}>
          <img
            src={backdrop(slide)}
            alt=""
            referrerpolicy="no-referrer"
            class="w-full h-full object-cover object-[center_25%] opacity-60 {slide.backdropUrl
              ? ''
              : 'blur-2xl scale-110'}"
          />
        </div>
      {/if}
    {/key}
    <div
      class="absolute inset-0"
      style="background: linear-gradient(180deg, transparent 0%, var(--hero-fade-end) 45%, var(--canvas-bg) 97%), linear-gradient(90deg, var(--hero-fade-mid) 0%, transparent 60%);"
    ></div>
  </div>

  {#if slide}
    {#key slide.key}
      <div
        in:fade={{ duration }}
        class="relative flex items-end gap-9 pt-6 min-w-0"
        role="group"
        aria-roledescription="slide"
        aria-label="{index + 1} of {slides.length}"
      >
        <a href={slide.href} tabindex="-1" aria-hidden="true" class="shrink-0">
          <Cover
            path={slide.posterPath}
            kind={slide.kind}
            size="w500"
            className="w-[170px] h-[255px] rounded-[6px] !border-0 poster-shadow"
          />
        </a>

        <div class="min-w-0 space-y-3.5">
          <p class="text-base font-semibold text-white">{slide.label}</p>
          <h2
            class="font-black text-white tracking-tight leading-[0.95] pb-1 {slide.title.length > 28
              ? 'line-clamp-3 text-[40px] xl:text-5xl'
              : 'line-clamp-2 text-5xl xl:text-[68px]'}"
            style="font-stretch: 118%;"
          >
            <a href={slide.href}>{slide.title}</a>
          </h2>
          {#if slide.facts.length > 0}
            <p class="text-base text-slate-200 truncate">{slide.facts.join(' · ')}</p>
          {/if}

          <!-- svelte-ignore a11y_no_static_element_interactions -->
          <div
            class="flex flex-wrap items-center gap-3 pt-1 w-fit max-w-full"
            on:mouseenter={() => (hovered = true)}
            on:mouseleave={() => (hovered = false)}
          >
            {#if nextEpisode}
              <button
                type="button"
                disabled={busy !== null}
                on:click={markNext}
                class="btn-primary-action !h-12 !px-5 !text-base"
              >
                <Icon
                  name={busy === 'next' ? 'loader' : 'check'}
                  className="w-5 h-5 {busy === 'next' ? 'animate-spin' : ''}"
                />
                Mark {epCode(nextEpisode.season_number, nextEpisode.episode_number)} Watched
              </button>
            {:else if canFinish}
              <button
                type="button"
                disabled={busy !== null}
                on:click={() => save('completed')}
                class="btn-primary-action !h-12 !px-5 !text-base"
              >
                <Icon
                  name={busy === 'completed' ? 'loader' : 'check'}
                  className="w-5 h-5 {busy === 'completed' ? 'animate-spin' : ''}"
                />
                {KINDS.movie.history.log}
              </button>
            {/if}
            {#if status}
              <a href={slide.href} class="glass-control !h-12 !px-5 !text-base">
                {formatLibraryStatus(status, slide.kind)}
                <Icon name="chevron-right" className="w-5 h-5" />
              </a>
            {:else}
              <button
                type="button"
                disabled={busy !== null}
                on:click={() => save('plan_to_watch')}
                class="{canFinish ? 'glass-control' : 'btn-primary-action'} !h-12 !px-5 !text-base"
              >
                <Icon
                  name={busy === 'plan_to_watch' ? 'loader' : 'plus'}
                  className="w-5 h-5 {busy === 'plan_to_watch' ? 'animate-spin' : ''}"
                />
                {formatLibraryStatus('plan_to_watch', slide.kind)}
              </button>
            {/if}
            <p class="flex gap-4 pl-1 text-base font-bold text-white whitespace-nowrap">
              {#each slide.scores as text}<span>{text}</span>{/each}
            </p>
          </div>
        </div>
      </div>
    {/key}

    {#if slides.length > 1}
      <div class="relative flex items-center justify-end gap-1">
        <button
          type="button"
          class="carousel-button"
          aria-label="Previous title"
          on:click={() => show(index - 1)}
        >
          <Icon name="chevron-left" className="w-5 h-5" />
        </button>
        {#each slides as item, i (item.key)}
          <button
            type="button"
            class="group h-8 px-1 flex items-center rounded-[4px] outline-none focus-visible:ring-2 focus-visible:ring-accent-400/50"
            aria-label="Show {item.title}"
            aria-current={i === index ? 'true' : undefined}
            title={item.title}
            on:click={() => show(i)}
          >
            <span
              class="h-1 rounded-full overflow-hidden transition-all duration-300 bg-slate-500/60 {i ===
              index
                ? 'w-10'
                : 'w-5 group-hover:bg-slate-400'}"
            >
              {#if i === index}
                <!-- Fills up until the next title; that is also the clock -->
                <span
                  class="block h-full rounded-full bg-accent-500 {paused ? '' : 'carousel-progress'}"
                  style="animation-duration: {SECONDS}s; animation-play-state: {waiting
                    ? 'paused'
                    : 'running'};"
                  on:animationend={() => show(index + 1)}
                ></span>
              {/if}
            </span>
          </button>
        {/each}
        <button
          type="button"
          class="carousel-button"
          aria-label="Next title"
          on:click={() => show(index + 1)}
        >
          <Icon name="chevron-right" className="w-5 h-5" />
        </button>
        <button
          type="button"
          class="carousel-button"
          aria-label={paused ? 'Change titles automatically' : 'Stop changing titles'}
          title={paused ? 'Change titles automatically' : 'Stop changing titles'}
          on:click={() => (paused = !paused)}
        >
          <Icon name={paused ? 'play' : 'pause'} className="w-4 h-4" />
        </button>
      </div>
    {/if}
  {/if}
</section>
