<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import { errorDetail } from '$lib/utils/action';
  import {
    KINDS,
    LIBRARY_STATUS_DOT,
    computePopoverOffset,
    reveal,
    statusOptions,
    type LibraryStatus,
    type MediaKind
  } from '$lib/utils/media';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import ConfirmButton from '$lib/components/ui/ConfirmButton.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';

  export let mediaId: string;
  export let kind: MediaKind;
  export let tmdbId: number | null = null;
  export let anilistId: number | null = null;
  export let externalId: string | null = null;
  export let status: LibraryStatus | null = null;
  export let isUnreleased = false;

  $: options = statusOptions(kind).filter((s) => !isUnreleased || s.id === 'plan_to_watch');

  const dispatch = createEventDispatcher<{ change: { status: LibraryStatus | null } }>();

  let open = false;
  let saving = false;
  let errorMsg: string | null = null;
  let containerEl: HTMLElement;
  let popoverLeftPx = 0;

  function toggleOpen() {
    open = !open;
    if (open) {
      popoverLeftPx = computePopoverOffset(containerEl, 208);
    }
  }

  function handleResize() {
    if (open) {
      popoverLeftPx = computePopoverOffset(containerEl, 208);
    }
  }

  function handleWindowClick(e: MouseEvent) {
    if (open && containerEl && !containerEl.contains(e.target as Node)) {
      open = false;
    }
  }

  function handleKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && open) {
      open = false;
    }
  }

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

<svelte:window on:click={handleWindowClick} on:keydown={handleKeydown} on:resize={handleResize} />

<div bind:this={containerEl} class="relative inline-block text-left {open ? 'z-40' : ''}">
  <!-- Trigger Button -->
  <button
    type="button"
    disabled={saving}
    on:click={toggleOpen}
    class="glass-control {saving ? 'cursor-wait' : 'cursor-pointer'}"
    aria-haspopup="listbox"
    aria-expanded={open}
  >
    {#if status}
      <span class="w-2 h-2 rounded-full shrink-0 {LIBRARY_STATUS_DOT[status]}"></span>
      <span>{KINDS[kind].statuses[status]}</span>
    {:else}
      <span class="w-2 h-2 rounded-full shrink-0 bg-slate-500"></span>
      <span>Add to Library</span>
    {/if}
    <Icon
      name="chevron-down"
      className="w-3.5 h-3.5 text-slate-400 transition-transform duration-200 {open ? 'rotate-180' : ''}"
    />
  </button>

  <!-- Dropdown Menu -->
  {#if open}
    <div
      use:reveal
      class="glass-popover absolute top-full mt-2 w-52 p-1.5 z-50 space-y-1"
      style="left: {popoverLeftPx}px;"
      role="listbox"
      aria-label="Library status"
    >
      <div class="px-2.5 py-1 bento-label !text-[10px]">
        Library Status
      </div>

      {#each options as option (option.id)}
        {@const isCurrent = status === option.id}
        <button
          type="button"
          role="option"
          aria-selected={isCurrent}
          on:click={() => updateStatus(option.id)}
          class="w-full text-left px-2.5 py-2 rounded-[9px] text-xs flex items-center justify-between border transition-colors {isCurrent
            ? 'bg-indigo-500/20 border-indigo-400/30 text-white font-semibold'
            : 'border-transparent text-slate-300 hover:bg-white/[0.06] hover:text-white'}"
        >
          <span class="flex items-center gap-2.5">
            <span class="w-2 h-2 rounded-full shrink-0 {LIBRARY_STATUS_DOT[option.id]}"></span>
            <span>{option.label}</span>
          </span>
          {#if isCurrent}
            <Icon name="check" className="w-3.5 h-3.5 text-indigo-300" />
          {/if}
        </button>
      {/each}

      {#if status}
        <div class="pt-1 mt-1 border-t border-white/[0.08]">
          <ConfirmButton
            label="Remove from Library"
            confirmLabel="Remove with its history?"
            on:confirm={() => updateStatus(null)}
            className="w-full text-left px-2.5 py-2 rounded-[9px] text-xs font-medium text-rose-400 hover:bg-rose-500/15 hover:text-rose-300 transition-colors"
          />
        </div>
      {/if}
    </div>
  {/if}

  {#if errorMsg}
    <p class="text-[11px] text-rose-400 mt-1">{errorMsg}</p>
  {/if}
</div>
