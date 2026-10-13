<script lang="ts">
  import { api } from '$lib/api';
  import { authStore, currentUser } from '$lib/stores/auth';

  let timezone = 'Europe/Zurich';
  let theme: 'system' | 'dark' | 'light' = 'system';
  let defaultPage = '/anime';
  let showAdult = false;
  let saving = false;
  let statusMessage: string | null = null;
  let errorMessage: string | null = null;

  $: if ($currentUser?.settings && !saving) {
    timezone = $currentUser.settings.timezone ?? 'Europe/Zurich';
    theme = ($currentUser.settings.theme as 'system' | 'dark' | 'light') ?? 'system';
    defaultPage = $currentUser.settings.default_page ?? '/anime';
    showAdult = Boolean($currentUser.settings.show_adult);
  }

  async function saveSettings() {
    saving = true;
    statusMessage = null;
    errorMessage = null;

    const { error } = await api.PATCH('/api/v1/me/settings', {
      body: {
        timezone,
        theme,
        default_page: defaultPage,
        show_adult: showAdult
      }
    });

    if (error) {
      errorMessage = 'Failed to save settings.';
    } else {
      await authStore.fetchMe();
      statusMessage = 'Settings saved.';
    }
    saving = false;
  }
</script>

<svelte:head>
  <title>Settings — Monidio Media</title>
</svelte:head>

<section class="space-y-6 max-w-2xl">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Settings</h1>
    <p class="text-sm text-neutral-400 mt-1">
      Account configuration, timezone preferences, and discovery filters.
    </p>
  </div>

  <form on:submit|preventDefault={saveSettings} class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-5">
    <div class="space-y-1 text-sm text-neutral-400">
      <p><span class="text-neutral-300 font-medium">Email:</span> {$currentUser?.email ?? 'Loading...'}</p>
    </div>

    <div>
      <label for="timezone" class="block text-xs font-medium text-neutral-300 mb-1">Timezone</label>
      <input
        id="timezone"
        type="text"
        bind:value={timezone}
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-sm text-neutral-100"
      />
    </div>

    <div>
      <label for="theme" class="block text-xs font-medium text-neutral-300 mb-1">Theme</label>
      <select
        id="theme"
        bind:value={theme}
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-sm text-neutral-100"
      >
        <option value="system">System</option>
        <option value="dark">Dark</option>
        <option value="light">Light</option>
      </select>
    </div>

    <div>
      <label for="default-page" class="block text-xs font-medium text-neutral-300 mb-1">Default Page</label>
      <select
        id="default-page"
        bind:value={defaultPage}
        class="w-full rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-2 text-sm text-neutral-100"
      >
        <option value="/anime">Anime</option>
        <option value="/movies">Movies</option>
        <option value="/tv">TV Shows</option>
      </select>
    </div>

    <div class="flex items-start gap-3 pt-2">
      <input
        id="show-adult"
        type="checkbox"
        bind:checked={showAdult}
        class="mt-1 rounded border-neutral-700 bg-neutral-950 text-indigo-600"
      />
      <div>
        <label for="show-adult" class="text-sm font-medium text-neutral-200">Show 18+ adult content</label>
        <p class="text-xs text-neutral-400">
          Affects discovery surfaces only (IMDb Discover and Anime Discover/Trending/For You). Titles you already track remain visible.
        </p>
      </div>
    </div>

    {#if statusMessage}
      <p class="text-xs text-emerald-400">{statusMessage}</p>
    {/if}
    {#if errorMessage}
      <p class="text-xs text-rose-400">{errorMessage}</p>
    {/if}

    <button
      type="submit"
      disabled={saving}
      class="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-xs font-semibold text-white transition-colors"
    >
      {saving ? 'Saving...' : 'Save Settings'}
    </button>
  </form>
</section>
