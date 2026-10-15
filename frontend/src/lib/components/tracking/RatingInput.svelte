<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';

  export let mediaId: string;
  export let seasonNumber: number | null = null;
  export let episodeNumber: number | null = null;
  export let rating: number | null = null;
  export let label = 'Your Rating';

  const dispatch = createEventDispatcher<{ change: { rating: number | null } }>();
  let saving = false;
  let errorMsg: string | null = null;

  $: selectId = `rating-${mediaId}-${seasonNumber ?? 'all'}-${episodeNumber ?? 'all'}`;

  async function handleChange(e: Event) {
    const raw = (e.currentTarget as HTMLSelectElement).value;
    saving = true;
    errorMsg = null;
    try {
      if (!raw) {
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
        const score = Number(raw);
        const { data, response } = await api.PUT('/api/v1/ratings', {
          body: {
            media_id: mediaId,
            season_number: seasonNumber,
            episode_number: episodeNumber,
            rating: score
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

<div class="inline-flex flex-col gap-1">
  <div class="inline-flex items-center gap-2">
    <label for={selectId} class="text-xs font-medium text-neutral-400">{label}</label>
    <select
      id={selectId}
      value={rating != null ? String(rating) : ''}
      disabled={saving}
      on:change={handleChange}
      class="rounded-lg bg-neutral-950 border border-neutral-800 px-2.5 py-1.5 text-xs font-medium text-amber-300 focus:border-amber-500 focus:outline-none disabled:opacity-50"
    >
      <option value="">Unrated</option>
      {#each [10, 9, 8, 7, 6, 5, 4, 3, 2, 1] as val}
        <option value={String(val)}>{val} / 10</option>
      {/each}
    </select>
  </div>
  {#if errorMsg}
    <p class="text-xs text-rose-400">{errorMsg}</p>
  {/if}
</div>
