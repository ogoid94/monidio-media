<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import { runAction } from '$lib/utils/action';
  import { toast } from '$lib/stores/toast';

  /** Hours played and platform of a video game (S-6). Both are optional. */
  export let mediaId: string;
  export let hours: number | null = null;
  export let platform: string | null = null;
  /** Platforms the game exists on, offered as suggestions. */
  export let platforms: string[] = [];

  const dispatch = createEventDispatcher<{ change: void }>();
  let hoursDraft: number | null = null;
  let platformDraft = '';
  let saving = false;

  $: hoursDraft = hours;
  $: platformDraft = platform ?? '';
  $: changed = (hoursDraft ?? null) !== hours || platformDraft.trim() !== (platform ?? '');

  async function save() {
    saving = true;
    const saved = await runAction(
      api.PUT('/api/v1/library', {
        body: {
          media_id: mediaId,
          hours_played: hoursDraft ?? null,
          platform: platformDraft.trim() || null
        }
      }),
      'Could not save'
    );
    saving = false;
    if (!saved) return;
    toast.success('Saved.');
    dispatch('change');
  }
</script>

<form on:submit|preventDefault={save} class="flex flex-wrap items-end gap-3">
  <label class="block text-xs text-slate-400 space-y-1">
    <span>Hours played</span>
    <input
      type="number"
      min="0"
      max="100000"
      step="0.1"
      bind:value={hoursDraft}
      class="glass-input w-28 block"
    />
  </label>
  <label class="block text-xs text-slate-400 space-y-1">
    <span>Platform</span>
    <input
      type="text"
      maxlength="60"
      list="game-platforms"
      bind:value={platformDraft}
      class="glass-input w-52 block"
    />
    <datalist id="game-platforms">
      {#each platforms as name (name)}
        <option value={name}></option>
      {/each}
    </datalist>
  </label>
  <button type="submit" disabled={saving || !changed} class="glass-control">
    {saving ? 'Saving...' : 'Save'}
  </button>
</form>
