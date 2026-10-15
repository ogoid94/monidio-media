<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';

  export let mediaId: string;
  export let notes: string | null = null;

  const dispatch = createEventDispatcher<{ saved: { notes: string | null } }>();
  let draft = notes ?? '';
  let saving = false;
  let statusMsg: string | null = null;

  $: if (!saving && notes !== undefined) {
    draft = notes ?? '';
  }

  async function saveNotes() {
    saving = true;
    statusMsg = null;
    const trimmed = draft.trim() || null;
    try {
      const { data, response } = await api.PUT('/api/v1/library', {
        body: {
          media_id: mediaId,
          notes: trimmed
        }
      });
      if (response.ok && data) {
        notes = data.notes ?? null;
        statusMsg = 'Saved';
        dispatch('saved', { notes });
      } else {
        statusMsg = `Failed to save notes (${response.status}).`;
      }
    } catch {
      statusMsg = 'Network error while saving notes.';
    } finally {
      saving = false;
    }
  }
</script>

<div class="space-y-2">
  <div class="flex items-center justify-between">
    <label for="notes-{mediaId}" class="text-xs font-semibold text-neutral-300">
      Personal Notes
    </label>
    {#if statusMsg}
      <span class="text-[11px] {statusMsg === 'Saved' ? 'text-emerald-400' : 'text-rose-400'}">{statusMsg}</span>
    {/if}
  </div>
  <textarea
    id="notes-{mediaId}"
    rows="3"
    bind:value={draft}
    placeholder="Add personal notes for this title..."
    class="w-full rounded-xl bg-neutral-950 border border-neutral-800 p-3 text-xs text-neutral-200 placeholder:text-neutral-500 focus:border-indigo-500 focus:outline-none"
  ></textarea>
  <div class="flex justify-end">
    <button
      type="button"
      disabled={saving}
      on:click={saveNotes}
      class="px-3 py-1.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 disabled:opacity-50 text-xs font-medium text-neutral-200"
    >
      {saving ? 'Saving...' : 'Save Notes'}
    </button>
  </div>
</div>
