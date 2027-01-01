<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import { errorDetail } from '$lib/utils/action';
  import {
    KINDS,
    LIBRARY_STATUS_ICON,
    LIBRARY_STATUS_TEXT,
    statusOptions,
    type LibraryStatus,
    type MediaKind
  } from '$lib/utils/media';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ConfirmButton from '$lib/components/ui/ConfirmButton.svelte';
  import Sheet from '$lib/components/ui/Sheet.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';

  export let mediaId: string;
  export let kind: MediaKind;
  export let tmdbId: number | null = null;
  export let anilistId: number | null = null;
  export let externalId: string | null = null;
  export let status: LibraryStatus | null = null;
  export let isUnreleased = false;
  /** How often a movie was watched or a book was read, shown from the second time. */
  export let count = 0;

  $: options = statusOptions(kind).filter((s) => !isUnreleased || s.id === 'plan_to_watch');

  const dispatch = createEventDispatcher<{ change: { status: LibraryStatus | null } }>();

  let open = false;
  let saving = false;
  let errorMsg: string | null = null;

  function applyStatus(next: LibraryStatus | null) {
    status = next;
    syncMediaStatusInDiscoverState({ mediaId, tmdbId, anilistId, externalId, kind, status: next });
    dispatch('change', { status: next });
  }

  async function updateStatus(nextStatus: LibraryStatus | null) {
    saving = true;
    errorMsg = null;
    open = false;
    try {
      if (!nextStatus) {
        const { response } = await api.POST('/api/v1/library/bulk', {
          body: { media_ids: [mediaId], action: 'delete' }
        });
        if (response.ok) {
          applyStatus(null);
        } else {
          errorMsg = `Failed to update status (${response.status}).`;
        }
      } else {
        const { data, error, response } = await api.PUT('/api/v1/library', {
          body: { media_id: mediaId, status: nextStatus }
        });
        if (response.ok && data) {
          applyStatus(data.status);
        } else {
          errorMsg = errorDetail(error) ?? `Failed to update status (${response.status}).`;
        }
      }
    } catch {
      errorMsg = 'Network error while updating status.';
    } finally {
      saving = false;
    }
  }
</script>

<div class="relative flex-1 md:flex-none min-w-0 text-left {open ? 'z-40' : ''}">
  <!-- In the colour of the status, with its symbol -->
  <button
    type="button"
    disabled={saving}
    on:click={() => (open = !open)}
    data-status={status}
    class="status-button {saving ? 'cursor-wait' : 'cursor-pointer'}"
    aria-haspopup="listbox"
    aria-expanded={open}
  >
    <Icon name={status ? LIBRARY_STATUS_ICON[status] : 'plus'} className="w-[18px] h-[18px] shrink-0" />
    <span class="truncate">{status ? KINDS[kind].statuses[status] : 'Add to Library'}</span>
    {#if count > 1}<span class="font-medium">{count}×</span>{/if}
    <Icon
      name="chevron-down"
      className="w-4 h-4 shrink-0 transition-transform duration-200 {open ? 'rotate-180' : ''}"
    />
  </button>

  <!-- Dropdown Menu -->
  {#if open}
    <Sheet title="Library Status" role="listbox" on:close={() => (open = false)}>
      {#each options as option (option.id)}
        {@const isCurrent = status === option.id}
        <button
          type="button"
          role="option"
          aria-selected={isCurrent}
          on:click={() => updateStatus(option.id)}
          class="menu-item {isCurrent
            ? 'bg-accent-500/20 border-accent-400/30 text-white font-semibold'
            : 'border-transparent text-slate-300 hover:bg-white/[0.06] hover:text-white'}"
        >
          <span class="flex items-center gap-2.5">
            <Icon
              name={LIBRARY_STATUS_ICON[option.id]}
              className="w-[18px] h-[18px] md:w-4 md:h-4 shrink-0 {LIBRARY_STATUS_TEXT[option.id]}"
            />
            <span>{option.label}</span>
          </span>
          {#if isCurrent}
            <Icon name="check" className="w-3.5 h-3.5 text-accent-300" />
          {/if}
        </button>
      {/each}

      {#if status}
        <div class="pt-1 mt-1 border-t border-white/[0.08]">
          <ConfirmButton
            label="Remove from Library"
            confirmLabel="Remove with its history?"
            on:confirm={() => updateStatus(null)}
            className="menu-item border-transparent font-medium text-rose-400 hover:bg-rose-500/15 hover:text-rose-300"
          />
        </div>
      {/if}
    </Sheet>
  {/if}

  {#if errorMsg}
    <p class="text-[11px] text-rose-400 mt-1">{errorMsg}</p>
  {/if}
</div>
