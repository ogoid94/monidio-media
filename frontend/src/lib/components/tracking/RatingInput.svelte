<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import { computePopoverOffset, reveal } from '$lib/utils/media';
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let mediaId: string;
  export let seasonNumber: number | null = null;
  export let episodeNumber: number | null = null;
  export let rating: number | null = null;
  export let label = 'Your Rating';
  export let compact = false;

  const dispatch = createEventDispatcher<{ change: { rating: number | null } }>();

  const STARS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] as const;

  let open = false;
  let saving = false;
  let hoverRating: number | null = null;
  let errorMsg: string | null = null;
  let containerEl: HTMLElement;
  let popoverLeftPx = 0;

  $: displayScore = hoverRating ?? rating;

  function toggleOpen() {
    open = !open;
    if (open) {
      popoverLeftPx = computePopoverOffset(containerEl, 280);
    } else {
      hoverRating = null;
    }
  }

  function handleResize() {
    if (open) {
      popoverLeftPx = computePopoverOffset(containerEl, 280);
    }
  }

  function handleWindowClick(e: MouseEvent) {
    if (open && containerEl && !containerEl.contains(e.target as Node)) {
      open = false;
      hoverRating = null;
    }
  }

  function handleKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && open) {
      open = false;
      hoverRating = null;
    }
  }

  async function submitRating(nextRating: number | null) {
    saving = true;
    errorMsg = null;
    open = false;
    hoverRating = null;
    try {
      if (nextRating === null) {
        const { response } = await api.DELETE('/api/v1/ratings/{media_id}', {
          params: {
            path: { media_id: mediaId },
            query: {
              season_number: seasonNumber ?? undefined,
              episode_number: episodeNumber ?? undefined
            }
          }
        });
        if (response.ok) {
          rating = null;
          dispatch('change', { rating: null });
        } else {
          errorMsg = `Failed to remove rating (${response.status}).`;
        }
      } else {
        const { data, response } = await api.PUT('/api/v1/ratings', {
          body: {
            media_id: mediaId,
            season_number: seasonNumber,
            episode_number: episodeNumber,
            rating: nextRating
          }
        });
        if (response.ok && data) {
          rating = data.rating;
          dispatch('change', { rating: data.rating });
        } else {
          errorMsg = `Failed to update rating (${response.status}).`;
        }
      }
    } catch {
      errorMsg = 'Network error while updating rating.';
    } finally {
      saving = false;
    }
  }
</script>

<svelte:window on:click={handleWindowClick} on:keydown={handleKeydown} on:resize={handleResize} />

<div bind:this={containerEl} class="relative inline-flex flex-col gap-1 text-left {open ? 'z-40' : ''}">
  <!-- Trigger Button -->
  <button
    type="button"
    disabled={saving}
    on:click={toggleOpen}
    class="glass-control {compact ? '!h-7 !px-2.5 !text-[11px]' : ''} {rating != null
      ? 'border-amber-400/30'
      : ''}"
    aria-haspopup="dialog"
    aria-expanded={open}
    aria-label="{label}: {rating != null ? `${rating} out of 10` : 'Unrated'}"
  >
    <span class="text-amber-400 leading-none" aria-hidden="true">★</span>
    <span class="text-slate-300">{label}:</span>
    <span class="text-amber-400 font-mono font-bold">
      {rating != null ? `${rating} / 10` : 'Unrated'}
    </span>
    <Icon
      name="chevron-down"
      className="w-3.5 h-3.5 text-slate-400 transition-transform duration-200 {open ? 'rotate-180' : ''}"
    />
  </button>

  <!-- 10-Star Glass Popover -->
  {#if open}
    <div
      use:reveal
      class="glass-popover absolute top-full mt-2 w-[280px] p-3.5 z-50"
      style="left: {popoverLeftPx}px;"
      role="dialog"
      tabindex="-1"
      aria-label={label}
      on:mouseleave={() => (hoverRating = null)}
    >
      <!-- Top Header Row -->
      <div class="flex items-center justify-between">
        <span class="text-[11px] font-mono uppercase tracking-wider font-semibold text-slate-400">
          {label}
        </span>
        <span class="text-xs font-mono font-bold text-amber-400">
          {displayScore != null ? `${displayScore} / 10` : 'Unrated'}
        </span>
      </div>

      <div class="h-px bg-white/10 my-2.5" aria-hidden="true"></div>

      <!-- 10 stars: two rows of five on phones, so each one is easy to hit -->
      <div class="grid grid-cols-5 sm:grid-cols-10 gap-0.5 py-1" role="group" aria-label="Choose rating from 1 to 10">
        {#each STARS as n (n)}
          {@const lit = displayScore != null && n <= displayScore}
          <button
            type="button"
            disabled={saving}
            on:mouseenter={() => (hoverRating = n)}
            on:focus={() => (hoverRating = n)}
            on:blur={() => (hoverRating = null)}
            on:click={() => submitRating(n)}
            aria-label="Rate {n} out of 10"
            aria-pressed={rating === n}
            class="h-11 sm:h-7 touch-manipulation inline-flex items-center justify-center rounded-[6px] text-2xl sm:text-base leading-none transition-all duration-150 focus:outline-none focus-visible:ring-1 focus-visible:ring-amber-400 {lit
              ? 'text-amber-400 drop-shadow-[0_0_6px_rgba(251,191,36,0.45)] scale-110'
              : 'text-slate-600 hover:text-slate-400'}"
          >
            ★
          </button>
        {/each}
      </div>

      {#if rating !== null}
        <div class="pt-2.5 mt-2 border-t border-white/[0.08]">
          <button
            type="button"
            disabled={saving}
            on:click={() => submitRating(null)}
            class="w-full py-2.5 sm:py-1.5 rounded-[8px] text-[11px] font-medium text-rose-400 hover:bg-rose-500/15 hover:text-rose-300 transition-colors"
          >
            Clear rating
          </button>
        </div>
      {/if}
    </div>
  {/if}

  {#if errorMsg}
    <p class="text-xs text-rose-400">{errorMsg}</p>
  {/if}
</div>
