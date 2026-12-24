<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api, type IngestionRunsResponse } from '$lib/api';
  import { errorDetail } from '$lib/utils/action';
  import { formatDateTime } from './format';

  /** Upload a CSV with board games (S-8). */
  export let runs: IngestionRunsResponse['items'] = [];
  /** A file is still being loaded. */
  export let busy = false;

  const dispatch = createEventDispatcher<{ uploaded: void }>();

  let fileInput: HTMLInputElement;
  let file: File | null = null;
  let perYear = 50;
  let uploading = false;
  let message: string | null = null;
  let error: string | null = null;

  const COUNTS = [
    ['added', 'added'],
    ['updated', 'updated'],
    ['left_out', 'left out (not in the best of their year)'],
    ['expansions_skipped', 'expansions skipped'],
    ['rejected', 'rejected']
  ];

  $: lastRun = runs.find((run) => run.source === 'boardgames') ?? null;
  $: report = COUNTS.filter(([key]) => Number(lastRun?.counts?.[key] ?? 0) > 0)
    .map(([key, label]) => `${lastRun?.counts?.[key]} ${label}`)
    .join(' · ');

  async function upload() {
    if (!file) {
      error = 'Choose a CSV file first.';
      return;
    }
    const form = new FormData();
    form.append('file', file);
    form.append('per_year', String(perYear));
    uploading = true;
    message = null;
    error = null;
    try {
      const { data, error: failure, response } = await api.POST('/api/v1/admin/boardgames/upload', {
        body: { file: '', per_year: perYear },
        bodySerializer: () => form
      });
      if (!data) {
        error = errorDetail(failure) ?? `Upload rejected (${response.status}).`;
        return;
      }
      message = `Uploaded ${data.file_name}. The report appears here when it is done.`;
      file = null;
      fileInput.value = '';
      dispatch('uploaded');
    } catch {
      error = 'Network error while uploading the file.';
    } finally {
      uploading = false;
    }
  }
</script>

<div class="glass-card p-6 space-y-3.5">
  <div>
    <h3 class="text-base font-bold text-white">Board Games</h3>
    <p class="text-xs text-slate-400 mt-0.5">
      Upload a CSV with your own columns or BoardGameGeek's rankings file. Known games are updated,
      empty cells never erase anything, and no game is ever deleted.
    </p>
  </div>

  <form on:submit|preventDefault={upload} class="flex flex-wrap items-end gap-3">
    <label class="block text-xs text-slate-400 space-y-1 min-w-0">
      <span>CSV file (up to 50 MB)</span>
      <input
        bind:this={fileInput}
        type="file"
        accept=".csv,text/csv"
        on:change={(e) => (file = e.currentTarget.files?.[0] ?? null)}
        class="glass-input block w-full max-w-xs !py-1.5 file:mr-3 file:py-1 file:px-2.5 file:rounded-[8px] file:border-0 file:text-xs file:font-semibold file:bg-indigo-500/20 file:text-indigo-300"
      />
    </label>
    <label class="block text-xs text-slate-400 space-y-1">
      <span>New games per year</span>
      <input type="number" min="1" max="500" required bind:value={perYear} class="glass-input block w-28" />
    </label>
    <button type="submit" disabled={uploading || busy} class="btn-primary-action">
      {uploading ? 'Uploading...' : busy ? 'Loading a file...' : 'Upload'}
    </button>
  </form>

  {#if message}
    <p class="text-xs text-emerald-400 font-medium" role="status">{message}</p>
  {/if}
  {#if error}
    <p class="text-xs text-rose-400 font-medium" role="alert">{error}</p>
  {/if}
  {#if lastRun}
    <p class="text-xs text-slate-300">
      Last file, {formatDateTime(lastRun.started_at)}:
      {#if lastRun.status === 'running'}
        still loading.
      {:else if lastRun.status === 'failed'}
        <span class="text-rose-300">failed, nothing was changed. {lastRun.log_tail ?? ''}</span>
      {:else}
        {report || 'nothing to change'}.
      {/if}
    </p>
  {/if}
</div>
