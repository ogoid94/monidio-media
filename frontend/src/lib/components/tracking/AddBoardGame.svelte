<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { goto } from '$app/navigation';
  import { api } from '$lib/api';
  import { toast } from '$lib/stores/toast';
  import { errorDetail } from '$lib/utils/action';

  /** Form to add a board game that is not in the catalogue (S-10). */
  export let title = '';

  const dispatch = createEventDispatcher<{ cancel: void }>();

  let bggLink = '';
  let imageUrl = '';
  let description = '';
  let saving = false;
  let error: string | null = null;

  const NUMBERS = [
    { name: 'release_year', label: 'Year', min: -4000, max: 2100 },
    { name: 'min_players', label: 'Min players', min: 1, max: 999 },
    { name: 'max_players', label: 'Max players', min: 1, max: 999 },
    { name: 'min_playtime', label: 'Min minutes', min: 1, max: 100000 },
    { name: 'max_playtime', label: 'Max minutes', min: 1, max: 100000 }
  ] as const;
  let numbers: Partial<Record<(typeof NUMBERS)[number]['name'], number | null>> = {};

  async function submit() {
    saving = true;
    error = null;
    try {
      const { data, error: failure, response } = await api.POST('/api/v1/boardgames', {
        body: {
          ...numbers,
          bgg_link: bggLink,
          title,
          image_url: imageUrl.trim() || null,
          description: description.trim() || null
        }
      });
      if (!data) {
        error = errorDetail(failure) ?? `Could not add the game (${response.status}).`;
        return;
      }
      if (data.created) toast.success(`Added ${title}`);
      else toast.info('This game was already here. Only missing details were filled in.');
      await goto(`/boardgames/${data.external_id}`);
    } catch {
      error = 'Could not add the game. Check your connection.';
    } finally {
      saving = false;
    }
  }
</script>

<form on:submit|preventDefault={submit} class="glass-card p-5 space-y-4">
  <h2 class="text-base font-bold text-white">Add a Board Game</h2>
  <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
    <label class="block text-xs text-slate-400 space-y-1">
      <span>BoardGameGeek link</span>
      <input
        type="text"
        inputmode="url"
        required
        maxlength="300"
        bind:value={bggLink}
        placeholder="https://boardgamegeek.com/boardgame/13/catan"
        class="glass-input w-full"
      />
    </label>
    <label class="block text-xs text-slate-400 space-y-1">
      <span>Title</span>
      <input type="text" required maxlength="300" bind:value={title} class="glass-input w-full" />
    </label>
  </div>

  <div class="grid grid-cols-2 sm:grid-cols-5 gap-3">
    {#each NUMBERS as field (field.name)}
      <label class="block text-xs text-slate-400 space-y-1">
        <span>{field.label}</span>
        <input
          type="number"
          min={field.min}
          max={field.max}
          bind:value={numbers[field.name]}
          class="glass-input w-full"
        />
      </label>
    {/each}
  </div>

  <label class="block text-xs text-slate-400 space-y-1">
    <span>Image address</span>
    <input type="url" bind:value={imageUrl} placeholder="https://..." class="glass-input w-full" />
  </label>
  <label class="block text-xs text-slate-400 space-y-1">
    <span>Description</span>
    <textarea rows="3" maxlength="10000" bind:value={description} class="glass-input w-full p-3"></textarea>
  </label>
  <p class="text-xs text-slate-400">
    Only the link and the title are required. Nothing is downloaded from BoardGameGeek.
  </p>

  {#if error}
    <p class="text-xs text-rose-400 font-medium" role="alert">{error}</p>
  {/if}
  <div class="flex items-center gap-2">
    <button type="submit" disabled={saving} class="btn-primary-action">
      {saving ? 'Adding...' : 'Add Game'}
    </button>
    <button type="button" on:click={() => dispatch('cancel')} class="glass-control">Cancel</button>
  </div>
</form>
