<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api, type ListSummaryResponse } from '$lib/api';
  import { clearAllResults } from '$lib/stores/discoverState';
  import { toast } from '$lib/stores/toast';
  import { statusOptions, type LibraryStatus, type MediaKind } from '$lib/utils/media';

  /** Actions for the titles selected in the library. */
  export let selectedIds: string[];
  export let userLists: ListSummaryResponse[] = [];
  export let kind: MediaKind | '' = '';

  const dispatch = createEventDispatcher<{ selectAll: void; clear: void; done: void }>();

  let bulkStatus: LibraryStatus = 'completed';
  let bulkListId = '';
  let applyingBulk = false;
  let confirmBulkDelete = false;

  $: if (userLists.length > 0 && !bulkListId) bulkListId = userLists[0].id;
  // A changed selection needs a new confirmation
  $: if (selectedIds) confirmBulkDelete = false;

  async function runBulkAction(action: 'set_status' | 'delete' | 'add_to_list') {
    if (selectedIds.length === 0 || applyingBulk) return;
    if (action === 'add_to_list' && !bulkListId) {
      toast.error('Please select a list first.');
      return;
    }
    applyingBulk = true;
    try {
      const { data, response } = await api.POST('/api/v1/library/bulk', {
        body: {
          media_ids: selectedIds,
          action,
          status: action === 'set_status' ? bulkStatus : undefined,
          list_id: action === 'add_to_list' ? bulkListId : undefined
        }
      });
      if (!response.ok || !data) {
        toast.error(`Bulk action failed (${response.status})`);
        return;
      }
      if (data.failed > 0) {
        toast.info(`Updated ${data.updated} items (${data.failed} skipped).`);
      } else {
        toast.success(`Updated ${data.updated} item${data.updated === 1 ? '' : 's'}.`);
      }
      if (action !== 'add_to_list') clearAllResults();
      dispatch('done');
    } catch {
      toast.error('Failed to apply bulk action.');
    } finally {
      applyingBulk = false;
    }
  }
</script>

<div class="glass-card p-3.5 border-indigo-400/35 space-y-3">
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div class="flex items-center gap-2 text-xs">
      <span class="font-semibold text-indigo-200">{selectedIds.length} selected</span>
      <button type="button" on:click={() => dispatch('selectAll')} class="glass-control !h-7 !px-2.5 !text-[11px]">
        Select All
      </button>
      <button type="button" disabled={selectedIds.length === 0} on:click={() => dispatch('clear')} class="glass-control !h-7 !px-2.5 !text-[11px]">
        Clear
      </button>
    </div>

    <div class="flex flex-wrap items-center gap-2">
      <div class="flex items-center gap-1.5">
        <select aria-label="New status" bind:value={bulkStatus} class="glass-input !py-1">
          {#each statusOptions(kind) as st (st.id)}
            <option value={st.id}>{st.label}</option>
          {/each}
        </select>
        <button
          type="button"
          disabled={selectedIds.length === 0 || applyingBulk}
          on:click={() => runBulkAction('set_status')}
          class="btn-primary-action !h-8 !px-3 !text-xs disabled:opacity-50"
        >
          Set Status
        </button>
      </div>

      {#if userLists.length > 0}
        <div class="flex items-center gap-1.5">
          <select aria-label="List" bind:value={bulkListId} class="glass-input !py-1 max-w-[160px]">
            {#each userLists as lst (lst.id)}
              <option value={lst.id}>{lst.name}</option>
            {/each}
          </select>
          <button
            type="button"
            disabled={selectedIds.length === 0 || applyingBulk}
            on:click={() => runBulkAction('add_to_list')}
            class="glass-control !h-8 !px-3 text-xs disabled:opacity-50"
          >
            Add to List
          </button>
        </div>
      {/if}

      <button
        type="button"
        disabled={selectedIds.length === 0 || applyingBulk}
        on:click={() => (confirmBulkDelete = true)}
        class="glass-control !h-8 !px-3 text-xs !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20 disabled:opacity-50"
      >
        Remove
      </button>
    </div>
  </div>

  {#if confirmBulkDelete && selectedIds.length > 0}
    <div class="p-3 rounded-[10px] bg-rose-950/40 border border-rose-500/40 flex flex-wrap items-center justify-between gap-2 text-xs">
      <span class="text-rose-200 font-medium">
        Remove {selectedIds.length} selected {selectedIds.length === 1 ? 'entry' : 'entries'} and their history from your library?
      </span>
      <div class="flex items-center gap-2">
        <button
          type="button"
          disabled={applyingBulk}
          on:click={() => runBulkAction('delete')}
          class="px-3 py-1 rounded-[8px] bg-rose-600 hover:bg-rose-500 text-white font-semibold disabled:opacity-50"
        >
          {applyingBulk ? 'Removing...' : 'Confirm Remove'}
        </button>
        <button
          type="button"
          disabled={applyingBulk}
          on:click={() => (confirmBulkDelete = false)}
          class="glass-control !h-7 !px-2.5 !text-[11px]"
        >
          Cancel
        </button>
      </div>
    </div>
  {/if}
</div>
