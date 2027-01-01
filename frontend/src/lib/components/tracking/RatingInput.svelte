<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';

  export let mediaId: string;
  export let seasonNumber: number | null = null;
  export let episodeNumber: number | null = null;
  export let rating: number | null = null;
  export let label = 'Your Rating';
  export let compact = false;
  /** Only a star, or the score, in the size of the other small buttons of a page. */
  export let small = false;

  const dispatch = createEventDispatcher<{ change: { rating: number | null } }>();

  const SCORES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10] as const;

  let open = false;
  let saving = false;
  let errorMsg: string | null = null;

  function close() {
    open = false;
  }

  async function submitRating(nextRating: number | null) {
    saving = true;
    errorMsg = null;
    open = false;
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

<div class="rating-input relative inline-flex flex-col gap-1 text-left {open ? 'z-40' : ''}">
  <!-- Trigger Button -->
  <button
    type="button"
    disabled={saving}
    on:click={() => (open ? close() : (open = true))}
    title={small ? label : undefined}
    class="glass-control {small ? 'icon-action' : ''} {compact ? '!h-7 !px-2.5 !text-[11px]' : ''} {rating != null
      ? 'border-amber-400/30'
      : ''}"
    aria-haspopup="dialog"
    aria-expanded={open}
    aria-label="{label}: {rating != null ? `${rating} out of 10` : 'Unrated'}"
  >
    {#if small}
      {#if rating != null}
        <span class="text-amber-400 font-bold text-base" aria-hidden="true">★{rating}</span>
      {:else}
        <Icon name="star" className="w-5 h-5 text-amber-400" />
      {/if}
    {:else}
      <span class="text-amber-400 leading-none" aria-hidden="true">★</span>
      <span class="text-slate-300">{label}</span>
      <span class="rating-value text-amber-400 font-bold">
        {rating != null ? `${rating} / 10` : 'Unrated'}
      </span>
      <Icon
        name="chevron-down"
        className="w-3.5 h-3.5 text-slate-400 transition-transform duration-200 {open ? 'rotate-180' : ''}"
      />
    {/if}
  </button>

  <!-- Ten numbers: one tap gives the score -->
  {#if open}
    <Sheet title={label} width={280} bare className="md:!p-3.5" on:close={close}>
      <!-- Top Header Row -->
      <div class="flex items-center justify-between">
        <span class="text-base md:text-[11px] font-bold md:font-semibold text-white">
          {label}
        </span>
        <span class="text-base md:text-xs font-bold text-amber-400">
          {rating != null ? `${rating} / 10` : 'Unrated'}
        </span>
      </div>

      <div class="h-px bg-white/10 my-2.5" aria-hidden="true"></div>

      <div class="grid grid-cols-5 gap-2.5 md:gap-1.5 py-1" role="group" aria-label="Choose rating from 1 to 10">
        {#each SCORES as n (n)}
          <button
            type="button"
            disabled={saving}
            on:click={() => submitRating(n)}
            aria-label="Rate {n} out of 10"
            aria-pressed={rating === n}
            class="score-button"
          >
            {n}
          </button>
        {/each}
      </div>

      {#if rating !== null}
        <div class="pt-2.5 mt-2 border-t border-white/[0.08]">
          <button
            type="button"
            disabled={saving}
            on:click={() => submitRating(null)}
            class="w-full py-3 sm:py-1.5 squircle text-sm md:text-[11px] font-medium text-rose-400 hover:bg-rose-500/15 hover:text-rose-300 transition-colors"
          >
            Clear score
          </button>
        </div>
      {/if}
    </Sheet>
  {/if}

  {#if errorMsg}
    <p class="text-xs text-rose-400">{errorMsg}</p>
  {/if}
</div>
