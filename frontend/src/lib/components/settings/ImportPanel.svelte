<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { api, type ImportRunResponse } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';

  /** Upload a Trakt or MAL export and read the reports of past imports. */

  let importSource: 'trakt' | 'mal' = 'trakt';
  let selectedFile: File | null = null;
  let uploading = false;
  let uploadError: string | null = null;
  let uploadSuccess: string | null = null;
  let importRuns: ImportRunResponse[] = [];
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
      await refresh();
    } catch {
      uploadError = 'Network error while uploading import file.';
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

  onMount(refresh);
  onDestroy(stopImportPolling);
</script>

<!-- Data Imports Section -->
<div class="glass-card p-6 space-y-5">
  <div>
    <h2 class="text-base font-bold text-white">Import Watch History &amp; Lists</h2>
    <p class="text-xs text-slate-400 mt-0.5">
      Re-uploading is idempotent. Most recent change wins; watch events within ±1h are deduplicated.
    </p>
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
</div>

<!-- Recent Import Runs -->
<div class="glass-card p-6 space-y-4">
  <div class="flex items-center justify-between">
    <div>
      <h2 class="text-base font-bold text-white">Recent Import Runs</h2>
      <p class="text-xs text-slate-400 mt-0.5">
        Execution history and reconciliation reports for your uploaded exports.
      </p>
    </div>
    <div class="flex items-center gap-2">
      {#if hasActiveImport}
        <span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-400/35">
          <span class="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-pulse"></span>
          Live
        </span>
      {/if}
      <button
        type="button"
        on:click={refresh}
        class="glass-control !h-8 !px-3"
      >
        Refresh
      </button>
    </div>
  </div>

  {#if importRuns.length === 0}
    <div class="glass-inset p-6 text-center text-xs text-slate-500">
      No import runs recorded yet.
    </div>
  {:else}
    <div class="divide-y divide-white/[0.06] border border-white/[0.08] rounded-[14px] overflow-hidden bg-[#080a12]/60">
      {#each importRuns as run (run.id)}
        {@const isExpanded = expandedRunId === run.id}
        <div class="transition-colors hover:bg-white/[0.02]">
          <div class="p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
            <!-- Left: Status dot, Source, Filename, Timestamp -->
            <div class="flex items-start sm:items-center gap-3 min-w-0">
              <span
                class="mt-1.5 sm:mt-0 w-2 h-2 rounded-full shrink-0 {run.status === 'done'
                  ? 'bg-emerald-400'
                  : run.status === 'failed'
                    ? 'bg-rose-400'
                    : 'bg-amber-400 animate-pulse'}"
                title={run.status}
              ></span>

              <div class="min-w-0 space-y-0.5">
                <div class="flex items-center gap-2 flex-wrap">
                  <span class="text-[11px] font-mono uppercase tracking-wider font-semibold text-slate-300">
                    {run.source}
                  </span>
                  <span class="text-slate-600">·</span>
                  <span class="text-xs font-semibold text-slate-100 break-all">
                    {run.file_name}
                  </span>
                  <span class="text-[11px] font-mono text-slate-500 capitalize">
                    ({run.status})
                  </span>
                </div>
                <p class="text-[11px] font-mono text-slate-500">
                  {new Date(run.started_at).toLocaleString()}
                </p>
              </div>
            </div>

            <!-- Right: Uniform Monochrome Metric Strip + Report Toggle -->
            <div class="flex flex-wrap items-center gap-3 lg:justify-end">
              <div class="w-full sm:w-auto grid grid-cols-3 sm:grid-cols-6 divide-x divide-white/[0.07] border border-white/[0.07] rounded-[10px] bg-black/30 text-[11px]">
                {#each [
                  { label: 'Imported', val: run.counts?.imported ?? 0 },
                  { label: 'Updated', val: run.counts?.updated ?? 0 },
                  { label: 'Skipped', val: run.counts?.skipped ?? 0 },
                  { label: 'Unmatched', val: run.counts?.unmatched ?? 0 },
                  { label: 'Ambiguous', val: run.counts?.ambiguous ?? 0 },
                  { label: 'Anime Skip', val: run.counts?.anime_skipped ?? 0 }
                ] as stat (stat.label)}
                  <div class="px-2.5 py-1.5 flex flex-col items-center justify-center">
                    <span class="text-[10px] text-slate-500">{stat.label}</span>
                    <span class="font-mono font-semibold {stat.val > 0 ? 'text-slate-100' : 'text-slate-600'}">
                      {stat.val}
                    </span>
                  </div>
                {/each}
              </div>

              <button
                type="button"
                on:click={() => (expandedRunId = isExpanded ? null : run.id)}
                class="glass-control !h-8 !px-3"
              >
                <span>{isExpanded ? 'Hide Report' : 'Report'}</span>
                <Icon
                  name="chevron-down"
                  className="w-3.5 h-3.5 text-slate-400 transition-transform duration-150 {isExpanded ? 'rotate-180' : ''}"
                />
              </button>
            </div>
          </div>

          {#if isExpanded}
            <div class="px-4 pb-4 pt-3 border-t border-white/[0.06] bg-black/25 space-y-3 text-xs">
              {#if run.report?.error}
                <div class="p-3 rounded-[10px] border border-rose-500/30 bg-rose-500/10 text-rose-200 font-mono text-[11px]">
                  {run.report.error}
                </div>
              {/if}

              {#if (run.report?.warnings?.length ?? 0) > 0 || (run.report?.anime_skipped_count ?? 0) > 0}
                <div class="p-3 rounded-[10px] border border-amber-500/25 bg-amber-500/[0.07] text-slate-200 space-y-1">
                  {#each run.report?.warnings ?? [] as warning}
                    <p class="text-xs text-amber-200/90">{warning}</p>
                  {/each}
                  {#if (run.report?.anime_skipped_titles?.length ?? 0) > 0}
                    <p class="text-[11px] font-mono text-slate-400 pt-1">
                      Skipped titles: {run.report?.anime_skipped_titles?.join(', ')}
                    </p>
                  {/if}
                </div>
              {/if}

              {#if run.report?.ambiguous && run.report.ambiguous.length > 0}
                <div class="space-y-1.5">
                  <span class="bento-label !text-[10px]">Ambiguous Entries ({run.report.ambiguous.length})</span>
                  <div class="max-h-44 overflow-y-auto divide-y divide-white/[0.05] border border-white/[0.07] rounded-[10px] bg-[#06070b]/60">
                    {#each run.report.ambiguous as item}
                      <div class="px-3 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-[11px]">
                        <span class="font-medium text-slate-200">
                          {item.title}
                          {#if item.external_id}
                            <span class="font-mono text-slate-500">(#{item.external_id})</span>
                          {/if}
                        </span>
                        <span class="text-slate-400 font-mono">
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

              {#if run.report?.unmatched && run.report.unmatched.length > 0}
                <div class="space-y-1.5">
                  <span class="bento-label !text-[10px]">Unmatched Entries ({run.report.unmatched.length})</span>
                  <div class="max-h-44 overflow-y-auto divide-y divide-white/[0.05] border border-white/[0.07] rounded-[10px] bg-[#06070b]/60">
                    {#each run.report.unmatched as item}
                      <div class="px-3 py-2 flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-[11px]">
                        <span class="font-medium text-slate-200">
                          {item.title}
                          {#if item.external_id}
                            <span class="font-mono text-slate-500">(#{item.external_id})</span>
                          {/if}
                        </span>
                        <span class="text-slate-400">{item.reason}</span>
                      </div>
                    {/each}
                  </div>
                </div>
              {/if}
            </div>
          {/if}
        </div>
      {/each}
    </div>
  {/if}
</div>
