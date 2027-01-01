<script lang="ts">
  import { onMount } from 'svelte';
  import { api, type TmdbOverrideItem } from '$lib/api';
  import { toast } from '$lib/stores/toast';
  import { runAction } from '$lib/utils/action';
  import { formatDateTime } from './format';

  let overrides: TmdbOverrideItem[] = [];
  let newKind: 'movie' | 'tv' = 'movie';
  let newTmdbId: number | null = null;
  let newAction: 'force_show' | 'force_hide' = 'force_hide';
  let newNote = '';

  export async function refresh() {
    const { data } = await api.GET('/api/v1/admin/overrides');
    if (data) overrides = data.items;
  }

  async function saveOverride() {
    if (!newTmdbId) return;
    const saved = await runAction(
      api.POST('/api/v1/admin/overrides', {
        body: {
          kind: newKind,
          tmdb_id: newTmdbId,
          action: newAction,
          note: newNote.trim() || undefined
        }
      }),
      'Could not save the override'
    );
    if (!saved) return;
    toast.success(`Saved override for ${newKind} #${newTmdbId}.`);
    newTmdbId = null;
    newNote = '';
    await refresh();
  }

  async function removeOverride(kind: 'movie' | 'tv', tmdbId: number) {
    const removed = await runAction(
      api.DELETE('/api/v1/admin/overrides/{kind}/{tmdb_id}', {
        params: { path: { kind, tmdb_id: tmdbId } }
      }),
      'Could not delete the override'
    );
    if (!removed) return;
    toast.success(`Deleted override for ${kind} #${tmdbId}.`);
    await refresh();
  }

  onMount(refresh);
</script>

<div class="glass-card p-6 space-y-4">
  <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
    <div>
      <h3 class="text-base font-bold text-white">TMDB Anime Overrides (AN-SEG-3)</h3>
      <p class="text-xs text-slate-400 mt-0.5">
        Force-hide anime leaking into movies/TV, or force-show false positives.
      </p>
    </div>
  </div>

  <!-- Add Override Form -->
  <form
    on:submit|preventDefault={saveOverride}
    class="glass-inset p-4 grid grid-cols-1 sm:grid-cols-4 md:grid-cols-5 gap-3"
  >
    <div>
      <label for="override-kind" class="block text-xs font-medium text-slate-400 mb-1">Kind</label>
      <select
        id="override-kind"
        bind:value={newKind}
        class="glass-input w-full"
      >
        <option value="movie">Movie</option>
        <option value="tv">TV</option>
      </select>
    </div>

    <div>
      <label for="override-tmdb-id" class="block text-xs font-medium text-slate-400 mb-1">TMDB ID</label>
      <input
        id="override-tmdb-id"
        type="number"
        min="1"
        required
        bind:value={newTmdbId}
        placeholder="e.g. 550"
        class="glass-input w-full"
      />
    </div>

    <div>
      <label for="override-action" class="block text-xs font-medium text-slate-400 mb-1">Action</label>
      <select
        id="override-action"
        bind:value={newAction}
        class="glass-input w-full"
      >
        <option value="force_hide">Force Hide (Anime)</option>
        <option value="force_show">Force Show (Not Anime)</option>
      </select>
    </div>

    <div class="sm:col-span-2">
      <label for="override-note" class="block text-xs font-medium text-slate-400 mb-1">Note (Optional)</label>
      <div class="flex flex-col sm:flex-row gap-2">
        <input
          id="override-note"
          type="text"
          bind:value={newNote}
          placeholder="e.g. False positive keyword"
          class="glass-input w-full"
        />
        <button
          type="submit"
          class="btn-primary-action whitespace-nowrap"
        >
          Add Override
        </button>
      </div>
    </div>
  </form>

  <!-- Overrides Table / List -->
  {#if overrides.length > 0}
    <div class="space-y-2">
      {#each overrides as ov (ov.kind + '-' + ov.tmdb_id)}
        <div class="glass-inset p-3 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div class="space-y-0.5">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="meta-chip !py-0.5 !px-1.5 !text-[10px] uppercase font-bold">
                {ov.kind}
              </span>
              <span class="font-mono font-bold text-white">#{ov.tmdb_id}</span>
              <span class="font-bold uppercase px-1.5 py-0.5 squircle-sm text-[10px] {ov.action === 'force_hide' ? 'bg-rose-500/15 text-rose-300 border border-rose-400/35' : 'bg-emerald-500/15 text-emerald-300 border border-emerald-400/35'}">
                {ov.action}
              </span>
              {#if ov.note}
                <span class="text-slate-400 italic">"{ov.note}"</span>
              {/if}
            </div>
            <div class="text-[10px] text-slate-500 font-mono">
              Updated: {formatDateTime(ov.updated_at)}
            </div>
          </div>

          <div>
            <button
              type="button"
              on:click={() => removeOverride(ov.kind, ov.tmdb_id)}
              class="glass-control !h-8 !px-2.5 !text-[11px] !border-rose-500/35 !text-rose-300 hover:!bg-rose-500/20"
            >
              Delete
            </button>
          </div>
        </div>
      {/each}
    </div>
  {:else}
    <p class="text-xs text-slate-500">No TMDB anime segregation overrides configured.</p>
  {/if}
</div>
