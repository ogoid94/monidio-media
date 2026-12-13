<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let mediaId: string;
  export let notes: string | null = null;

  const dispatch = createEventDispatcher<{ saved: { notes: string | null } }>();
  let draft = notes ?? '';
  let saving = false;
  let isEditing = false;
  let statusMsg: string | null = null;

  $: if (!saving && notes !== undefined) {
    draft = notes ?? '';
  }

  $: hasSavedNotes = Boolean(notes && notes.trim().length > 0);
  $: expanded = isEditing || hasSavedNotes;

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
        if (!notes || !notes.trim()) {
          isEditing = false;
        }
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

{#if !expanded}
  <div class="flex items-center justify-between gap-3">
    <span class="bento-label">Personal Notes</span>
    <button
      type="button"
      on:click={() => {
        isEditing = true;
        statusMsg = null;
      }}
      class="glass-control !h-8"
    >
      <Icon name="plus" className="w-3.5 h-3.5" />
      <span>Add Note</span>
    </button>
  </div>
{:else}
  <div class="space-y-2.5">
    <div class="flex items-center justify-between">
      <label for="notes-{mediaId}" class="bento-label">
        Personal Notes
      </label>
      {#if statusMsg}
        <span class="text-[11px] font-medium {statusMsg === 'Saved' ? 'text-emerald-400' : 'text-rose-400'}">
          {statusMsg}
        </span>
      {/if}
    </div>
    <textarea
      id="notes-{mediaId}"
      rows="3"
      bind:value={draft}
      placeholder="Add personal notes for this title..."
      class="glass-input w-full p-3"
    ></textarea>
    <div class="flex justify-end gap-2">
      {#if !hasSavedNotes}
        <button
          type="button"
          disabled={saving}
          on:click={() => {
            isEditing = false;
            draft = '';
            statusMsg = null;
          }}
          class="glass-control !h-8"
        >
          Cancel
        </button>
      {/if}
      <button
        type="button"
        disabled={saving}
        on:click={saveNotes}
        class="glass-control !h-8"
      >
        {saving ? 'Saving...' : 'Save Notes'}
      </button>
    </div>
  </div>
{/if}
