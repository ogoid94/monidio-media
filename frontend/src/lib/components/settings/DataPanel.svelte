<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { clearAllResults } from '$lib/stores/discoverState';
  import { toast } from '$lib/stores/toast';

  /** Export or delete everything the user has tracked. */

  const dispatch = createEventDispatcher<{ deleted: void }>();

  let exportingFormat: 'json' | 'csv' | null = null;
  let showDeleteConfirm = false;
  let deletingData = false;
  let deleteError: string | null = null;
  let deleteSuccess: string | null = null;

  async function handleExport(format: 'json' | 'csv') {
    exportingFormat = format;
    try {
      const resp = await fetch(`/api/v1/me/export?format=${format}`, {
        credentials: 'same-origin'
      });
      if (!resp.ok) {
        toast.error(`Export failed (${resp.status})`);
        return;
      }
      const blob = await resp.blob();
      const cd = resp.headers.get('content-disposition') ?? '';
      const match = cd.match(/filename="?([^"]+)"?/i);
      const fallbackName =
        format === 'csv' ? 'monidio-media-library.csv' : 'monidio-media-export.json';
      const filename = match?.[1] ?? fallbackName;

      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success(`Exported ${format.toUpperCase()} (${filename})`);
    } catch {
      toast.error('Failed to download export.');
    } finally {
      exportingFormat = null;
    }
  }

  async function handleDeleteAllData() {
    deletingData = true;
    deleteError = null;
    deleteSuccess = null;
    try {
      const res = await api.DELETE('/api/v1/me/data');
      if (res.error) {
        deleteError = 'Failed to delete user data.';
      } else {
        clearAllResults();
        sessionStorage.clear();
        deleteSuccess =
          'All your library tracking, ratings, watch history, and imports have been permanently deleted. Stremio and Nuvio are disconnected.';
        showDeleteConfirm = false;
        dispatch('deleted');
      }
    } catch {
      deleteError = 'An error occurred while deleting data.';
    } finally {
      deletingData = false;
    }
  }
</script>

<!-- Data Export -->
<div class="glass-card p-6 space-y-4">
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
    <div>
      <h2 class="text-base font-bold text-white">Export Your Data</h2>
      <p class="text-xs text-slate-400 mt-1 max-w-xl leading-relaxed">
        Download a portable copy of your library, ratings, watch history, and custom lists as JSON,
        or export your library as a spreadsheet-ready CSV.
      </p>
    </div>
    <div class="flex flex-wrap items-center gap-2 shrink-0">
      <button
        type="button"
        disabled={exportingFormat !== null}
        on:click={() => handleExport('json')}
        class="btn-primary-action disabled:opacity-50"
      >
        {exportingFormat === 'json' ? 'Exporting...' : 'Export Full Data (JSON)'}
      </button>
      <button
        type="button"
        disabled={exportingFormat !== null}
        on:click={() => handleExport('csv')}
        class="glass-control disabled:opacity-50"
      >
        {exportingFormat === 'csv' ? 'Exporting...' : 'Export Library (CSV)'}
      </button>
    </div>
  </div>
</div>

<!-- Danger Zone — Delete My Data -->
<div class="glass-card p-6 border-rose-500/25 space-y-4">
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
    <div>
      <h2 class="text-base font-bold text-rose-400 flex items-center gap-2">
        <Icon name="alert-triangle" className="w-4 h-4 text-rose-400 shrink-0" />
        <span>Danger Zone — Delete My Data</span>
      </h2>
      <p class="text-xs text-slate-400 mt-1 max-w-xl leading-relaxed">
        Permanently delete all your library entries, watch history, ratings, custom lists, and import records, and disconnect Stremio and Nuvio.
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
        Are you absolutely sure? This action cannot be undone. All watched events, ratings, notes, and custom lists will be erased immediately. Stremio and Nuvio keep their own history; connecting them again brings it back here.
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
