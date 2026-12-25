<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api, type IngestionRunsResponse } from '$lib/api';
  import { errorDetail } from '$lib/utils/action';
  import { formatDateTime } from './format';

  type Run = IngestionRunsResponse['items'][number];

  /** Load a catalogue from a file, and show how that went. */
  export let title: string;
  export let url: '/api/v1/admin/boardgames/upload' | '/api/v1/admin/anime/upload';
  export let accept: string;
  export let maxSize: string;
  /** The last run that loaded such a file. */
  export let lastRun: Run | null = null;
  /** Numbers of the report: [key in `counts`, words after the number]. */
  export let counts: [string, string][];
  /** A file is still being loaded. */
  export let busy = false;

  const dispatch = createEventDispatcher<{ uploaded: void }>();

  let fileInput: HTMLInputElement;
  let file: File | null = null;
  let uploading = false;
  let message: string | null = null;
  let error: string | null = null;

  $: report = counts
    .filter(([key]) => Number(lastRun?.counts?.[key] ?? 0) > 0)
    .map(([key, label]) => `${Number(lastRun?.counts?.[key]).toLocaleString()} ${label}`)
    .join(' · ');

  async function upload() {
    if (!file) {
      error = 'Choose a file first.';
      return;
    }
    const form = new FormData();
    form.append('file', file);
    uploading = true;
    message = null;
    error = null;
    try {
      const { data, error: failure, response } = await api.POST(url, {
        body: { file: '' },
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
    <h3 class="text-base font-bold text-white">{title}</h3>
    <p class="text-xs text-slate-400 mt-0.5"><slot /></p>
  </div>

  <form on:submit|preventDefault={upload} class="flex flex-wrap items-end gap-3">
    <label class="block text-xs text-slate-400 space-y-1 min-w-0">
      <span>{accept.replaceAll('.', '').toUpperCase().replaceAll(',', ' or ')} file (up to {maxSize})</span>
      <input
        bind:this={fileInput}
        type="file"
        {accept}
        on:change={(e) => (file = e.currentTarget.files?.[0] ?? null)}
        class="glass-input block w-full max-w-xs !py-1.5 file:mr-3 file:py-1 file:px-2.5 file:rounded-[8px] file:border-0 file:text-xs file:font-semibold file:bg-indigo-500/20 file:text-indigo-300"
      />
    </label>
    <button type="submit" disabled={uploading || busy} class="btn-primary-action">
      {uploading ? 'Uploading...' : busy ? 'Loading...' : 'Upload'}
    </button>
  </form>

  {#if message && busy}
    <p class="text-xs text-emerald-400 font-medium" role="status">{message}</p>
  {/if}
  {#if error}
    <p class="text-xs text-rose-400 font-medium" role="alert">{error}</p>
  {/if}
  {#if lastRun && (!busy || lastRun.status === 'running')}
    <p class="text-xs text-slate-300">
      Last file, {formatDateTime(lastRun.started_at)}:
      {#if lastRun.status === 'running'}
        still loading{report ? `, ${report} so far` : ''}.
      {:else if lastRun.status === 'failed'}
        <span class="text-rose-300">failed. {lastRun.log_tail ?? ''}</span>
      {:else}
        {report || 'nothing to change'}.
        <slot name="note" />
      {/if}
    </p>
  {/if}
</div>
