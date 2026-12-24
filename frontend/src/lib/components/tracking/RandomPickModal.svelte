<script context="module" lang="ts">
  import type { MediaKind } from '$lib/utils/media';

  export interface RandomPickTarget {
    title: string;
    kind: MediaKind;
    releaseYear?: number | null;
    posterPath?: string | null;
    href: string;
    rating?: number | null;
  }
</script>

<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { kindLabel } from '$lib/utils/media';
  import { formatYear } from '$lib/utils/dates';
  import Cover from './Cover.svelte';

  export let open = false;
  export let item: RandomPickTarget | null = null;
  export let canRepick = true;

  const dispatch = createEventDispatcher<{
    close: void;
    repick: void;
  }>();

</script>

{#if open && item}
  <div
    class="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm"
    role="dialog"
    aria-modal="true"
    aria-labelledby="random-pick-title"
  >
    <div class="glass-card max-w-sm w-full p-5 space-y-4 border border-white/15 shadow-2xl">
      <div class="flex items-center justify-between">
        <span class="bento-label text-indigo-300">Tonight&apos;s Random Pick</span>
        <button
          type="button"
          on:click={() => dispatch('close')}
          class="text-xs text-slate-400 hover:text-white"
          aria-label="Close modal"
        >
          ✕
        </button>
      </div>

      <div class="flex items-center gap-4">
        <Cover
          path={item.posterPath}
          kind={item.kind}
          size="w300"
          alt={item.title}
          className="w-20 h-28 rounded-[12px]"
        />

        <div class="min-w-0 space-y-1.5">
          <span class="meta-chip !py-0.5 !px-2 !text-[10px] uppercase font-bold">{kindLabel(item.kind)}</span>
          <h3 id="random-pick-title" class="text-base font-bold text-white leading-snug line-clamp-2">
            {item.title}
          </h3>
          <p class="text-xs font-mono text-slate-400">
            {formatYear(item.releaseYear)}
            {#if item.rating != null}
              <span> · ★ {item.rating}/10</span>
            {/if}
          </p>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-2 pt-1">
        <a href={item.href} class="btn-primary-action flex-1 text-center">
          Open Details
        </a>
        {#if canRepick}
          <button
            type="button"
            on:click={() => dispatch('repick')}
            class="glass-control"
          >
            Pick Another
          </button>
        {/if}
        <button
          type="button"
          on:click={() => dispatch('close')}
          class="glass-control"
        >
          Close
        </button>
      </div>
    </div>
  </div>
{/if}
