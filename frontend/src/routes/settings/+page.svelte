<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type ImportRunResponse } from '$lib/api';
  import { authStore, currentUser } from '$lib/stores/auth';

  let timezone = 'Europe/Zurich';
  let theme: 'system' | 'dark' | 'light' = 'system';
  let defaultPage = '/anime';
  let showAdult = false;
  let saving = false;
  let statusMessage: string | null = null;
  let errorMessage: string | null = null;

  // Imports state (M4)
  let importSource: 'trakt' | 'mal' = 'trakt';
  let selectedFile: File | null = null;
  let uploading = false;
  let uploadError: string | null = null;
  let uploadSuccess: string | null = null;
  let importRuns: ImportRunResponse[] = [];
  let selectedRun: ImportRunResponse | null = null;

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

  function handleFileChange(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    selectedFile = input.files?.[0] ?? null;
    uploadError = null;
  }

  async function loadImports() {
    const { data } = await api.GET('/api/v1/imports', {
      params: { query: { limit: 20 } }
    });
    if (data) {
      importRuns = data.items;
      if (selectedRun) {
        const updated = importRuns.find((r) => r.id === selectedRun?.id);
        if (updated) selectedRun = updated;
      } else if (importRuns.length > 0) {
        selectedRun = importRuns[0];
      }
    }
  }

  async function submitImport() {
    if (!selectedFile) {
      uploadError = 'Please choose a file to upload.';
      return;
    }
    const fileToUpload = selectedFile;
    uploading = true;
    uploadError = null;
    uploadSuccess = null;

    try {
      const { data, error: apiErr, response } = await api.POST('/api/v1/imports/{source}', {
        params: { path: { source: importSource } },
        body: { file: fileToUpload as unknown as string },
        bodySerializer() {
          const formData = new FormData();
          formData.append('file', fileToUpload);
          return formData;
        }
      });

      if (response.status === 413) {
        uploadError = 'File exceeds the 50 MB upload limit (413 Payload Too Large).';
        return;
      }

      if (!response.ok || apiErr || !data) {
        const detail =
          apiErr && typeof apiErr === 'object' && 'detail' in apiErr
            ? String((apiErr as { detail?: unknown }).detail)
            : null;
        uploadError = detail || `Upload rejected (${response.status}).`;
        return;
      }

      uploadSuccess = `Uploaded "${fileToUpload.name}". Import job queued.`;
      selectedFile = null;
      await loadImports();
    } catch {
      uploadError = 'Network error while uploading import file.';
    } finally {
      uploading = false;
    }
  }

  onMount(() => {
    loadImports();
  });
</script>

<svelte:head>
  <title>Settings — Monidio Media</title>
</svelte:head>

