<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { api, type ImportRunResponse } from '$lib/api';
  import SettingRow from './SettingRow.svelte';

  /** Upload an export of another tracker and read the reports of past imports. */

  const SOURCES = {
    trakt: { name: 'Trakt', content: 'movies, TV, anime', accept: '.zip,.json' },
    mal: { name: 'MyAnimeList', content: 'anime', accept: '.xml,.gz' },
    hltb: { name: 'HowLongToBeat', content: 'video games', accept: '.csv' }
  };

  let importSource: keyof typeof SOURCES = 'trakt';
  let selectedFile: File | null = null;
  let uploading = false;
  let uploadError: string | null = null;
  let uploadSuccess: string | null = null;
  let importRuns: ImportRunResponse[] = [];
  let loaded = false;
  let expandedRunId: string | null = null;
  let importPollTimer: ReturnType<typeof setInterval> | null = null;

  function handleFileChange(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    selectedFile = input.files?.[0] ?? null;
    uploadError = null;
  }

  export async function refresh() {
    const { data } = await api.GET('/api/v1/imports', {
      params: { query: { limit: 20 } }
    });
    if (data) {
      importRuns = data.items;
      loaded = true;
    }
  }

  async function submitImport() {
    if (!selectedFile) {
      uploadError = 'Choose a file first.';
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
        uploadError = 'The file is larger than 50 MB.';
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

      uploadSuccess = `Uploaded "${fileToUpload.name}". The import starts in a moment.`;
      selectedFile = null;
      await refresh();
    } catch {
      uploadError = "Can't reach the server.";
    } finally {
      uploading = false;
    }
  }

  function stopImportPolling() {
    if (importPollTimer !== null) {
      clearInterval(importPollTimer);
      importPollTimer = null;
    }
  }

  $: hasActiveImport = importRuns.some((r) => r.status === 'queued' || r.status === 'running');

  $: if (hasActiveImport) {
    if (importPollTimer === null) {
      importPollTimer = setInterval(() => {
        void refresh();
      }, 4000);
    }
  } else {
    stopImportPolling();
  }

  $: lastImport = importRuns[0];
  $: value = !lastImport
    ? loaded
      ? 'No file yet'
      : ''
    : hasActiveImport
      ? 'Importing…'
      : `${SOURCES[lastImport.source].name}, ${new Date(lastImport.started_at).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })}`;

  const COUNTS = ['imported', 'updated', 'skipped', 'unmatched', 'ambiguous'] as const;
  /** "120 imported, 3 unmatched" */
  function describe(run: ImportRunResponse): string {
    if (run.status === 'failed') return 'Failed';
    if (run.status !== 'done') return run.status === 'queued' ? 'Waiting to start' : 'Running';
    const parts = COUNTS.filter((key) => run.counts?.[key]).map(
      (key) => `${run.counts?.[key]?.toLocaleString()} ${key}`
    );
    if (run.counts?.anime_skipped) parts.push(`${run.counts.anime_skipped} anime left out`);
    return parts.join(', ') || 'Nothing new';
  }

  onMount(refresh);
  onDestroy(stopImportPolling);
</script>

