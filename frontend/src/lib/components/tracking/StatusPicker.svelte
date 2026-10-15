<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';

  export let mediaId: string;
  export let status: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | null = null;

  const dispatch = createEventDispatcher<{
    change: { status: 'watching' | 'completed' | 'plan_to_watch' | 'dropped' | null };
  }>();

  let saving = false;

  async function handleSelect(e: Event) {
    const val = (e.currentTarget as HTMLSelectElement).value;
    saving = true;
    if (!val) {
      const { response } = await api.DELETE('/api/v1/library/{media_id}', {
        params: { path: { media_id: mediaId } }
      });
      if (response.ok) {
        status = null;
        dispatch('change', { status: null });
      }
    } else {
      const nextStatus = val as 'watching' | 'completed' | 'plan_to_watch' | 'dropped';
      const { data } = await api.PUT('/api/v1/library', {
        body: { media_id: mediaId, status: nextStatus }
      });
      if (data) {
        status = data.status;
        dispatch('change', { status: data.status });
      }
    }
    saving = false;
  }
</script>

<div class="inline-flex items-center gap-2">
  <label for="status-picker-{mediaId}" class="text-xs font-medium text-neutral-400">
    Status
  </label>
  <select
    id="status-picker-{mediaId}"
    value={status ?? ''}
    disabled={saving}
    on:change={handleSelect}
    class="rounded-lg bg-neutral-950 border border-neutral-800 px-3 py-1.5 text-xs font-medium text-neutral-100 focus:border-indigo-500 focus:outline-none disabled:opacity-50"
  >
    <option value="">Not in Library</option>
    <option value="watching">Watching</option>
    <option value="completed">Completed</option>
    <option value="plan_to_watch">Plan to watch</option>
    <option value="dropped">Dropped</option>
  </select>
</div>
