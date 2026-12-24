<script lang="ts">
  import { createEventDispatcher } from 'svelte';

  /** Name and description of a list, to create or edit one. */
  export let name = '';
  export let description = '';
  export let submitLabel: string;
  /** Saves the list; returns an error message, or null when it worked. */
  export let save: (name: string, description: string | null) => Promise<string | null>;

  const dispatch = createEventDispatcher<{ cancel: void }>();
  let saving = false;
  let error: string | null = null;

  async function submit() {
    if (!name.trim()) {
      error = 'List name cannot be empty.';
      return;
    }
    saving = true;
    try {
      error = await save(name.trim(), description.trim() || null);
    } catch {
      error = 'Could not save the list. Check your connection.';
    }
    saving = false;
  }
</script>

<form on:submit|preventDefault={submit} class="space-y-3">
  <label class="block text-xs text-slate-400 space-y-1">
    <span>List Name</span>
    <input
      type="text"
      required
      maxlength="120"
      bind:value={name}
      placeholder="e.g. Sci-Fi Classics"
      class="glass-input w-full"
    />
  </label>
  <label class="block text-xs text-slate-400 space-y-1">
    <span>Description</span>
    <input
      type="text"
      maxlength="2000"
      bind:value={description}
      placeholder="Optional description..."
      class="glass-input w-full"
    />
  </label>
  {#if error}
    <p class="text-xs text-rose-400 font-medium" role="alert">{error}</p>
  {/if}
  <div class="flex items-center gap-2">
    <button type="submit" disabled={saving} class="btn-primary-action disabled:opacity-50">
      {saving ? 'Saving...' : submitLabel}
    </button>
    <button
      type="button"
      disabled={saving}
      on:click={() => dispatch('cancel')}
      class="glass-control disabled:opacity-50"
    >
      Cancel
    </button>
  </div>
</form>
