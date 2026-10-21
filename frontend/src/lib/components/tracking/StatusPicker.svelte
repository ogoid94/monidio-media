<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';
  import { syncMediaStatusInDiscoverState } from '$lib/stores/discoverState';

  export let mediaId: string;
  export let status: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | null = null;
  export let isUnreleased = false;

  $: allowedKeys = isUnreleased
    ? (['plan_to_watch'] as const)
    : (['watching', 'completed', 'plan_to_watch', 'dropped'] as const);

  const dispatch = createEventDispatcher<{
    change: { status: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | null };
  }>();

  let open = false;
  let saving = false;
  let errorMsg: string | null = null;
  let containerEl: HTMLElement;

  const STATUS_CONFIG = {
    watching: { label: 'Watching', dot: 'bg-indigo-400', badge: 'bg-indigo-500/10 text-indigo-400 border-indigo-500/30' },
    completed: { label: 'Completed', dot: 'bg-emerald-400', badge: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30' },
    plan_to_watch: { label: 'Plan to Watch', dot: 'bg-amber-400', badge: 'bg-amber-500/10 text-amber-400 border-amber-500/30' },
    dropped: { label: 'Dropped', dot: 'bg-rose-400', badge: 'bg-rose-500/10 text-rose-400 border-rose-500/30' }
  } as const;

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

  async function updateStatus(nextStatus: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | null) {
    saving = true;
    errorMsg = null;
    open = false;
    try {
      if (!nextStatus) {
        const { response } = await api.DELETE('/api/v1/library/{media_id}', {
          params: { path: { media_id: mediaId } }
        });
        if (response.ok) {
          status = null;
          syncMediaStatusInDiscoverState({ mediaId, status: null });
          dispatch('change', { status: null });
        } else {
          errorMsg = `Failed to update status (${response.status}).`;
        }
      } else {
        const { data, response } = await api.PUT('/api/v1/library', {
          body: { media_id: mediaId, status: nextStatus }
        });
        if (response.ok && data) {
          status = data.status;
          syncMediaStatusInDiscoverState({ mediaId, status: data.status });
          dispatch('change', { status: data.status });
        } else {
          errorMsg = `Failed to update status (${response.status}).`;
        }
      }
    } catch {
      errorMsg = 'Network error while updating status.';
    } finally {
      saving = false;
    }
  }
</script>

<svelte:window on:click={handleWindowClick} on:keydown={handleKeydown} />

<div bind:this={containerEl} class="relative inline-block text-left">
  <!-- Trigger Button -->
  <button
    type="button"
    disabled={saving}
    on:click={() => (open = !open)}
    class="flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs font-semibold transition-all duration-200 shadow-sm
      {status ? STATUS_CONFIG[status].badge : 'bg-neutral-900 border-neutral-700/80 text-neutral-300 hover:bg-neutral-800 hover:border-neutral-600'}
      {saving ? 'opacity-50 cursor-wait' : 'cursor-pointer'}"
    aria-expanded={open}
  >
    {#if status}
      <span class="w-2 h-2 rounded-full {STATUS_CONFIG[status].dot}"></span>
      <span>{STATUS_CONFIG[status].label}</span>
    {:else}
      <span class="w-2 h-2 rounded-full bg-neutral-500"></span>
      <span>Add to Library</span>
    {/if}
    <Icon name="chevron-down" className="w-3.5 h-3.5 opacity-60 transition-transform duration-200 {open ? 'rotate-180' : ''}" />
  </button>

  <!-- Dropdown Menu -->
  {#if open}
    <div
      class="absolute left-0 mt-1.5 w-48 rounded-xl bg-neutral-900/95 backdrop-blur-md border border-neutral-700 p-1.5 shadow-2xl z-50 space-y-1 animate-in fade-in zoom-in-95 duration-100"
    >
      <div class="px-2.5 py-1 text-[10px] font-semibold tracking-wider text-neutral-400 uppercase">
        Library Status
      </div>

      {#each allowedKeys as key}
        {@const cfg = STATUS_CONFIG[key]}
        {@const isCurrent = status === key}
        <button
          type="button"
          on:click={() => updateStatus(key)}
          class="w-full text-left px-2.5 py-1.5 rounded-lg text-xs flex items-center justify-between transition-colors
            {isCurrent ? 'bg-neutral-800 text-white font-medium' : 'text-neutral-300 hover:bg-neutral-800/60'}"
        >
          <div class="flex items-center gap-2">
            <span class="w-2 h-2 rounded-full {cfg.dot}"></span>
            <span>{cfg.label}</span>
          </div>
          {#if isCurrent}
            <Icon name="check" className="w-3.5 h-3.5 text-indigo-400" />
          {/if}
        </button>
      {/each}

      {#if status}
        <div class="pt-1 mt-1 border-t border-neutral-800">
          <button
            type="button"
            on:click={() => updateStatus(null)}
            class="w-full text-left px-2.5 py-1.5 rounded-lg text-xs text-rose-400 hover:bg-rose-500/10 transition-colors"
          >
            Remove from Library
          </button>
        </div>
      {/if}
    </div>
  {/if}

  {#if errorMsg}
    <p class="text-[11px] text-rose-400 mt-1">{errorMsg}</p>
  {/if}
</div>
