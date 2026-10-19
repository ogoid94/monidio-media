<script lang="ts">
  import { createEventDispatcher } from 'svelte';
  import { api } from '$lib/api';
  import Icon from '$lib/components/navigation/Icons.svelte';

  export let kind: 'movie' | 'tv' | 'anime';
  export let mediaId: string | null = null;
  export let tmdbId: number | null = null;
  export let anilistId: number | null = null;
  export let title: string | null = null;
  export let className: string = '';

  const dispatch = createEventDispatcher<{ dismissed: void }>();

  let dismissing = false;
  let error: string | null = null;

  async function handleDismiss(e: MouseEvent) {
    e.preventDefault();
    e.stopPropagation();
    if (dismissing) return;
    dismissing = true;
    error = null;

    try {
      const body: {
        media_id?: string;
        kind: 'movie' | 'tv' | 'anime';
        tmdb_id?: number;
        anilist_id?: number;
      } = { kind };

      if (mediaId) {
        body.media_id = mediaId;
      }
      if (kind === 'anime' && anilistId) {
        body.anilist_id = anilistId;
      } else if ((kind === 'movie' || kind === 'tv') && tmdbId) {
        body.tmdb_id = tmdbId;
      }

      const res = await api.POST('/api/v1/dismissals', { body });
      if (res.error) {
        error = 'Failed';
      } else {
        dispatch('dismissed');
      }
    } catch {
      error = 'Failed';
    } finally {
      dismissing = false;
    }
  }
</script>

<button
  type="button"
  on:click={handleDismiss}
  disabled={dismissing}
  title={title ? `Dismiss "${title}" (Not interested)` : 'Not interested'}
  class="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium bg-neutral-900/80 hover:bg-rose-950/50 border border-neutral-800 hover:border-rose-800/60 text-neutral-400 hover:text-rose-300 transition-colors shadow-sm disabled:opacity-50 {className}"
>
  {#if dismissing}
    <span class="animate-pulse">Hiding...</span>
  {:else if error}
    <span class="text-rose-400">{error}</span>
  {:else}
    <Icon name="x" className="w-3 h-3 text-neutral-400 hover:text-rose-300" />
    <span>Not interested</span>
  {/if}
</button>
