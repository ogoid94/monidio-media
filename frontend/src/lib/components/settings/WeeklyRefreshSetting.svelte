<script lang="ts">
  import { onMount } from 'svelte';
  import { api } from '$lib/api';
  import { toast } from '$lib/stores/toast';
  import ChoiceSetting from './ChoiceSetting.svelte';

  /** For the whole app, so only admins see it (R132). Hidden until the server has answered. */
  export let options: readonly { id: boolean; label: string }[];

  let isOn: boolean | undefined;
  let isSaving = false;

  onMount(async () => {
    try {
      isOn = (await api.GET('/api/v1/admin/settings')).data?.weekly_refresh;
    } catch {
      // Without an answer the line stays away
    }
  });

  async function save(value: boolean) {
    if (isSaving) return;
    isSaving = true;
    isOn = value;
    let isSaved = false;
    try {
      const { response } = await api.PATCH('/api/v1/admin/settings', {
        body: { weekly_refresh: value }
      });
      isSaved = response.ok;
    } catch {
      // Reported below
    }
    if (!isSaved) {
      isOn = !value;
      toast.error('The setting could not be saved.');
    }
    isSaving = false;
  }
</script>

{#if isOn !== undefined}
  <ChoiceSetting
    icon="refresh"
    label="Refresh every Sunday"
    help="Gets new data from AniList, AniBridge, MyAnimeList and IMDb at 03:00 Swiss time, for everyone."
    {options}
    value={isOn}
    on:change={(e) => save(e.detail)}
  />
{/if}
