<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';

  export let mediaId: string;
  export let isFavourite = false;

  const dispatch = createEventDispatcher<{ change: { isFavourite: boolean } }>();
  let saving = false;
  let errorMsg: string | null = null;

  async function toggleFavourite() {
    saving = true;
    errorMsg = null;
    try {
      if (isFavourite) {
        const { response } = await api.DELETE('/api/v1/favourites/{media_id}', {
          params: { path: { media_id: mediaId } }
        });
        if (response.ok) {
          isFavourite = false;
          dispatch('change', { isFavourite: false });
        } else {
          errorMsg = `Failed to remove favourite (${response.status}).`;
        }
      } else {
        const { data, response } = await api.POST('/api/v1/favourites', {
          body: { media_id: mediaId }
        });
        if (response.ok && data) {
          isFavourite = true;
          dispatch('change', { isFavourite: true });
        } else {
          errorMsg = `Failed to add favourite (${response.status}).`;
        }
      }
    } catch {
      errorMsg = 'Network error while updating favourite.';
    } finally {
      saving = false;
    }
  }
</script>

<div class="inline-flex flex-col gap-1">
  <button
    type="button"
    disabled={saving}
    on:click={toggleFavourite}
    aria-pressed={isFavourite}
    class="glass-control {isFavourite ? 'glass-control-active' : ''}"
  >
    <span class={isFavourite ? 'text-rose-400' : 'text-slate-400'} aria-hidden="true">
      {isFavourite ? '♥' : '♡'}
    </span>
    <span>{isFavourite ? 'Favourited' : 'Favourite'}</span>
  </button>
  {#if errorMsg}
    <p class="text-xs text-rose-400">{errorMsg}</p>
  {/if}
</div>