<SettingRow modal className="md:!max-w-3xl" icon="upload" label="Import" {value} alert={lastImport?.status === 'failed'}>
  <div class="space-y-6">
  <p class="text-sm text-slate-400">
    Load your history from another app. Uploading a file again adds nothing twice, and the most
    recent change wins.
  </p>

  <form on:submit|preventDefault={submitImport} class="space-y-4">
    <div class="grid grid-cols-1 sm:grid-cols-3 gap-4">
      <div>
        <label for="import-source" class="block text-xs font-medium text-slate-300 mb-1.5">Source</label>
        <select
          id="import-source"
          bind:value={importSource}
          class="glass-input w-full"
        >
          {#each Object.entries(SOURCES) as [id, source] (id)}
            <option value={id}>{source.name} ({source.content})</option>
          {/each}
        </select>
      </div>

      <div class="sm:col-span-2">
        <label for="import-file" class="block text-xs font-medium text-slate-300 mb-1.5">
          File
          <span class="text-slate-400 font-normal">
            ({SOURCES[importSource].accept.replace(',', ', ')} · max 50 MB)
          </span>
        </label>
        <input
          id="import-file"
          type="file"
          accept={SOURCES[importSource].accept}
          on:change={handleFileChange}
          class="glass-input w-full !py-1.5 file:mr-3 file:py-1 file:px-2.5 file:squircle file:border-0 file:text-xs file:font-semibold file:bg-accent-500/20 file:text-accent-300"
        />
      </div>
    </div>

    {#if uploadError}
      <div class="p-3 squircle bg-rose-500/15 border border-rose-400/35 text-xs text-rose-300">
        {uploadError}
      </div>
    {/if}
    {#if uploadSuccess}
      <div class="p-3 squircle bg-emerald-500/15 border border-emerald-400/35 text-xs text-emerald-300">
        {uploadSuccess}
      </div>
    {/if}

    <button
      type="submit"
      disabled={uploading}
      class="btn-primary-action disabled:opacity-50"
    >
      {uploading ? 'Uploading...' : `Upload`}
    </button>
  </form>

  <section>
    <h3 class="text-base font-bold text-white mb-1">Past imports</h3>
    {#each importRuns as run (run.id)}
      {@const isExpanded = expandedRunId === run.id}
      <div class="line-row !block">
        <div class="flex items-center gap-3">
          <span
            class="w-2 h-2 rounded-full shrink-0 {run.status === 'done'
              ? 'bg-emerald-400'
              : run.status === 'failed'
                ? 'bg-rose-400'
                : 'bg-amber-400 animate-pulse'}"
            role="img"
            aria-label={run.status}
          ></span>
          <div class="min-w-0 flex-1">
            <p class="font-semibold text-white break-all">{run.file_name}</p>
            <p class="text-xs text-slate-400">
              {SOURCES[run.source].name} · {new Date(run.started_at).toLocaleString(undefined, {
                dateStyle: 'medium',
                timeStyle: 'short'
              })}
            </p>
            <p class="text-xs text-slate-300">{describe(run)}</p>
          </div>
          <button
            type="button"
            aria-expanded={isExpanded}
            on:click={() => (expandedRunId = isExpanded ? null : run.id)}
            class="glass-control !h-8 !px-3 shrink-0"
          >
            {isExpanded ? 'Hide' : 'Report'}
          </button>
        </div>
          {#if isExpanded}
            <div class="mt-3 space-y-3 text-xs">
              {#if !run.report?.error && !run.report?.warnings?.length && !run.report?.anime_skipped?.length && !run.report?.ambiguous?.length && !run.report?.unmatched?.length}
                <p class="text-slate-400">Nothing was left out.</p>
              {/if}
              {#if run.report?.error}
                <div class="p-3 squircle border border-rose-500/30 bg-rose-500/10 text-rose-200 text-[11px]">
                  {run.report.error}
                </div>
              {/if}

              {#if run.report?.warnings?.length}
                <div class="p-3 squircle border border-amber-500/25 bg-amber-500/[0.07] space-y-1">
                  {#each run.report.warnings as warning}
                    <p class="text-xs text-amber-200/90">{warning}</p>
                  {/each}
                </div>
              {/if}

              {#each [
                { label: 'Anime not imported', items: run.report?.anime_skipped },
                { label: 'More than one match', items: run.report?.ambiguous },
                { label: 'Not found', items: run.report?.unmatched }
              ] as group (group.label)}
                {#if group.items?.length}
                  <div class="space-y-1.5">
                    <span class="bento-label !text-[10px]">{group.label} ({group.items.length})</span>
                    <div class="max-h-44 overflow-y-auto divide-y divide-white/[0.05] border border-white/[0.07] squircle bg-black/30">
                      {#each group.items as item}
                        <div class="px-3 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-x-4 gap-y-1 text-[11px]">
                          <span class="font-medium text-slate-200">
                            {item.title}
                            {#if item.external_id}
                              <span class="text-slate-500">(#{item.external_id})</span>
                            {/if}
                            {#if item.field}
                              <span class="font-normal text-slate-400">{item.field}</span>
                            {/if}
                          </span>
                          <span class="text-slate-400 sm:text-right">
                            {item.reason}
                            {#if item.matching_anilist_ids?.length}
                              (AniList: {item.matching_anilist_ids.join(', ')})
                            {/if}
                          </span>
                        </div>
                      {/each}
                    </div>
                  </div>
                {/if}
              {/each}
            </div>
          {/if}
      </div>
    {:else}
      <p class="py-3 text-sm text-slate-400">No file yet.</p>
    {/each}
  </section>
  </div>
</SettingRow>
