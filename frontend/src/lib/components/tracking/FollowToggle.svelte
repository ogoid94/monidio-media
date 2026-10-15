<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';

  export let mediaId: string;
  export let isFollowed = false;

  const dispatch = createEventDispatcher<{ change: { isFollowed: boolean } }>();
  let saving = false;
  let errorMsg: string | null = null;

  async function toggleFollow() {
    saving = true;
    errorMsg = null;
    const next = !isFollowed;
    try {
      const { data, response } = await api.PUT('/api/v1/library', {
        body: { media_id: mediaId, is_followed: next }
      });
      if (response.ok && data) {
        isFollowed = data.is_followed;
        dispatch('change', { isFollowed });
      } else {
        errorMsg = `Failed to update follow (${response.status}).`;
      }
    } catch {
      errorMsg = 'Network error while updating follow.';
    } finally {
      saving = false;
    }
  }
</script>

<div class="inline-flex flex-col gap-1">
  <button
    type="button"
    disabled={saving}
    on:click={toggleFollow}
    aria-pressed={isFollowed}
    class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border text-xs font-medium transition-colors disabled:opacity-50 {isFollowed
      ? 'bg-indigo-600/20 border-indigo-500/50 text-indigo-300'
      : 'bg-neutral-950 border-neutral-800 text-neutral-400 hover:text-neutral-200'}"
  >
    <span>{isFollowed ? 'Following' : 'Follow'}</span>
  </button>
  {#if errorMsg}
    <p class="text-xs text-rose-400">{errorMsg}</p>
  {/if}
</div>
