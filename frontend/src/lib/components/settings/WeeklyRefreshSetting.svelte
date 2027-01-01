<script lang="ts">
  import { api } from '$lib/api';
  import { currentUser } from '$lib/stores/auth';
  import { toast } from '$lib/stores/toast';
  import ChoiceSetting from './ChoiceSetting.svelte';

  /** For the whole app, so only admins see it (R132). Hidden until the server has answered. */
  export let options: readonly { id: boolean; label: string }[];

  let isOn: boolean | undefined;
  let timezone = '';
  let isSaving = false;

  async function load() {
    try {
      const { data } = await api.GET('/api/v1/admin/settings');
      if (!data || isSaving) return;
      isOn = data.weekly_refresh;
      timezone = data.weekly_refresh_timezone;
    } catch {
      // Without an answer the line stays away
    }
  }

  // Again when the admin changes their time zone: 03:00 may follow it
  $: ownTimezone = $currentUser?.settings?.timezone;
  $: if (ownTimezone) void load();

  async function save(value: boolean) {
    if (isSaving) return;
    isSaving = true;
    isOn = value;
    let isSaved = false;
    try {
      const { data, response } = await api.PATCH('/api/v1/admin/settings', {
        body: { weekly_refresh: value }
      });
      isSaved = response.ok;
      if (data) timezone = data.weekly_refresh_timezone;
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
    help={`Gets new data from AniList, AniBridge, MyAnimeList and IMDb at 03:00 (${timezone}), for everyone. ${
      isOn ? 'This is the time zone of the admin who turned it on.' : 'This is your time zone.'
    }`}
    {options}
    value={isOn}
    on:change={(e) => save(e.detail)}
  />
{/if}
