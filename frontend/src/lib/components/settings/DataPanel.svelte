<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import { clearAllResults } from '$lib/stores/discoverState';
  import { toast } from '$lib/stores/toast';
  import SettingRow from './SettingRow.svelte';

  /** Export or delete everything the user has tracked. */

  const dispatch = createEventDispatcher<{ deleted: void }>();

  let exportingFormat: 'json' | 'csv' | null = null;
  let deleteOpen = false;
  let deletingData = false;
  let deleteError: string | null = null;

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
    try {
      const res = await api.DELETE('/api/v1/me/data');
      if (res.error) {
        deleteError = 'Your data could not be deleted.';
      } else {
        clearAllResults();
        sessionStorage.clear();
        toast.success('Your data is deleted. Stremio and Nuvio are disconnected.');
        deleteOpen = false;
        dispatch('deleted');
      }
    } catch {
      deleteError = "Can't reach the server.";
    } finally {
      deletingData = false;
    }
  }
</script>

<SettingRow icon="download" label="Export" value={exportingFormat ? 'Exporting…' : 'JSON or CSV'} let:close>
  {#each [{ id: 'json', label: 'Everything (JSON)', text: 'Library, ratings, history and lists' }, { id: 'csv', label: 'Library (CSV)', text: 'For a spreadsheet' }] as const as format (format.id)}
    <button
      type="button"
      disabled={exportingFormat !== null}
      class="menu-item border-transparent text-slate-200 hover:bg-white/[0.06]"
      on:click={() => {
        close();
        void handleExport(format.id);
      }}
    >
      <span>
        <span class="block text-sm font-semibold">{format.label}</span>
        <span class="block text-xs text-slate-400">{format.text}</span>
      </span>
    </button>
  {/each}
</SettingRow>

<SettingRow modal danger icon="alert-triangle" label="Delete my data" bind:open={deleteOpen} let:close>
  <div class="space-y-4">
    <p class="text-sm text-slate-300">
      This deletes your library, watch history, ratings, notes, lists and imports for good, and
      disconnects Stremio and Nuvio. It cannot be undone.
    </p>
    <p class="text-sm text-slate-400">
      Your account, your settings and an empty Favourites list stay. Stremio and Nuvio keep their
      own history; connecting them again brings it back here.
    </p>
    {#if deleteError}<p class="text-sm text-rose-400" role="alert">{deleteError}</p>{/if}
    <div class="flex flex-wrap justify-end gap-2">
      <button type="button" disabled={deletingData} class="glass-control" on:click={close}>
        Cancel
      </button>
      <button
        type="button"
        disabled={deletingData}
        on:click={handleDeleteAllData}
        class="h-9 px-4 squircle bg-rose-600 hover:bg-rose-700 text-[#fff] font-bold text-sm disabled:opacity-50 transition-colors"
      >
        {deletingData ? 'Deleting…' : 'Delete everything'}
      </button>
    </div>
  </div>
</SettingRow>
