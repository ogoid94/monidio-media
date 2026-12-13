<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';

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
    class="glass-control {isFollowed ? 'glass-control-active' : ''}"
  >
    <Icon name="bell" className="w-3.5 h-3.5 {isFollowed ? 'text-indigo-300' : 'text-slate-400'}" />
    <span>{isFollowed ? 'Following' : 'Follow'}</span>
  </button>
  {#if errorMsg}
    <p class="text-xs text-rose-400">{errorMsg}</p>
  {/if}
</div>
