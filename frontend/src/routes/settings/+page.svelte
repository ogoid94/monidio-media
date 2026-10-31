<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type ImportRunResponse } from '$lib/api';
  import { authStore, currentUser } from '$lib/stores/auth';
  import { clearDiscoverState } from '$lib/stores/discoverState';

  let timezone = 'Europe/Zurich';
  let showAdult = false;
  let hideUnmappedAnime = false;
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

  // Danger zone state (Item 5)
  let showDeleteConfirm = false;
  let deletingData = false;
  let deleteError: string | null = null;
  let deleteSuccess: string | null = null;

  async function handleDeleteAllData() {
    deletingData = true;
    deleteError = null;
    deleteSuccess = null;
    try {
      const res = await api.DELETE('/api/v1/me/data');
      if (res.error) {
        deleteError = 'Failed to delete user data.';
      } else {
        clearDiscoverState('movie');
        clearDiscoverState('tv');
        clearDiscoverState('anime');
        if (typeof sessionStorage !== 'undefined') {
          sessionStorage.clear();
        }
        deleteSuccess =
          'All your library tracking, ratings, watch history, and imports have been permanently deleted.';
        showDeleteConfirm = false;
        await loadImports();
      }
    } catch {
      deleteError = 'An error occurred while deleting data.';
    } finally {
      deletingData = false;
    }
  }

  $: if ($currentUser?.settings && !saving) {
    timezone = $currentUser.settings.timezone ?? 'Europe/Zurich';
    showAdult = Boolean($currentUser.settings.show_adult);
    const prefs = $currentUser.settings.preferences as Record<string, unknown> | undefined;
    const animePrefs = (prefs?.anime as Record<string, unknown> | undefined) ?? undefined;
    hideUnmappedAnime = Boolean(
      prefs?.hide_unmapped_anime ?? animePrefs?.hide_unmapped_anime
    );
  }

  async function saveSettings() {
    saving = true;
    statusMessage = null;
    errorMessage = null;

    const existingPrefs =
      ($currentUser?.settings?.preferences as Record<string, unknown> | undefined) ?? {};
    const existingAnimePrefs =
      (existingPrefs.anime as Record<string, unknown> | undefined) ?? {};

    const { error } = await api.PATCH('/api/v1/me/settings', {
      body: {
        timezone,
        show_adult: showAdult,
        preferences: {
          ...existingPrefs,
          hide_unmapped_anime: hideUnmappedAnime,
          anime: {
            ...existingAnimePrefs,
            hide_unmapped_anime: hideUnmappedAnime
          }
        }
      }
    });

    if (error) {
      errorMessage = 'Failed to save settings.';
    } else {
      clearDiscoverState('anime');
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
    <h1 class="text-2xl font-bold tracking-tight text-white">Settings</h1>
    <p class="text-sm text-slate-400 mt-1">
      Account configuration, timezone preferences, discovery filters, and data imports.
    </p>
  </div>

  <form on:submit|preventDefault={saveSettings} class="glass-card p-6 space-y-5">
    <h2 class="text-base font-bold text-white">Preferences</h2>
    <div class="space-y-1 text-sm text-slate-400">
      <p><span class="text-slate-200 font-semibold">Email:</span> {$currentUser?.email ?? 'Loading...'}</p>
    </div>

    <div>
      <label for="timezone" class="block text-xs font-medium text-slate-300 mb-1.5">Timezone</label>
      <input
        id="timezone"
        type="text"
        bind:value={timezone}
        class="glass-input w-full"
      />
    </div>

    <div class="flex items-start gap-3 pt-2">
      <input
        id="show-adult"
        type="checkbox"
        bind:checked={showAdult}
        class="mt-1 rounded border-white/15 bg-[#080a12] text-indigo-500 focus:ring-0"
      />
      <div>
        <label for="show-adult" class="text-sm font-medium text-white cursor-pointer">Show 18+ adult content</label>
        <p class="text-xs text-slate-400 mt-0.5">
          Affects discovery surfaces only (IMDb Discover and Anime Discover/Trending). Titles you already track remain visible.
        </p>
      </div>
    </div>

    <div class="flex items-start gap-3 pt-2">
      <input
        id="hide-unmapped-anime"
        type="checkbox"
        bind:checked={hideUnmappedAnime}
        class="mt-1 rounded border-white/15 bg-[#080a12] text-indigo-500 focus:ring-0"
      />
      <div>
        <label for="hide-unmapped-anime" class="text-sm font-medium text-white cursor-pointer">
          Hide unmapped AniList sub-items
        </label>
        <p class="text-xs text-slate-400 mt-0.5">
          Hides unmapped anime seasons, specials, and franchise relations that are not matched with TMDB in AniBridge to prevent &quot;Anime entry not found&quot; screens.
        </p>
      </div>
    </div>

    {#if statusMessage}
      <p class="text-xs text-emerald-400 font-medium">{statusMessage}</p>
    {/if}
    {#if errorMessage}
      <p class="text-xs text-rose-400 font-medium">{errorMessage}</p>
    {/if}

    <button
      type="submit"
      disabled={saving}
      class="btn-primary-action disabled:opacity-50"
    >
      {saving ? 'Saving...' : 'Save Settings'}
    </button>
  </form>

  <!-- Data Imports Section (M4) -->
  <div class="glass-card p-6 space-y-5">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
      <div>
        <h2 class="text-base font-bold text-white">Import Watch History & Lists</h2>
        <p class="text-xs text-slate-400 mt-0.5">
          Re-uploading is idempotent. Most recent change wins; watch events within ±1h are deduplicated.
        </p>
      </div>
      <button
        type="button"
        on:click={loadImports}
        class="glass-control self-start sm:self-auto"
      >
        Refresh Status
      </button>
    </div>

    <form on:submit|preventDefault={submitImport} class="glass-inset p-4 space-y-4">
      <div class="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div>
          <label for="import-source" class="block text-xs font-medium text-slate-300 mb-1.5">Source</label>
          <select
            id="import-source"
            bind:value={importSource}
            class="glass-input w-full"
          >
            <option value="trakt">Trakt (.zip, .json)</option>
            <option value="mal">MyAnimeList (.xml, .xml.gz)</option>
          </select>
        </div>

        <div class="sm:col-span-2">
          <label for="import-file" class="block text-xs font-medium text-slate-300 mb-1.5">
            Export File
            <span class="text-slate-400 font-normal">
              (Max 50 MB upload · Max 500 MB / 1,000 files decompressed)
            </span>
          </label>
          <input
            id="import-file"
            type="file"
            accept={importSource === 'trakt' ? '.zip,.json' : '.xml,.gz'}
            on:change={handleFileChange}
            class="glass-input w-full !py-1.5 file:mr-3 file:py-1 file:px-2.5 file:rounded-[8px] file:border-0 file:text-xs file:font-semibold file:bg-indigo-500/20 file:text-indigo-300"
          />
        </div>
      </div>

      {#if uploadError}
        <div class="p-3 rounded-[12px] bg-rose-500/15 border border-rose-400/35 text-xs text-rose-300">
          {uploadError}
        </div>
      {/if}
      {#if uploadSuccess}
        <div class="p-3 rounded-[12px] bg-emerald-500/15 border border-emerald-400/35 text-xs text-emerald-300">
          {uploadSuccess}
        </div>
      {/if}

      <button
        type="submit"
        disabled={uploading}
        class="btn-primary-action disabled:opacity-50"
      >
        {uploading ? 'Uploading...' : `Upload ${importSource.toUpperCase()} Export`}
      </button>
    </form>

    {#if importRuns.length > 0}
      <div class="grid grid-cols-1 md:grid-cols-3 gap-4 pt-2">
        <div class="space-y-2">
          <h3 class="bento-label">Recent Runs</h3>
          {#each importRuns as run (run.id)}
            <button
              type="button"
              on:click={() => (selectedRun = run)}
              class="w-full text-left p-3 rounded-[12px] border text-xs transition-all {selectedRun?.id === run.id
                ? 'glass-control-active'
                : 'glass-inset hover:border-white/15 text-slate-300'}"
            >
              <div class="flex items-center justify-between gap-2">
                <span class="font-semibold uppercase text-[10px] px-1.5 py-0.5 rounded bg-white/[0.06] text-indigo-300">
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
              <p class="text-[10px] text-slate-400 font-mono mt-0.5">
                {new Date(run.started_at).toLocaleString()}
              </p>
            </button>
          {/each}
        </div>

        <div class="md:col-span-2 space-y-4">
          {#if selectedRun}
            <div class="glass-inset p-4 space-y-4">
              <div class="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.07] pb-3">
                <div>
                  <h3 class="text-sm font-semibold text-white">
                    {selectedRun.file_name} ({selectedRun.source.toUpperCase()})
                  </h3>
                  <p class="text-[11px] text-slate-400">
                    Status: <span class="uppercase font-semibold">{selectedRun.status}</span>
                  </p>
                </div>
                <div class="flex flex-wrap gap-2 text-xs font-mono">
                  <span class="px-2 py-1 rounded-[8px] bg-emerald-500/15 text-emerald-300 border border-emerald-400/30">
                    Imported: {selectedRun.counts?.imported ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded-[8px] bg-indigo-500/15 text-indigo-300 border border-indigo-400/30">
                    Updated: {selectedRun.counts?.updated ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded-[8px] bg-white/[0.05] text-slate-300 border border-white/10">
                    Skipped: {selectedRun.counts?.skipped ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded-[8px] bg-amber-500/15 text-amber-300 border border-amber-400/30">
                    Ambiguous: {selectedRun.counts?.ambiguous ?? 0}
                  </span>
                  <span class="px-2 py-1 rounded-[8px] bg-rose-500/15 text-rose-300 border border-rose-400/30">
                    Unmatched: {selectedRun.counts?.unmatched ?? 0}
                  </span>
                </div>
              </div>

              <!-- Prominent Trakt Anime Skipped Warning (AN-SEG-4 / R29) -->
              {#if (selectedRun.report?.anime_skipped_count ?? 0) > 0 || (selectedRun.report?.warnings?.length ?? 0) > 0}
                <div class="p-4 rounded-[14px] bg-amber-500/10 border border-amber-400/40 space-y-2">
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
                <div class="p-3 rounded-[10px] bg-rose-500/15 border border-rose-400/35 text-xs text-rose-300">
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
                      <div class="p-2 rounded-[8px] bg-white/[0.03] border border-amber-500/25 text-xs flex justify-between gap-2">
                        <span class="font-medium text-slate-200">{item.title} (MAL #{item.external_id})</span>
                        <span class="text-slate-400 text-[11px]">{item.reason}</span>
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
                      <div class="p-2 rounded-[8px] bg-white/[0.03] border border-rose-500/25 text-xs flex justify-between gap-2">
                        <span class="font-medium text-slate-200">{item.title}</span>
                        <span class="text-slate-400 text-[11px]">{item.reason}</span>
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

  <!-- Danger Zone — Delete My Data (Item 5) -->
  <div class="glass-card p-6 border-rose-500/25 space-y-4">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
      <div>
        <h2 class="text-base font-bold text-rose-400 flex items-center gap-2">
          <span>⚠️</span>
          <span>Danger Zone — Delete My Data</span>
        </h2>
        <p class="text-xs text-slate-400 mt-1 max-w-xl leading-relaxed">
          Permanently delete all your library entries, watch history, ratings, custom lists, and import records.
          Your user account, settings, and empty built-in Favourites list will be preserved.
        </p>
      </div>
      {#if !showDeleteConfirm}
        <button
          type="button"
          on:click={() => {
            showDeleteConfirm = true;
            deleteError = null;
            deleteSuccess = null;
          }}
          class="px-3.5 py-1.5 rounded-[10px] bg-rose-500/20 text-rose-300 border border-rose-500/40 text-xs font-semibold hover:bg-rose-500/30 transition-colors shrink-0"
        >
          Delete All Data
        </button>
      {/if}
    </div>

    {#if deleteSuccess}
      <div class="p-3 rounded-[10px] bg-emerald-500/15 border border-emerald-400/30 text-xs text-emerald-300">
        {deleteSuccess}
      </div>
    {/if}

    {#if deleteError}
      <div class="p-3 rounded-[10px] bg-rose-500/15 border border-rose-400/30 text-xs text-rose-300">
        {deleteError}
      </div>
    {/if}

    {#if showDeleteConfirm}
      <div class="p-4 rounded-[12px] bg-rose-950/40 border border-rose-500/40 space-y-3">
        <p class="text-xs text-rose-200 font-semibold">
          Are you absolutely sure? This action cannot be undone. All watched events, ratings, notes, and custom lists will be erased immediately.
        </p>
        <div class="flex items-center gap-3">
          <button
            type="button"
            disabled={deletingData}
            on:click={handleDeleteAllData}
            class="px-4 py-1.5 rounded-[8px] bg-rose-600 hover:bg-rose-700 text-white font-bold text-xs disabled:opacity-50 transition-colors"
          >
            {deletingData ? 'Deleting...' : 'Yes, Permanently Delete Everything'}
          </button>
          <button
            type="button"
            disabled={deletingData}
            on:click={() => (showDeleteConfirm = false)}
            class="px-3 py-1.5 rounded-[8px] bg-white/[0.08] hover:bg-white/[0.12] text-slate-300 font-medium text-xs transition-colors"
          >
            Cancel
          </button>
        </div>
      </div>
    {/if}
  </div>
</section>