<section class="space-y-8 max-w-4xl">
  <div>
    <h1 class="text-2xl font-bold tracking-tight text-neutral-100">Settings</h1>
    <p class="text-sm text-neutral-400 mt-1">
      Account configuration, timezone preferences, discovery filters, and data imports.
    </p>
  </div>

  <form on:submit|preventDefault={saveSettings} class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-5">
    <h2 class="text-base font-semibold text-neutral-100">Preferences</h2>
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

  <!-- Data Imports Section (M4) -->
  <div class="p-6 rounded-xl bg-neutral-900 border border-neutral-800 space-y-5">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
      <div>
        <h2 class="text-base font-semibold text-neutral-100">Import Watch History & Lists</h2>
        <p class="text-xs text-neutral-400 mt-0.5">
          Re-uploading is idempotent. Most recent change wins; watch events within ±1h are deduplicated.
        </p>
      </div>
      <button
        type="button"
        on:click={loadImports}
        class="px-3 py-1.5 rounded-lg bg-neutral-800 hover:bg-neutral-700 text-xs font-medium text-neutral-200 self-start sm:self-auto"
      >
        Refresh Status
      </button>
    </div>

    <form on:submit|preventDefault={submitImport} class="p-4 rounded-xl bg-neutral-950 border border-neutral-800 space-y-4">
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div>
          <label for="import-source" class="block text-xs font-medium text-neutral-300 mb-1">Source</label>
          <select
            id="import-source"
            bind:value={importSource}
            class="w-full rounded-lg bg-neutral-900 border border-neutral-800 px-3 py-2 text-xs text-neutral-100"
          >
            <option value="trakt">Trakt (.zip, .json)</option>
            <option value="mal">MyAnimeList (.xml, .xml.gz)</option>
          </select>
        </div>

        <div class="sm:col-span-2">
          <label for="import-file" class="block text-xs font-medium text-neutral-300 mb-1">
            Export File
            <span class="text-neutral-400 font-normal">
              (Max 50 MB upload · Max 500 MB / 1,000 files decompressed)
            </span>
          </label>
          <input
            id="import-file"
            type="file"
            accept={importSource === 'trakt' ? '.zip,.json' : '.xml,.gz'}
            on:change={handleFileChange}
            class="w-full rounded-lg bg-neutral-900 border border-neutral-800 px-3 py-1.5 text-xs text-neutral-200 file:mr-3 file:py-1 file:px-2.5 file:rounded file:border-0 file:text-xs file:font-semibold file:bg-indigo-600/20 file:text-indigo-300"
          />
        </div>
      </div>

      {#if uploadError}
        <div class="p-3 rounded-lg bg-rose-950/40 border border-rose-800/60 text-xs text-rose-300">
          {uploadError}
        </div>
      {/if}
      {#if uploadSuccess}
        <div class="p-3 rounded-lg bg-emerald-950/40 border border-emerald-800/60 text-xs text-emerald-300">
          {uploadSuccess}
        </div>
      {/if}

      <button
        type="submit"
        disabled={uploading}
        class="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-xs font-semibold text-white transition-colors"
      >
        {uploading ? 'Uploading...' : `Upload ${importSource.toUpperCase()} Export`}
      </button>
    </form>

    {#if importRuns.length > 0}
      <div class="grid grid-cols-1 md:grid-cols-3 gap-4 pt-2">
        <div class="space-y-2">
          <h3 class="text-xs font-semibold uppercase tracking-wider text-neutral-400">Recent Runs</h3>
          {#each importRuns as run (run.id)}
            <button
              type="button"
              on:click={() => (selectedRun = run)}
              class="w-full text-left p-3 rounded-lg border text-xs transition-colors {selectedRun?.id === run.id
                ? 'bg-neutral-800 border-indigo-500/50 text-white'
                : 'bg-neutral-950 border-neutral-800 text-neutral-300 hover:bg-neutral-800/50'}"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="font-semibold uppercase text-[10px] px-1.5 py-0.5 rounded bg-neutral-900 text-indigo-300">
                  {run.source}
                </span>
                <span class="text-[10px] font-bold uppercase {run.status === 'done'
                  ? 'text-emerald-400'
                  : run.status === 'failed'
                    ? 'text-rose-400'
                    : 'text-amber-400'}">
                  {run.status}
                </span>
              </div>
              <p class="mt-1.5 font-medium truncate">{run.file_name}</p>
              <p class="text-[10px] text-neutral-400 mt-0.5">
                {new Date(run.started_at).toLocaleString()}
              </p>
            </button>
          {/each}
        </div>

        <div class="md:col-span-2 space-y-4">
          {#if selectedRun}
            <div class="p-4 rounded-xl bg-neutral-950 border border-neutral-800 space-y-4">
              <div class="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-800 pb-3">
                <div>
                  <h3 class="text-sm font-semibold text-neutral-100">
                    {selectedRun.file_name} ({selectedRun.source.toUpperCase()})
                  </h3>
                  <p class="text-[11px] text-neutral-400">
                    Status: <span class="uppercase font-semibold">{selectedRun.status}</span>
                  </p>
                </div>
                <div class="flex flex-wrap gap-2 text-xs">
                  <span class="px-2 py-1 rounded bg-emerald-950/60 text-emerald-300 border border-emerald-800/40">
                    Imported: {selectedRun.counts?.imported ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded bg-indigo-950/60 text-indigo-300 border border-indigo-800/40">
                    Updated: {selectedRun.counts?.updated ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded bg-neutral-900 text-neutral-300 border border-neutral-800">
                    Skipped: {selectedRun.counts?.skipped ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded bg-amber-950/60 text-amber-300 border border-amber-800/40">
                    Ambiguous: {selectedRun.counts?.ambiguous ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded bg-rose-950/60 text-rose-300 border border-rose-800/40">
                    Unmatched: {selectedRun.counts?.unmatched ?? 0}
                  </span>
                </div>
              </div>

              <!-- Prominent Trakt Anime Skipped Warning (AN-SEG-4 / R29) -->
              {#if (selectedRun.report?.anime_skipped_count ?? 0) > 0 || (selectedRun.report?.warnings?.length ?? 0) > 0}
                <div class="p-4 rounded-xl bg-amber-950/40 border border-amber-600/60 space-y-2">
                  <div class="flex items-center gap-2 text-amber-300 font-semibold text-xs">
                    <span>Anime Skipped ({selectedRun.report?.anime_skipped_count ?? 0})</span>
                  </div>
                  {#each selectedRun.report?.warnings ?? [] as warn}
                    <p class="text-xs text-amber-200 leading-relaxed">{warn}</p>
                  {/each}
                  {#if selectedRun.report?.anime_skipped_titles?.length}
                    <div class="text-[11px] text-amber-300/90 pt-1">
                      Skipped titles: {selectedRun.report.anime_skipped_titles.join(', ')}
                    </div>
                  {/if}
                </div>
              {/if}

              {#if selectedRun.report?.error}
                <div class="p-3 rounded-lg bg-rose-950/40 border border-rose-800/60 text-xs text-rose-300">
                  {selectedRun.report.error}
                </div>
              {/if}

              <!-- Ambiguous MAL IDs List (R9) -->
              {#if selectedRun.report?.ambiguous?.length}
                <div class="space-y-1.5">
                  <h4 class="text-xs font-semibold text-amber-300">
                    Ambiguous Entries ({selectedRun.report.ambiguous.length})
                  </h4>
                  <div class="max-h-40 overflow-y-auto space-y-1">
                    {#each selectedRun.report.ambiguous as item}
                      <div class="p-2 rounded bg-neutral-900 border border-amber-900/40 text-xs flex justify-between gap-2">
                        <span class="font-medium text-neutral-200">{item.title} (MAL #{item.external_id})</span>
                        <span class="text-neutral-400 text-[11px]">{item.reason}</span>
                      </div>
                    {/each}
                  </div>
                </div>
              {/if}

              <!-- Unmatched Entries List -->
              {#if selectedRun.report?.unmatched?.length}
                <div class="space-y-1.5">
                  <h4 class="text-xs font-semibold text-rose-300">
                    Unmatched Entries ({selectedRun.report.unmatched.length})
                  </h4>
                  <div class="max-h-40 overflow-y-auto space-y-1">
                    {#each selectedRun.report.unmatched as item}
                      <div class="p-2 rounded bg-neutral-900 border border-rose-900/40 text-xs flex justify-between gap-2">
                        <span class="font-medium text-neutral-200">{item.title}</span>
                        <span class="text-neutral-400 text-[11px]">{item.reason}</span>
                      </div>
                    {/each}
                  </div>
                </div>
              {/if}
            </div>
          {/if}
        </div>
      </div>
    {/if}
  </div>

</section>
